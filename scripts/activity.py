#!/usr/bin/env python3
"""activity.py <since YYYY-MM-DD> [until YYYY-MM-DD]

Prints my work activity between two dates (inclusive), in the configured timezone:
  - local git: my commits and worktree activity (reflog) for every repo under the
    worktrees folder and the "repos" folders of config.py, each repo once
  - files edited (saved) in every repo, worktree and loose folder under those folders,
    grouped in blocks of continuous work
  - Claude Code sessions run in those folders (prompts per block)
  - GitHub (if gh is logged in): my PRs, PRs I reviewed and my commits in github.owner
Works on macOS, Linux and Windows."""
import datetime as dt, glob, json, os, re, shutil, subprocess, sys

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


roots = [os.path.realpath(r) for r in [CFG["worktrees"], *CFG["repos"]] if os.path.isdir(r)]
roots = [r for r in roots if not any(r != o and r.startswith(o + os.sep) for o in roots)]
GAP = dt.timedelta(minutes=45)  # a longer pause starts a new block
SKIP = {".git", "node_modules", "dist", "build", "coverage", ".next", ".turbo", ".cache", ".nyc_output", "__pycache__", ".venv", "venv"}
gh_ok = shutil.which("gh") is not None and subprocess.run(["gh", "auth", "status"], capture_output=True).returncode == 0
login = run("gh", "api", "user", "--jq", ".login") if gh_ok else ""


def to_local(t):
    return t.astimezone(TZ) if TZ else t.astimezone()


def day_in_range(t):
    return since <= t.strftime("%Y-%m-%d") <= until


def place(path):
    """Short name for a folder or file: relative to the root that holds it."""
    for root in roots:
        if path == root or path.startswith(root + os.sep):
            rel = os.path.relpath(path, root)
            return os.path.basename(root) if rel == "." else rel
    return path


def blocks(times):
    """Sorted datetimes -> [(start, end, [times])] split at pauses longer than GAP."""
    out = []
    for t in sorted(times):
        if out and t - out[-1][1] <= GAP and t.date() == out[-1][1].date():
            out[-1] = (out[-1][0], t, out[-1][2] + [t])
        else:
            out.append((t, t, [t]))
    return out


# One entry per repository (git common dir), however many clones or worktrees point to it.
commons = []
for root in roots:
    for pattern in (".git", "*/.git", "*/*/.git", "*/*/*/.git"):
        for dotgit in glob.glob(os.path.join(root, pattern)):
            c = run("git", "-C", os.path.dirname(dotgit), "rev-parse", "--path-format=absolute", "--git-common-dir")
            if c and c not in commons:
                commons.append(c)

print("# Local git")
for common in commons:
    main = os.path.dirname(os.path.normpath(common))
    # Commits made here, plus the ones GitHub made for my merged PRs (<id>+<login>@users.noreply.github.com).
    authors = [f"--author={a}" for a in (run("git", "-C", main, "config", "user.email"), f"{login}@users.noreply" if login else "") if a]
    commits = run("git", "-C", main, "log", "--all", "--source", "--no-merges", *authors,
                  f"--since={since} 00:00", f"--until={until} 23:59", f"--date=format-local:{FMT}", "--format=%ad|%S|%s")
    commits = sorted({re.sub(r"\|refs/(heads|remotes/origin)/", "|", l) for l in commits.splitlines() if l})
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

