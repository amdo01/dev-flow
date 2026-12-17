---
name: good-morning
description: 'Trigger: good morning, start the day, what is pending, prepare my daily. Morning secretary: what you left pending (your and your team''s PRs, your Jira board, unanswered Teams, unread mail from people) and a script for the daily scrum; repo PRs only without a work setup.'
allowed-tools: Bash(python3 *), Bash(python *), Bash(git *), Bash(gh *)
metadata:
  version: '4.3'
---

# Activation Contract

Load when the user runs `/dev-flow:good-morning` or asks how their day starts: what is pending, PRs to review, or help with the daily. Answer in the user's language.

The goal is a morning secretary: "yesterday / this week / this sprint you left this pending", short, then the daily script. Scope comes from the config: `github.team` (only PRs by you and these logins), `jira.board` (only these projects, only your issues), `mail.ignore` (senders that are never people).

# Mode

Run `<plugin>/scripts/config.py` first (`<plugin>` is two folders above this skill's base directory).

- **Work mode** when `github.owner` is set **and** this session has the Atlassian or the Microsoft 365 connector. It covers the whole organization; it does not need to run inside a repo.
- **Repo mode** otherwise (section at the end).

# Hard Rules

- The script `morning_report.py` decides what goes in the summary: which items are pending, the Jira board warnings, the release risk, the priorities, the caps. Do not add, drop, reorder or reword its items, and do not compute any of that yourself.
- Never write a source file (`jira.json`, `mail.json`, `teams.json`, `calendar.json`) with made-up data. Partial data is allowed only as the schemas say (page caps, listed in `capped`). The only file you may write yourself is an `unavailable` one, for a connector this session doesn't have.
- GitHub, mail, Teams and calendar are read-only: never comment, approve, merge, push, reply, send or mark anything.
- Jira: change nothing until the user approves board warnings by number or ticket (step 5), and then only those.

# Paths

Write commands with absolute paths, not shell variables (`P=…; python3 $P/…`): the permission check rejects variables it can't resolve. Run the scripts with `python3` (`python` on Windows). `<report>` below is `python3 <plugin>/scripts/morning_report.py`.

# Work mode

Every step runs, in this order, every time.

## 1. Init

Run `<report> init` (about 30 s). It writes today's folder with GitHub (`github_inbox.py`) and local activity (`activity.py`) and prints the folder, the windows, the Jira keys to fetch and the sources still to collect. If it prints `ERROR`, tell the user and stop.

## 2. Collect the four sources, in parallel

Launch three subagents in a single message: **jira**, **mail**, and **teams + calendar** (one subagent for both). Use `subagent_type: "general-purpose"` and `model: "sonnet"` for all three: collecting is mechanical and the page caps keep it small. Give each exactly this, with nothing added about what to look for:

> Run `<report> schema <source>` (for teams + calendar: `<report> schema teams calendar`) and follow its instructions exactly, read-only. Do it yourself: never launch subagents. The schema already prints the inputs and the tools to load. The user's language is `<language>`. Write the file with the Write tool, then run `<report> check` and fix every problem it lists for your source. Reply with one line per source: item count, pages read, capped searches, anything that failed.

While they run, wait: don't poll, read their files or start other work. The schemas cap every search (Teams: previous workday only, up to 8 pages fetched in parallel; mail: only unread mail this week, then at most 12 small lookups for details), so a run should stay around 40 connector calls in total.

If this session has no Atlassian connector, write `<folder>/jira.json` yourself as `{"source": "jira", "status": "unavailable", "reason": "no Atlassian connector"}` instead of launching that subagent. The same for mail, teams and calendar without the Microsoft 365 connector.

## 3. Render

Run `<report> render --lang <es|en>` (the user's language; `en` for any other).

- If it prints `NOT READY`, send each listed problem back to the subagent of that source (SendMessage) and render again. After one failed round for a source, write it as `unavailable` with the reason and render again. Never skip this loop, and never collect a source again from scratch.

## 4. Answer

1. Print everything the render printed **above** the `<!--` line, exactly as it is, with nothing before it. It already lists each item once: don't repeat any of it.
2. Add **the daily script** (below), written only from the facts **below** the `<!--` line. Never show those facts as they are.
3. End with one question, in the user's language: which board warnings to apply in Jira (by number, by ticket, all, or none), only if there are any; and, if there are PRs to review, whether to start a review (`/dev-flow:review-pr <n>`).

### Daily script

What the user will say at the daily scrum, in their language, for the team, under a minute. Exactly three blocks, 1–3 short bullets each:

- **Ayer / Yesterday:** what moved forward, by ticket, from `yesterday`. Group small things; reviews only if they unblocked someone.
- **Bloqueos / Blockers:** from `possible impediments`, naming who could help. "Ninguno" / "None" if empty.
- **Hoy / Today:** finish before starting: the `first things`, then the `in progress` ticket closest to done.

Name tickets as the summary does (`OEO-196 Guardar errores en el payout`), never a bare key or a PR number alone. Mark with `(?)` anything the facts don't confirm.

## 5. Apply board warnings (only what the user approved)

Read `<folder>/fixes.json`: a list of numbered warnings, each with its `fixes` (`kind`, `key`, `target`). An approved number applies all its fixes; an approved ticket applies only that ticket's fixes. For each fix:

- `transition`: get the issue's transitions (find the operation with `discover` once, then reuse it), pick the one that leads to `target`, and run `transitionJiraIssue`. If no transition leads there, say so; don't pick another.
- `assign`: `editJiraIssue` with assignee = the `account_id` in `jira.json`.
- `estimate`: ask the user the new remaining time first, then `editJiraIssue`.
- `ask`, `raise`: prompts for the user, not Jira changes. If they want a comment, show its text first, then `addOrEditJiraIssueComment`.

Independent fixes go in parallel. Report one line per ticket (done, or the failure verbatim).

# Repo mode

Run inside a repo. If `gh` isn't logged in, say so and do only step 2.

1. Run `<plugin>/scripts/repo_info.py` (repo, base branch and GitHub repo) and `<plugin>/scripts/my_stories.py` (my open story branches) at the same time.
2. **PRs** with `gh -R <github>`: waiting for my review (`gh pr list --search "review-requested:@me" --json number,title,author,createdAt,isDraft`) and mine (`gh pr list --author @me --json number,title,baseRefName,reviewDecision,mergeable,statusCheckRollup,isDraft`). For each PR, one line of what it is and one line of what I have to do: review it, answer comments, fix CI, resolve conflicts, or nothing (waiting).
3. **What's new in the last 24 h** on `origin/<base>` and each story branch: `git log --since="24 hours ago" --no-merges --format="%h %an %s"`, grouped by branch, skipping branches with no changes. Say whether any of my open PRs may be affected (its base moved, or it touches the same files: `git diff --stat`).
4. **Answer** with `Today's PRs` and `What's new`, and at most 3 next steps.
