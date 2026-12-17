#!/usr/bin/env python3
"""github_inbox.py [owner] [--since YYYY-MM-DD[THH:MM]]

Everything that needs me on GitHub across a whole organization (default: github.owner
from the config), for the morning summary. One line per PR, each with what I have to do.

  # Waiting for my review   open PRs where my review is requested (me or one of my teams)
  # Follow-ups              open PRs by others that I reviewed or commented on, with news
                            since my last review: new commits, replies, unresolved threads
  # Mentioned               open PRs and issues that mention me, updated since --since
  # My open PRs             what each one needs: CI, conflicts, comments to answer, reviews
  # Merged since            PRs merged in the org since --since, marking the ones merged
                            into a story branch one of my PRs comes from or goes into
  # Assigned issues         open issues assigned to me

--since defaults to the start of the previous workday (config workday and timezone).
Needs gh logged in."""
import datetime as dt, json, os, subprocess, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def gh(*args):
    r = subprocess.run(["gh", *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        sys.exit(f"gh failed: {r.stderr.strip()[:300]}")
    return r.stdout


def tz(cfg):
    name = cfg.get("timezone")
    if name:
        from zoneinfo import ZoneInfo
        return ZoneInfo(name)
    return dt.datetime.now().astimezone().tzinfo


def default_since(cfg, zone):
    """Start of the previous workday, in the configured timezone."""
    workday = cfg.get("workday") or {}
    day = dt.datetime.now(zone).date()
    for _ in range(14):
        day -= dt.timedelta(days=1)
        blocks = workday.get(DAYS[day.weekday()])
        if blocks:
            h, m = map(int, blocks[0].split("-")[0].split(":"))
            return dt.datetime.combine(day, dt.time(h, m), zone)
    return dt.datetime.now(zone) - dt.timedelta(days=1)


def parse_since(text, zone):
    value = dt.datetime.fromisoformat(text)
    return value if value.tzinfo else value.replace(tzinfo=zone)


def ts(text):
    return dt.datetime.fromisoformat(text.replace("Z", "+00:00")) if text else None


def age(when, now):
    if not when:
        return "?"
    hours = (now - when).total_seconds() / 3600
    return f"{int(hours)}h" if hours < 48 else f"{int(hours // 24)}d"


PR_FIELDS = """
  ... on PullRequest {
    number title url isDraft createdAt updatedAt baseRefName headRefName
    repository { name }
    author { login }
    reviewDecision mergeable
    commits(last: 1) { nodes { commit { committedDate statusCheckRollup { state } } } }
    reviewRequests(first: 20) { nodes { requestedReviewer {
      ... on User { login } ... on Team { slug } } } }
    latestReviews(first: 20) { nodes { author { login } state submittedAt } }
    reviews(last: 30) { nodes { author { login } state submittedAt } }
    comments(last: 20) { nodes { author { login } createdAt } }
    reviewThreads(first: 60) { nodes { isResolved isOutdated
      comments(first: 30) { nodes { author { login } createdAt path } } } }
  }
  ... on Issue {
    number title url createdAt updatedAt
    repository { name }
    author { login }
    comments(last: 20) { nodes { author { login } createdAt } }
  }
"""


def search(query, limit=50):
    gql = "query($q: String!, $n: Int!) { search(query: $q, type: ISSUE, first: $n) { issueCount nodes { %s } } }" % PR_FIELDS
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
    """Conversation comments by others after `after`."""
    return sum(1 for c in pr.get("comments", {}).get("nodes", [])
               if login_of(c) != me and after and ts(c["createdAt"]) > after)


def my_last_review(pr, me):
    times = [ts(r["submittedAt"]) for r in pr.get("reviews", {}).get("nodes", [])
             if login_of(r) == me and r.get("submittedAt")]
    return max(times) if times else None


def head(pr, now):
    draft = " [draft]" if pr.get("isDraft") else ""
    return f"{pr['repository']['name']}#{pr['number']}{draft} {pr['title'][:90]} — @{login_of(pr)} · {age(ts(pr['createdAt']), now)} old"


def main():
    cfg = config.load()
    args = sys.argv[1:]
    zone = tz(cfg)
    since = None
    if "--since" in args:
        i = args.index("--since")
        since = parse_since(args[i + 1], zone)
        del args[i:i + 2]
    since = since or default_since(cfg, zone)
    owner = args[0] if args else (cfg.get("github") or {}).get("owner")
    if not owner:
        sys.exit("no owner: pass one or set github.owner in the config")
    me = gh("api", "user", "-q", ".login").strip()
    now = dt.datetime.now(dt.timezone.utc)
    day = since.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    base = f"org:{owner} archived:false"
    print(f"owner {owner} · me @{me} · since {since.strftime('%a %Y-%m-%d %H:%M %z')}")

    # Waiting for my review
    requested, total = search(f"{base} is:pr is:open review-requested:{me} sort:created-asc")
    print(f"\n# Waiting for my review ({total})")
    seen = set()
    for pr in requested:
        seen.add(pr["url"])
        direct = any((n["requestedReviewer"] or {}).get("login") == me for n in pr["reviewRequests"]["nodes"])
        mine = my_last_review(pr, me)
        notes = ["direct" if direct else "via team"]
        if mine:
            notes.append(f"re-review (your last review {age(mine, now)} ago)")
        others = [login_of(r) for r in pr["latestReviews"]["nodes"] if login_of(r) != me and r["state"] == "APPROVED"]
        if others:
            notes.append("approved by " + ", ".join(others))
        state = checks(pr)
        if state and state != "SUCCESS":
            notes.append(f"CI {state.lower()}")
        print(f"- {head(pr, now)} · {'; '.join(notes)}")

    # Follow-ups on PRs I reviewed or commented on
    follow, _ = search(f"{base} is:pr is:open involves:{me} -author:{me} sort:updated-desc", 50)
    lines = []
    for pr in follow:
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
            notes.append("new commits since your review")
        waiting = threads_waiting(pr, me, mine=False)
        if waiting:
            notes.append(f"{waiting} thread(s) answered, unresolved")
        replies = new_comments(pr, me, last_mine)
        if replies:
            notes.append(f"{replies} new comment(s)")
        my_state = next((r["state"] for r in pr["latestReviews"]["nodes"] if login_of(r) == me), None)
        if my_state == "CHANGES_REQUESTED":
            notes.append("you requested changes")
        if notes:
            seen.add(pr["url"])
            lines.append(f"- {head(pr, now)} · {'; '.join(notes)}")
    print(f"\n# Follow-ups on PRs you reviewed ({len(lines)})")
    print("\n".join(lines))

    # Mentioned
    mentioned, _ = search(f"{base} is:open mentions:{me} -author:{me} updated:>={day} sort:updated-desc", 30)
    lines = [f"- {head(n, now)}" for n in mentioned if n["url"] not in seen]
    print(f"\n# Mentioned since {since.strftime('%a %H:%M')} ({len(lines)})")
    print("\n".join(lines))

    # My open PRs
    mine_prs, total = search(f"{base} is:pr is:open author:{me} sort:created-asc")
    print(f"\n# My open PRs ({total})")
    for pr in mine_prs:
        todo, wait = [], []
        state = checks(pr)
        if state in ("FAILURE", "ERROR"):
            todo.append("fix CI")
        elif state in ("PENDING", "EXPECTED"):
            wait.append("CI running")
        if pr["mergeable"] == "CONFLICTING":
            todo.append("resolve conflicts")
        threads = threads_waiting(pr, me, mine=True)
        if threads:
            todo.append(f"answer {threads} review thread(s)")
        my_comment = max([ts(c["createdAt"]) for c in pr["comments"]["nodes"] if login_of(c) == me], default=None)
        replies = new_comments(pr, me, my_comment or ts(pr["createdAt"]))
        if replies:
            todo.append(f"read {replies} comment(s)")
        changes = [login_of(r) for r in pr["latestReviews"]["nodes"] if r["state"] == "CHANGES_REQUESTED"]
        if changes:
            todo.append("changes requested by " + ", ".join(changes))
        approved = [login_of(r) for r in pr["latestReviews"]["nodes"] if r["state"] == "APPROVED"]
        pending = [(n["requestedReviewer"] or {}).get("login") or (n["requestedReviewer"] or {}).get("slug")
                   for n in pr["reviewRequests"]["nodes"]]
        if pending:
            wait.append("review from " + ", ".join(p for p in pending if p))
        elif not approved and not changes and not pr["isDraft"]:
            todo.append("no reviewer requested")
        if pr["reviewDecision"] == "APPROVED" and not todo and state in (None, "SUCCESS"):
            todo.append("approved, ready to merge")
        if approved:
            wait.append("approved by " + ", ".join(approved))
        status = "TODO: " + "; ".join(todo) if todo else "waiting: " + ("; ".join(wait) or "nothing pending")
        if todo and wait:
            status += " · waiting: " + "; ".join(wait)
        print(f"- {head(pr, now)} · {pr['headRefName']} → {pr['baseRefName']} · idle {age(ts(pr['updatedAt']), now)} · {status}")

    # Merged in the org since
    merged, total = search(f"org:{owner} is:pr is:merged merged:>={day} sort:updated-desc", 50)
    print(f"\n# Merged in {owner} since {since.strftime('%a %H:%M')} ({total})")
    mine_bases = {}
    for pr in mine_prs:
        for ref in (pr["baseRefName"], pr["headRefName"]):
            mine_bases.setdefault((pr["repository"]["name"], ref), []).append(f"#{pr['number']}")
    for pr in merged:
        shared = pr["baseRefName"] not in ("develop", "main", "master")
        hit = shared and mine_bases.get((pr["repository"]["name"], pr["baseRefName"]))
        mark = f" · moves the base of your {', '.join(hit)}" if hit else ""
        print(f"- {pr['repository']['name']}#{pr['number']} {pr['title'][:80]} — @{login_of(pr)} · {pr['headRefName']} → {pr['baseRefName']}{mark}")

    # Issues assigned to me
    issues, total = search(f"{base} is:issue is:open assignee:{me} sort:updated-desc", 20)
    print(f"\n# Assigned issues ({total})")
    for n in issues:
        print(f"- {n['repository']['name']}#{n['number']} {n['title'][:90]} · updated {age(ts(n['updatedAt']), now)} ago")


if __name__ == "__main__":
    main()
