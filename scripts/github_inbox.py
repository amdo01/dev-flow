#!/usr/bin/env python3
"""github_inbox.py [owner] [--since YYYY-MM-DD[THH:MM]] [--json FILE]

Everything that needs me on GitHub across a whole organization (default: github.owner
from the config), for the morning summary:

  review_requested  open PRs where my review is requested (me or one of my teams)
  followups         open PRs by others that I reviewed or commented on, with news since
                    my last review: new commits, replies, answered threads
  mentioned         open PRs and issues that mention me, updated since --since
  mine              my open PRs and what each needs (todo: mine, wait: others')
  merged_org        PRs merged in the org since --since, marking merges into a story
                    branch one of my PRs comes from or goes into
  my_merged         my PRs merged in the last 30 days (for the Jira checks)
  issues            open issues assigned to me

With github.team set (logins), only PRs and issues authored by me or by the team count:
reviews, follow-ups, mentions and merges of everyone else in the org are left out.

Prints them as text, or writes them as JSON with --json. --since defaults to the start
of the previous workday (config workday and timezone). Needs gh logged in."""
import datetime as dt, json, os, re, subprocess, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
SHARED_BASES = ("develop", "main", "master")


def gh(*args):
    r = subprocess.run(["gh", *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        sys.exit(f"gh failed: {r.stderr.strip()[:300]}")
    return r.stdout


def zone_of(cfg):
    name = cfg.get("timezone")
    if name:
        from zoneinfo import ZoneInfo
        return ZoneInfo(name)
    return dt.datetime.now().astimezone().tzinfo


def workday_start(cfg, zone, back=1):
    """Start of the workday `back` workdays before today, in the configured timezone."""
    workday = cfg.get("workday") or {}
    day = dt.datetime.now(zone).date()
    found = 0
    for _ in range(31):
        day -= dt.timedelta(days=1)
        blocks = workday.get(DAYS[day.weekday()])
        if blocks:
            found += 1
            if found == back:
                h, m = map(int, blocks[0].split("-")[0].split(":"))
                return dt.datetime.combine(day, dt.time(h, m), zone)
    return dt.datetime.now(zone) - dt.timedelta(days=back)


def ts(text):
    return dt.datetime.fromisoformat(text.replace("Z", "+00:00")) if text else None


def age(when, now):
    if not when:
        return "?"
    hours = (now - when).total_seconds() / 3600
    return f"{int(hours)}h" if hours < 48 else f"{int(hours // 24)}d"


def key_regex(cfg):
    projects = (cfg.get("jira") or {}).get("projects") or []
    prefix = "|".join(re.escape(p) for p in projects) or "[A-Z][A-Z0-9]+"
    return re.compile(rf"\b({prefix})-(\d+)", re.IGNORECASE)


def keys_in(regex, *texts):
    out = []
    for text in texts:
        for p, n in regex.findall(text or ""):
            k = f"{p.upper()}-{n}"
            if k not in out:
                out.append(k)
    return out


PR_FIELDS = """
  ... on PullRequest {
    number title url isDraft createdAt updatedAt mergedAt baseRefName headRefName
    repository { name }
    author { login }
    reviewDecision mergeable
    commits(last: 1) { nodes { commit { committedDate statusCheckRollup { state } } } }
    reviewRequests(first: 20) { nodes { requestedReviewer {
      ... on User { login } ... on Team { slug } } } }
    latestReviews(first: 20) { nodes { author { login } state submittedAt } }
    reviews(last: 30) { nodes { author { login } state submittedAt } }
    comments(last: 20) { nodes { author { login } createdAt } }
    reviewThreads(first: 60) { nodes { isResolved
      comments(first: 30) { nodes { author { login } createdAt } } } }
  }
  ... on Issue {
    number title url createdAt updatedAt
    repository { name }
    author { login }
  }
"""

LIGHT_FIELDS = """
  ... on PullRequest {
    number title url createdAt updatedAt mergedAt baseRefName headRefName
    repository { name }
    author { login }
  }
"""


def search(query, limit=50, fields=PR_FIELDS):
    gql = "query($q: String!, $n: Int!) { search(query: $q, type: ISSUE, first: $n) { issueCount nodes { %s } } }" % fields
    data = json.loads(gh("api", "graphql", "-f", f"query={gql}", "-f", f"q={query}", "-F", f"n={limit}"))
    found = data["data"]["search"]
    return [n for n in found["nodes"] if n], found["issueCount"]


def login_of(node):
    return (node.get("author") or {}).get("login") or "ghost"


def checks(pr):
    nodes = pr["commits"]["nodes"]
    rollup = nodes[0]["commit"].get("statusCheckRollup") if nodes else None
    return (rollup or {}).get("state")


def last_commit(pr):
    nodes = pr["commits"]["nodes"]
    return ts(nodes[0]["commit"]["committedDate"]) if nodes else None


def threads_waiting(pr, me, mine):
    """Unresolved threads whose last comment isn't mine. On others' PRs, only threads I'm in."""
    count = 0
    for t in pr.get("reviewThreads", {}).get("nodes", []):
        comments = t["comments"]["nodes"]
        if t["isResolved"] or not comments:
            continue
        authors = [login_of(c) for c in comments]
        if authors[-1] != me and (mine or me in authors):
            count += 1
    return count


def new_comments(pr, me, after):
    return sum(1 for c in pr.get("comments", {}).get("nodes", [])
               if login_of(c) != me and after and ts(c["createdAt"]) > after)


def my_last_review(pr, me):
    times = [ts(r["submittedAt"]) for r in pr.get("reviews", {}).get("nodes", [])
             if login_of(r) == me and r.get("submittedAt")]
    return max(times) if times else None


def base_record(pr, regex):
    return {
        "repo": pr["repository"]["name"], "number": pr["number"], "title": pr["title"],
        "url": pr["url"], "author": login_of(pr), "draft": bool(pr.get("isDraft")),
        "created": pr.get("createdAt"), "updated": pr.get("updatedAt"),
        "head": pr.get("headRefName"), "base": pr.get("baseRefName"),
        # the PR's own ticket: from its branch first, then its title
        "keys": keys_in(regex, pr.get("headRefName"), pr.get("title")),
    }


def collect(cfg, owner, since):
    regex = key_regex(cfg)
    me = gh("api", "user", "-q", ".login").strip()
    now = dt.datetime.now(dt.timezone.utc)
    day = since.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    month = (now - dt.timedelta(days=30)).strftime("%Y-%m-%d")
    base = f"org:{owner} archived:false"
    out = {"owner": owner, "me": me, "since": since.isoformat(), "generated": now.isoformat()}
    team = set((cfg.get("github") or {}).get("team") or [])
    out["team"] = sorted(team)

    def ours(nodes):
        return nodes if not team else [n for n in nodes if login_of(n) in team | {me}]

    requested, total = search(f"{base} is:pr is:open review-requested:{me} sort:created-asc")
    requested = ours(requested)
    out["review_requested_total"] = len(requested) if team else total
    out["review_requested"] = []
    seen = set()
    for pr in requested:
        seen.add(pr["url"])
        rec = base_record(pr, regex)
        mine = my_last_review(pr, me)
        rec.update({
            "direct": any((n["requestedReviewer"] or {}).get("login") == me for n in pr["reviewRequests"]["nodes"]),
            "my_last_review": mine.isoformat() if mine else None,
            "approved_by": [login_of(r) for r in pr["latestReviews"]["nodes"] if login_of(r) != me and r["state"] == "APPROVED"],
            "ci": checks(pr),
        })
        out["review_requested"].append(rec)

    follow, _ = search(f"{base} is:pr is:open involves:{me} -author:{me} sort:updated-desc", 50)
    out["followups"] = []
    for pr in ours(follow):
        if pr["url"] in seen:
            continue
        mine = my_last_review(pr, me)
        my_times = [ts(c["createdAt"]) for c in pr["comments"]["nodes"] if login_of(c) == me]
        for t in pr["reviewThreads"]["nodes"]:
            my_times += [ts(c["createdAt"]) for c in t["comments"]["nodes"] if login_of(c) == me]
        last_mine = max([x for x in [mine, *my_times] if x], default=None)
        if not last_mine:
            continue
        notes = []
        commit = last_commit(pr)
        if mine and commit and commit > mine:
            notes.append({"code": "new_commits"})
        waiting = threads_waiting(pr, me, mine=False)
        if waiting:
            notes.append({"code": "threads_answered", "n": waiting})
        replies = new_comments(pr, me, last_mine)
        if replies:
            notes.append({"code": "new_comments", "n": replies})
        if next((r["state"] for r in pr["latestReviews"]["nodes"] if login_of(r) == me), None) == "CHANGES_REQUESTED":
            notes.append({"code": "you_requested_changes"})
        if notes:
            seen.add(pr["url"])
            rec = base_record(pr, regex)
            rec["notes"] = notes
            out["followups"].append(rec)

    mentioned, _ = search(f"{base} is:open mentions:{me} -author:{me} updated:>={day} sort:updated-desc", 30)
    out["mentioned"] = [base_record(n, regex) for n in ours(mentioned) if n["url"] not in seen]

    mine_prs, total = search(f"{base} is:pr is:open author:{me} sort:created-asc")
    out["mine_total"] = total
    out["mine"] = []
    for pr in mine_prs:
        todo, wait = [], []
        state = checks(pr)
        if state in ("FAILURE", "ERROR"):
            todo.append({"code": "fix_ci"})
        elif state in ("PENDING", "EXPECTED"):
            wait.append({"code": "ci_running"})
        if pr["mergeable"] == "CONFLICTING":
            todo.append({"code": "conflicts"})
        threads = threads_waiting(pr, me, mine=True)
        if threads:
            todo.append({"code": "answer_threads", "n": threads})
        my_comment = max([ts(c["createdAt"]) for c in pr["comments"]["nodes"] if login_of(c) == me], default=None)
        replies = new_comments(pr, me, my_comment or ts(pr["createdAt"]))
        if replies:
            todo.append({"code": "read_comments", "n": replies})
        changes = [login_of(r) for r in pr["latestReviews"]["nodes"] if r["state"] == "CHANGES_REQUESTED"]
        if changes:
            todo.append({"code": "changes_requested", "by": changes})
        approved = [login_of(r) for r in pr["latestReviews"]["nodes"] if r["state"] == "APPROVED"]
        pending = [(n["requestedReviewer"] or {}).get("login") or (n["requestedReviewer"] or {}).get("slug")
                   for n in pr["reviewRequests"]["nodes"]]
        pending = [p for p in pending if p]
        if pending:
            wait.append({"code": "review_from", "by": pending})
        elif not approved and not changes and not pr["isDraft"]:
            todo.append({"code": "no_reviewer"})
        if pr["reviewDecision"] == "APPROVED" and not todo and state in (None, "SUCCESS"):
            todo.append({"code": "ready_to_merge"})
        if approved:
            wait.append({"code": "approved_by", "by": approved})
        rec = base_record(pr, regex)
        rec.update({"ci": state, "mergeable": pr["mergeable"], "todo": todo, "wait": wait})
        out["mine"].append(rec)

    mine_refs = {}
    for pr in out["mine"]:
        for ref in (pr["base"], pr["head"]):
            mine_refs.setdefault((pr["repo"], ref), []).append(pr["number"])
    merged, total = search(f"org:{owner} is:pr is:merged merged:>={day} sort:updated-desc", 50, LIGHT_FIELDS)
    merged = ours(merged)
    out["merged_org_total"] = len(merged) if team else total
    out["merged_org"] = []
    for pr in merged:
        rec = base_record(pr, regex)
        rec["merged"] = pr.get("mergedAt")
        rec["affects"] = [] if rec["base"] in SHARED_BASES else mine_refs.get((rec["repo"], rec["base"]), [])
        out["merged_org"].append(rec)

    # My PRs merged in the last 30 days, and when each reached the release branch:
    # directly, or through the story branch it was merged into.
    branch = (cfg.get("releases") or {}).get("branch") or "develop"
    my_merged, _ = search(f"org:{owner} is:pr is:merged author:{me} merged:>={month} sort:updated-desc", 50, LIGHT_FIELDS)
    out["release_branch"] = branch
    out["my_merged"] = []
    stories = {}
    for pr in my_merged:
        rec = base_record(pr, regex)
        rec["merged"] = pr.get("mergedAt")
        rec["in_release_branch"] = rec["merged"] if rec["base"] == branch else None
        out["my_merged"].append(rec)
        if rec["base"] != branch and rec["base"] not in SHARED_BASES:
            stories.setdefault((rec["repo"], rec["base"]), []).append(rec)
    for (repo, story), recs in list(stories.items())[:15]:
        found, _ = search(f"repo:{owner}/{repo} is:pr is:merged head:{story} base:{branch}", 5, LIGHT_FIELDS)
        when = min((p.get("mergedAt") for p in found if p.get("mergedAt")), default=None)
        for rec in recs:
            if when and when >= rec["merged"]:
                rec["in_release_branch"] = when

    issues, total = search(f"{base} is:issue is:open assignee:{me} sort:updated-desc", 20)
    out["issues_total"] = total
    out["issues"] = [base_record(n, regex) for n in issues]
    return out


def code_text(item):
    c = item["code"]
    n, by = item.get("n"), ", ".join(item.get("by") or [])
    return {
        "fix_ci": "fix CI", "ci_running": "CI running", "conflicts": "resolve conflicts",
        "answer_threads": f"answer {n} review thread(s)", "read_comments": f"read {n} comment(s)",
        "changes_requested": f"changes requested by {by}", "review_from": f"review from {by}",
        "no_reviewer": "no reviewer requested", "ready_to_merge": "approved, ready to merge",
        "approved_by": f"approved by {by}", "new_commits": "new commits since your review",
        "threads_answered": f"{n} thread(s) answered, unresolved", "new_comments": f"{n} new comment(s)",
        "you_requested_changes": "you requested changes",
    }.get(c, c)


def print_text(data):
    now = dt.datetime.now(dt.timezone.utc)
    since = dt.datetime.fromisoformat(data["since"])

    def head(pr):
        draft = " [draft]" if pr["draft"] else ""
        return f"{pr['repo']}#{pr['number']}{draft} {pr['title'][:90]} — @{pr['author']} · {age(ts(pr['created']), now)} old"

    print(f"owner {data['owner']} · me @{data['me']} · since {since.strftime('%a %Y-%m-%d %H:%M %z')}")
    print(f"\n# Waiting for my review ({data['review_requested_total']})")
    for pr in data["review_requested"]:
        notes = ["direct" if pr["direct"] else "via team"]
        if pr["my_last_review"]:
            notes.append(f"re-review (your last review {age(ts(pr['my_last_review']), now)} ago)")
        if pr["approved_by"]:
            notes.append("approved by " + ", ".join(pr["approved_by"]))
        if pr["ci"] and pr["ci"] != "SUCCESS":
            notes.append(f"CI {pr['ci'].lower()}")
        print(f"- {head(pr)} · {'; '.join(notes)}")
    print(f"\n# Follow-ups on PRs you reviewed ({len(data['followups'])})")
    for pr in data["followups"]:
        print(f"- {head(pr)} · {'; '.join(code_text(x) for x in pr['notes'])}")
    print(f"\n# Mentioned since {since.strftime('%a %H:%M')} ({len(data['mentioned'])})")
    for pr in data["mentioned"]:
        print(f"- {head(pr)}")
    print(f"\n# My open PRs ({data['mine_total']})")
    for pr in data["mine"]:
        todo = "; ".join(code_text(x) for x in pr["todo"])
        wait = "; ".join(code_text(x) for x in pr["wait"])
        status = f"TODO: {todo}" if todo else f"waiting: {wait or 'nothing pending'}"
        if todo and wait:
            status += f" · waiting: {wait}"
        print(f"- {head(pr)} · {pr['head']} → {pr['base']} · idle {age(ts(pr['updated']), now)} · {status}")
    print(f"\n# Merged in {data['owner']} since {since.strftime('%a %H:%M')} ({data['merged_org_total']})")
    for pr in data["merged_org"]:
        mark = f" · moves the base of your {', '.join('#' + str(n) for n in pr['affects'])}" if pr["affects"] else ""
        print(f"- {pr['repo']}#{pr['number']} {pr['title'][:80]} — @{pr['author']} · {pr['head']} → {pr['base']}{mark}")
    print(f"\n# Assigned issues ({data['issues_total']})")
    for n in data["issues"]:
        print(f"- {n['repo']}#{n['number']} {n['title'][:90]} · updated {age(ts(n['updated']), now)} ago")


def main():
    cfg = config.load()
    args = sys.argv[1:]
    zone = zone_of(cfg)
    since = out_file = None
    if "--since" in args:
        i = args.index("--since")
        since = dt.datetime.fromisoformat(args[i + 1])
        since = since if since.tzinfo else since.replace(tzinfo=zone)
        del args[i:i + 2]
    if "--json" in args:
        i = args.index("--json")
        out_file = args[i + 1]
        del args[i:i + 2]
    since = since or workday_start(cfg, zone)
    owner = args[0] if args else (cfg.get("github") or {}).get("owner")
    if not owner:
        sys.exit("no owner: pass one or set github.owner in the config")
    data = collect(cfg, owner, since)
    if out_file:
        with open(out_file, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
    else:
        print_text(data)


if __name__ == "__main__":
    main()