# Files saved in range, committed or not, in every repo, worktree and loose folder under the roots.
print("\n# Files edited (day start-end | folder | files saved | sample files)")
edits = {}
lo = dt.datetime.fromisoformat(since).timestamp() - 86400
for root in roots:
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP]
        if ".git" in filenames or os.path.isdir(os.path.join(dirpath, ".git")):
            owner_dir = dirpath  # a repo or worktree
        else:
            owner_dir = None
        for name in filenames:
            p = os.path.join(dirpath, name)
            try:
                m = os.stat(p).st_mtime
            except OSError:
                continue
            if m < lo:
                continue
            t = to_local(dt.datetime.fromtimestamp(m, dt.timezone.utc))
            if not day_in_range(t):
                continue
            # The folder it belongs to: the innermost repo or worktree, else the first folder under the root.
            d = dirpath
            while d != root and not (os.path.exists(os.path.join(d, ".git"))):
                d = os.path.dirname(d)
            if d == root and not os.path.exists(os.path.join(root, ".git")):
                rel = os.path.relpath(p, root).split(os.sep)[0]
                d = os.path.join(root, rel)
            edits.setdefault(d, []).append((t, os.path.relpath(p, d) if d != p else name))
rows = []
for d, items in edits.items():
    # A minute with over 100 files saved is a checkout, pull, rebase or install: report it apart.
    per_minute = {}
    for t, _ in items:
        per_minute[t.replace(second=0, microsecond=0)] = per_minute.get(t.replace(second=0, microsecond=0), 0) + 1
    bulk = {m for m, n in per_minute.items() if n > 100}
    for m in sorted(bulk):
        rows.append((m, f"{m:%Y-%m-%d %a %H:%M}|{place(d)}|{per_minute[m]}|bulk: checkout, pull or install"))
    items = [(t, n) for t, n in items if t.replace(second=0, microsecond=0) not in bulk]
    for start, end, ts in blocks([t for t, _ in items]):
        files = sorted({n for t, n in items if start <= t <= end})
        rows.append((start, f"{start:%Y-%m-%d %a %H:%M}-{end:%H:%M}|{place(d)}|{len(files)}|{', '.join(files[:4])}"))
print("\n".join(r for _, r in sorted(rows)))

# Claude Code sessions run inside the roots (every Claude config folder: ~/.claude, ~/.claude-*).
print("\n# Claude Code sessions (day start-end | folder | prompts | first prompt of the block)")
prompts = {}
for projects in glob.glob(os.path.join(os.path.expanduser("~"), ".claude*", "projects")):
    for f in glob.glob(os.path.join(projects, "*", "*.jsonl")):
        try:
            if os.stat(f).st_mtime < lo:
                continue
            fh = open(f, encoding="utf-8", errors="replace")
        except OSError:
            continue
        with fh:
            for line in fh:
                if '"type":"user"' not in line.replace(" ", ""):
                    continue
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if e.get("type") != "user" or e.get("isMeta") or e.get("isSidechain"):
                    continue
                content = (e.get("message") or {}).get("content")
                if isinstance(content, list):
                    content = " ".join(c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text")
                if not content or not isinstance(content, str) or content.startswith("<local-command") or "tool_use_id" in content:
                    continue
                cwd = os.path.realpath(e.get("cwd") or "")
                if not any(cwd == r or cwd.startswith(r + os.sep) for r in roots) or not e.get("timestamp"):
                    continue
                t = to_local(dt.datetime.fromisoformat(e["timestamp"].replace("Z", "+00:00")))
                if day_in_range(t):
                    text = re.sub(r"<[^>]+>", " ", content)
                    prompts.setdefault(cwd, []).append((t, re.sub(r"\s+", " ", text).strip()[:120]))
rows = []
for cwd, items in prompts.items():
    for start, end, ts in blocks([t for t, _ in items]):
        first = min((i for i in items if start <= i[0] <= end), key=lambda i: i[0])[1]
        rows.append((start, f"{start:%Y-%m-%d %a %H:%M}-{end:%H:%M}|{place(cwd)}|{len(ts)}|{first}"))
print("\n".join(r for _, r in sorted(rows)))

if not owner:
    print("\n# GitHub\n(github.owner is not set; skipped)")
    sys.exit(0)
if not gh_ok:
    print("\n# GitHub\n(gh is not logged in; skipped)")
    sys.exit(0)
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
