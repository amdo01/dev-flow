#!/usr/bin/env python3
"""activity.py <since YYYY-MM-DD> [until YYYY-MM-DD]

Prints my work activity between two dates (inclusive), in the configured timezone:
  - local git: my commits and worktree activity (reflog) for every repo under the
    worktrees folder and the "repos" folders of config.py, each repo once
  - GitHub (if gh is logged in): my PRs, PRs I reviewed and my commits in github.owner
Works on macOS, Linux and Windows."""
import datetime as dt, glob, json, os, re, subprocess, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config

CFG = config.load()

if len(sys.argv) < 2:
    sys.exit(__doc__)
since = sys.argv[1]
until = sys.argv[2] if len(sys.argv) > 2 else dt.date.today().isoformat()
TZ_NAME = CFG.get("timezone")  # empty: the computer's local time
TZ = None
if TZ_NAME:
    os.environ["TZ"] = TZ_NAME  # git's format-local dates
    try:
        from zoneinfo import ZoneInfo
        TZ = ZoneInfo(TZ_NAME)
    except Exception:  # Windows without tzdata: local time
        pass
FMT = "%Y-%m-%d %a %H:%M"
owner = (CFG.get("github") or {}).get("owner")
jira_projects = "|".join((CFG.get("jira") or {}).get("projects") or []) or "[A-Z][A-Z0-9]+"


def run(*args, cwd=None):
    r = subprocess.run(list(args), cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.stdout.strip() if r.returncode == 0 else ""


def in_range(line):
    return since <= line[:10] <= until


def local(iso):
    t = dt.datetime.fromisoformat(iso.replace("Z", "+00:00"))
    return (t.astimezone(TZ) if TZ else t.astimezone()).strftime(FMT)


roots = [CFG["worktrees"], *CFG["repos"]]

# One entry per repository (git common dir), however many clones or worktrees point to it.
commons = []
for root in roots:
    for pattern in (".git", "*/.git", "*/*/.git"):
        for dotgit in glob.glob(os.path.join(root, pattern)):
            c = run("git", "-C", os.path.dirname(dotgit), "rev-parse", "--path-format=absolute", "--git-common-dir")
            if c and c not in commons:
                commons.append(c)

print("# Local git")
for common in commons:
    main = os.path.dirname(os.path.normpath(common))
    me = run("git", "-C", main, "config", "user.email")
    commits = run("git", "-C", main, "log", "--all", "--source", "--no-merges", f"--author={me}",
                  f"--since={since} 00:00", f"--until={until} 23:59", f"--date=format-local:{FMT}", "--format=%ad|%S|%s")
    commits = [re.sub(r"\|refs/(heads|remotes/origin)/", "|", l) for l in commits.splitlines() if l]
    activity = set()
    for line in run("git", "-C", main, "worktree", "list", "--porcelain").splitlines():
        if not line.startswith("worktree "):
            continue
        w = line[len("worktree "):]
        log = run("git", "-C", w, "log", "-g", f"--date=format-local:{FMT}", f"--format=%gd|{os.path.basename(w)}|%gs", "HEAD")
        for l in log.splitlines():
            l = re.sub(r"^HEAD@\{([^}]*)\}", r"\1", l)
            if in_range(l):
                activity.add(l)
    if not commits and not activity:
        continue
    print(f"## {os.path.basename(main)}")
    if commits:
        print("### commits (date | branch | subject)")
        print("\n".join(commits))
    if activity:
        print("### worktree activity (date | worktree | event)")
        print("\n".join(sorted(activity)))

if not owner:
    print("\n# GitHub\n(github.owner is not set; skipped)")
    sys.exit(0)
if subprocess.run(["gh", "auth", "status"], capture_output=True).returncode != 0:
    print("\n# GitHub\n(gh is not logged in; skipped)")
    sys.exit(0)
login = run("gh", "api", "user", "--jq", ".login")
key_re = re.compile(rf"\b(?:{jira_projects})-[0-9]+\b")


def pr_info(repo, number):
    """'<tickets>|<branch>': Jira keys from the PR description, with the branch's key first;
    the branch's key alone when the description has none."""
    try:
        pr = json.loads(run("gh", "api", f"repos/{owner}/{repo}/pulls/{number}") or "{}")
    except ValueError:
        pr = {}
    ref = (pr.get("head") or {}).get("ref", "")
    body = key_re.findall(pr.get("body") or "")
    branch = key_re.findall(ref)
    keys = ([k for k in branch if k in body] + body) if body else branch
    return ",".join(dict.fromkeys(keys)) + "|" + ref


def search(*args):
    try:
        return json.loads(run("gh", "search", *args) or "[]")
    except ValueError:
        return []


print(f"\n# GitHub ({owner})")
print("## my PRs active in range (created or updated | repo#number | tickets | branch | state | title)")
for pr in search("prs", "--author", "@me", "--owner", owner, "--updated", f">={since}", "--limit", "100",
                 "--json", "repository,number,title,state,createdAt,updatedAt"):
    repo, number = pr["repository"]["name"], pr["number"]
    info = pr_info(repo, number)
    for when in sorted({local(pr["createdAt"]), local(pr["updatedAt"])}):
        if in_range(when):
            print(f"{when}|{repo}#{number}|{info}|{pr['state']}|{pr['title']}")

print("## reviews I submitted on other people's PRs (submitted | repo#number | tickets | branch | author | state | title)")
for pr in search("prs", "--reviewed-by", "@me", "--owner", owner, "--updated", f">={since}", "--limit", "100",
                 "--json", "repository,number,title,author"):
    if pr["author"]["login"] == login:
        continue
    repo, number = pr["repository"]["name"], pr["number"]
    info = pr_info(repo, number)
    try:
        reviews = json.loads(run("gh", "api", f"repos/{owner}/{repo}/pulls/{number}/reviews", "--paginate", "--slurp") or "[]")
    except ValueError:
        reviews = []
    for review in (r for page in reviews for r in page):
        if (review.get("user") or {}).get("login") != login or not review.get("submitted_at"):
            continue
        when = local(review["submitted_at"])
        if in_range(when):
            print(f"{when}|{repo}#{number}|{info}|{pr['author']['login']}|{review['state']}|{pr['title']}")

print("## my commits on GitHub (date | repo | subject)")
rows = set()
for c in search("commits", "--author", login, "--owner", owner, "--committer-date", f"{since}..{until}", "--limit", "100",
                "--json", "repository,commit"):
    rows.add(f"{local(c['commit']['committer']['date'])}|{c['repository']['name']}|{c['commit']['message'].splitlines()[0]}")
print("\n".join(sorted(rows)))
