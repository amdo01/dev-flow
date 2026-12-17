---
name: good-morning
description: 'Trigger: good morning, start the day, what PRs do I have, what is pending, prepare my daily. Morning summary. With a work setup (github.owner plus the Jira or Microsoft 365 connector) it covers the whole GitHub organization (reviews requested, follow-ups, mentions, your PRs and what each needs), checks your Jira board is up to date, lists pending and overdue mail and Teams conversations, today''s meetings, and drafts your script for the daily scrum. Otherwise it summarises the PRs and changes of the current repo.'
allowed-tools: Bash(python3 *), Bash(python *), Bash(git *), Bash(gh *)
metadata:
  version: '2.0'
---

# Activation Contract

Load when the user runs `/dev-flow:good-morning` or asks how their day starts: PRs to review, what is pending, what changed, or help with the daily. Answer in the user's language.

# Configuration and mode

Run `<plugin>/scripts/config.py` first (`<plugin>` is two folders above this skill's base directory). Values in `code` below come from it.

- **Work mode** when `github.owner` is set **and** this session has the Atlassian or the Microsoft 365 connector. It covers the whole organization and every source; it does not need to run inside a repo. Skip any source whose connector is missing and say so in one line.
- **Repo mode** otherwise: only the current repo (section *Repo mode* at the end).

# Hard Rules

- GitHub, mail, Teams and calendar are read-only: never comment, approve, merge, push, reply, send or mark anything.
- Jira: never change anything before the user approves the proposed fixes (step 5).
- Short is the point. The answer must fit on one screen: one line per item, no padding, no repeated items across sections. Cap each list (5 lines, then `+N more`), and put the details the user may want later behind an offer, not in the summary.
- Every claim comes from what you read. If a source fails, say so instead of guessing.

# Paths

Write commands with absolute paths, not shell variables (`P=…; python3 $P/…`): the permission check rejects variables it can't resolve. Run the scripts with `python3` (`python` on Windows).

# Work mode

## 1. Gather (in parallel)

Run these at the same time. Keep the raw output out of the answer.

- **GitHub:** `python3 <plugin>/scripts/github_inbox.py`. It prints the window it uses (`since` = start of the previous workday) and, across the org: PRs waiting for my review, follow-ups on PRs I reviewed (new commits, replies, answered threads), mentions, my open PRs with what each needs (`TODO:` is mine, `waiting:` is others'), PRs merged since (marking merges into a story branch one of my PRs uses) and issues assigned to me.
- **Yesterday's work:** `python3 <plugin>/scripts/activity.py <previous workday> <previous workday>` in the background (commits, edited files, Claude sessions, PRs and reviews of that day). It feeds the daily script and the Jira checks.
- **Jira subagent** (when the Atlassian connector exists). Give it `jira.site`, `jira.projects`, the `since` window and the `timezone`, and ask it to return compact lines, not raw JSON:
  1. cloudId with `getAccessibleAtlassianResources`, accountId with `atlassianUserInfo`.
  2. My board: `searchJiraIssuesUsingJql` with `assignee = currentUser() AND (sprint in openSprints() OR statusCategory = "In Progress") AND project in (<projects>)` (drop the project filter when `jira.projects` is empty), fields `summary,status,issuetype,parent,priority,updated,duedate,timeoriginalestimate,timeestimate,timespent,subtasks,labels`, `view: "evidence"`. One line per issue: `key | type | status | parent | updated | due | estimate/remaining/spent | subtasks done/total`. Also the active sprint's name, end date and goal if the response carries them.
  3. Parents: the same fields for the parent stories of those issues, to check them against their subtasks.
  4. Comments by others since `since` on issues where I'm assignee, reporter or watcher (`(assignee = currentUser() OR reporter = currentUser() OR watcher = currentUser()) AND updated >= "<since>"`, then `listJiraIssueComments` on those). Return `key | author | time | first 120 characters`, and mark comments that mention me or ask a question nobody has answered.
- **Mail, Teams and calendar subagent** (when the Microsoft 365 connector exists). Give it the user's email (`get_me`), the `timezone`, the `since` window and a lookback of 5 workdays, and ask it to page every search until there is no `nextOffset`, and to return compact lines only:
  1. **Mail waiting for me:** `outlook_email_search` with `recipient` = my email and `afterDateTime` = the lookback; then my sent mail (`sender` = my email) for the same range. A thread is pending when someone else wrote last and it expects something from me (a question, a request, I'm in To rather than CC, or it names me). Skip newsletters, notifications and automated senders (Jira, GitHub, CI, calendar invites, no-reply). Also `flagStatus: "flagged"` (always pending). Return `received | from | subject | what they want, in a few words | new or overdue (older than one workday)`.
  2. **Teams waiting for me:** `chat_message_search` with query `*`, `recipient` = my email and the lookback; plus my own messages (`sender` = my email) to know who wrote last in each chat; plus a search with my first name as query for channel mentions. Use each message's `id` (epoch ms) for its time. A conversation is pending when its last message is not mine and it is a 1:1, mentions me, or asks me something. Return `chat or channel | who | time of last message | what they want | new or overdue`.
  3. **Today's calendar:** `outlook_calendar_search` with query `*`, today, `order: oldest`. Skip cancelled and declined events and `showAs: free`. Return `start–end | subject | organizer`, and say which one is the daily.

## 2. Cross-check

- GitHub against Jira, by the ticket key in each PR branch or title. Jira keys: `jira.projects`, or any `ABC-123`.
- Merge duplicates: a PR that is both waiting for my review and mentions me appears once.
- Age everything in workdays. Overdue = waiting for me for more than one workday.

## 3. Jira board checks

Flag only what is actually inconsistent, each with the fix you propose:

| Situation | Proposed fix |
|---|---|
| A PR of mine is open for the ticket but its status is still To Do / In Progress | Move to the review status of its workflow |
| Its PR was merged but the ticket still shows In Progress / In Review | Move to the next status after review (as the team's workflow names it) |
| Work exists (branch, worktree, commits, Claude sessions) but the ticket is To Do or not assigned to me | Move to In Progress / assign it to me |
| In Progress with no activity in 2+ workdays (no commits, edits, PR updates or Jira changes) | Ask: blocked? Then flag it or add a comment with the impediment |
| Every subtask is done but the story is still open, or a subtask is in progress while its story is To Do | Move the story |
| Time spent above the original estimate, or remaining is 0 while the ticket is open | Update the remaining estimate |
| Due date passed, or the sprint ends within 2 workdays with the ticket not started | Raise it in the daily |
| A comment from someone else asks me something and nobody answered | Answer it (in the summary, not now) |

Get the exact status names from the issue's transitions (find the operation with `discover`) before proposing a move.

## 4. Answer

Use these sections, in this order, and skip any that is empty:

1. **First things** — at most 5 actions for today, in priority order: things blocking others first (reviews requested from me, replies others wait for, my PRs with `TODO`), then my own work. One line each, with the link or key.
2. **PRs** — three short groups: *to review* (repo#n, author, age, direct or via team), *follow-ups* (what changed), *mine* (only the ones with `TODO`, plus one line `N waiting on others`). Old PRs (idle 30+ days): one line with the count and the keys, suggesting to close or revive them.
3. **Jira** — the inconsistencies from step 3, one line each with the fix, and the unanswered comments.
4. **Mail and Teams** — pending items, overdue first: who, what they want, since when.
5. **Today** — the meetings in one or two lines, with the daily's time.
6. **Daily script** (below).

Finish with the questions in one go: whether to apply the Jira fixes (list them by number), and whether to start a review (`/dev-flow:review-pr <n>`).

### Daily script

Draft what the user will say at the daily scrum, in their language, following Scrum:

- It's for the team, not a report for a manager: progress towards the **sprint goal** (name it if known), what I need from others, and impediments. Under a minute to say: 4–6 short bullets.
- **Yesterday:** what moved the sprint forward, by ticket (from `activity.py`, PRs, reviews done and Jira changes). Group small things; skip meetings.
- **Today:** what I'll finish before starting anything new (*stop starting, start finishing*): reviews others wait for, my PRs close to merging, then the next ticket.
- **Impediments / I need:** PRs waiting for review for over a day (name who could review), failing CI I can't fix myself, unanswered questions blocking me, overdue tickets. Say "none" if there are none.
- **After the daily:** topics that need a longer talk with someone specific, so they don't take the daily's time.

Mark with `(?)` anything the user should confirm, such as what they plan to do today if the evidence doesn't say.

## 5. Apply Jira fixes (only after the OK)

Apply only the fixes the user approved: `transitionJiraIssue` for status changes, `editJiraIssue` for estimates, assignee or flag, `addOrEditJiraIssueComment` for comments (in the user's language; show the text first). Report each result in one line, and any failure verbatim.

# Repo mode

Run inside a repo. If `gh` isn't logged in, say so and do only step 2.

1. Run `<plugin>/scripts/repo_info.py` (repo, base branch and GitHub repo) and `<plugin>/scripts/my_stories.py` (my open story branches) at the same time.
2. **PRs** with `gh -R <github>`: waiting for my review (`gh pr list --search "review-requested:@me" --json number,title,author,createdAt,isDraft`) and mine (`gh pr list --author @me --json number,title,baseRefName,reviewDecision,mergeable,statusCheckRollup,isDraft`). For each PR, one line of what it is and one line of what I have to do: review it, answer comments, fix CI, resolve conflicts, or nothing (waiting).
3. **What's new in the last 24 h** on `origin/<base>` and each story branch: `git log --since="24 hours ago" --no-merges --format="%h %an %s"`, grouped by branch, skipping branches with no changes. Say whether any of my open PRs may be affected (its base moved, or it touches the same files: `git diff --stat`).
4. **Answer** with `Today's PRs` and `What's new`, and at most 3 next steps.
