---
name: good-morning
description: 'Trigger: good morning, start the day, what PRs do I have, what is pending, prepare my daily. Morning summary. With a work setup (github.owner plus the Jira or Microsoft 365 connector) it covers the whole GitHub organization (reviews requested, follow-ups, mentions, your PRs and what each needs), the release calendar and what of yours is in develop untested, checks your Jira board is up to date, lists pending and overdue mail and Teams conversations and today''s meetings, and drafts your script for the daily scrum. Otherwise it summarises the PRs and changes of the current repo.'
allowed-tools: Bash(python3 *), Bash(python *), Bash(git *), Bash(gh *)
metadata:
  version: '3.0'
---

# Activation Contract

Load when the user runs `/dev-flow:good-morning` or asks how their day starts: PRs to review, what is pending, what changed, or help with the daily. Answer in the user's language.

# Mode

Run `<plugin>/scripts/config.py` first (`<plugin>` is two folders above this skill's base directory).

- **Work mode** when `github.owner` is set **and** this session has the Atlassian or the Microsoft 365 connector. It covers the whole organization; it does not need to run inside a repo.
- **Repo mode** otherwise (section at the end).

# Hard Rules

- The script `morning_report.py` decides what goes in the summary: which items are pending, the Jira fixes, the release risk, the priorities, the caps. Do not add, drop, reorder or reword its items, and do not compute any of that yourself.
- Never write a source file (`jira.json`, `mail.json`, `teams.json`, `calendar.json`) with made-up or partial data. The only file you may write yourself is an `unavailable` one, for a connector this session doesn't have.
- GitHub, mail, Teams and calendar are read-only: never comment, approve, merge, push, reply, send or mark anything.
- Jira: change nothing before the user approves fixes by number (step 5).

# Paths

Write commands with absolute paths, not shell variables (`P=…; python3 $P/…`): the permission check rejects variables it can't resolve. Run the scripts with `python3` (`python` on Windows). `<report>` below is `python3 <plugin>/scripts/morning_report.py`.

# Work mode

Every step runs, in this order, every time.

## 1. Init

Run `<report> init` (about 30 s). It writes today's folder with GitHub (`github_inbox.py`) and local activity (`activity.py`) and prints the folder, the windows, the Jira keys to fetch and the sources still to collect. If it prints `ERROR`, tell the user and stop.

## 2. Collect the four sources, in parallel

Launch one subagent per source in a single message: **jira**, **mail**, and **teams + calendar** (one subagent for both). Give each exactly this, with nothing added about what to look for:

> Run `<report> schema <source>` and follow its instructions exactly, read-only. The inputs are in `<folder>/context.json`. The user's language is `<language>`. Write the file with the Write tool, then run `<report> check` and fix every problem it lists for your source. Reply with one line per source: item count, pages read, anything that failed.

If this session has no Atlassian connector, write `<folder>/jira.json` yourself as `{"source": "jira", "status": "unavailable", "reason": "no Atlassian connector"}` instead of launching that subagent. The same for mail, teams and calendar without the Microsoft 365 connector.

## 3. Render

Run `<report> render --lang <es|en>` (the user's language; `en` for any other).

- If it prints `NOT READY`, send each listed problem back to the subagent of that source (SendMessage) and render again. After two failed rounds for a source, write it as `unavailable` with the reason and render again. Never skip this loop.
- It also writes `fixes.json` with the numbered Jira fixes.

## 4. Answer

1. Print everything the render printed **above** the `<!--` line, exactly as it is.
2. Add **the daily script** (below), written only from the facts **below** the `<!--` line. Never show those facts as they are.
3. End with one question: which Jira fixes to apply (by number, or none), and whether to start a review (`/dev-flow:review-pr <n>`).

### Daily script

What the user will say at the daily scrum, in their language, following Scrum: for the team, not a report for a manager. 4–6 short bullets, under a minute:

- **Sprint goal** (one line, if the facts have one) and the release phase if the cut is close.
- **Yesterday:** what moved the sprint forward, by ticket, from `yesterday`. Group small things; skip meetings and reviews unless they unblocked someone.
- **Today:** finish before starting (*stop starting, start finishing*): the `first things`, then the `in progress` ticket closest to done.
- **Impediments / I need:** from `possible impediments`, naming who could help. "None" if empty.
- **After the daily:** topics for a longer talk with someone specific, if any.

Mark with `(?)` anything the facts don't confirm.

## 5. Apply Jira fixes (only the approved numbers)

Read `<folder>/fixes.json`. For each approved number:

- `transition`: get the issue's transitions (find the operation with `discover`), pick the one that leads to `target`, and run `transitionJiraIssue`. If no transition leads there, say so; don't pick another.
- `assign`, `estimate`: `editJiraIssue` (assignee = the accountId in `jira.json`; for the estimate, ask the user the new remaining time first).
- `ask`, `raise`: these are prompts for the user, not Jira changes. If they want a comment, show its text first, then `addOrEditJiraIssueComment`.

Report one line per fix, with any failure verbatim.

# Repo mode

Run inside a repo. If `gh` isn't logged in, say so and do only step 2.

1. Run `<plugin>/scripts/repo_info.py` (repo, base branch and GitHub repo) and `<plugin>/scripts/my_stories.py` (my open story branches) at the same time.
2. **PRs** with `gh -R <github>`: waiting for my review (`gh pr list --search "review-requested:@me" --json number,title,author,createdAt,isDraft`) and mine (`gh pr list --author @me --json number,title,baseRefName,reviewDecision,mergeable,statusCheckRollup,isDraft`). For each PR, one line of what it is and one line of what I have to do: review it, answer comments, fix CI, resolve conflicts, or nothing (waiting).
3. **What's new in the last 24 h** on `origin/<base>` and each story branch: `git log --since="24 hours ago" --no-merges --format="%h %an %s"`, grouped by branch, skipping branches with no changes. Say whether any of my open PRs may be affected (its base moved, or it touches the same files: `git diff --stat`).
4. **Answer** with `Today's PRs` and `What's new`, and at most 3 next steps.
