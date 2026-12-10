---
name: good-bye
description: 'Trigger: good-bye, end of the day, fill worklogs, log hours, time sheet. Fills the pending Jira worklogs for every workday not filled yet and gives the time sheet to copy into your HR tool, from local repos and worktrees (commits, edited files, Claude Code sessions), GitHub PRs and reviews, Jira comments and changes, Outlook mail and calendar, and Teams.'
argument-hint: '[days to fill: 2026-11-20, since Monday…; empty = every pending day]'
metadata:
  version: '1.0'
---

# Activation Contract

Load when the user runs `/dev-flow:good-bye [days]` or asks to fill their Jira worklogs, impute hours, or get their time sheet. Answer in the user's language.

# Configuration

Run `<plugin>/scripts/config.py` before anything else (`<plugin>` is two folders above this skill's base directory). Every value below in `code` comes from it:
- `workday`: the schedule per weekday; `workday_hours`: the hours it adds up to (the daily total).
- `worklog`: the tickets for meetings, admin, training and releases, plus the user's `extra_rules`.
- `jira.site`, `jira.projects`, `github.owner`, `repos`, `timezone` (empty: the computer's local time).

If `jira.site` or any of the four `worklog` tickets is empty, stop: tell the user which keys are missing and to add them to the file `config.py --path` prints. If `github.owner` is empty, carry on without GitHub and say so.

# Hard Rules

- Never write anything to Jira before the user approves the proposal table.
- Never invent work for a gap with no evidence: mark it ❓ and ask. If the user says to fill it with whatever you find, fill it with the most likely ticket from nearby evidence and say which one you used.
- Every workday must add up exactly to its `workday_hours`.
- Do not touch days that are already complete. For a partially filled day, fill only the remainder.
- Never delete or edit existing worklogs unless the user asks.

# Rules for the hours

| What | Where |
|---|---|
| Development | The PR's ticket (from its description), or the branch / worktree name when there is no PR (`feature-ABC-123-...` → ABC-123) |
| Meetings and company events (daily, refinement, weekly, company lunch…) | `worklog.meetings` |
| Admin (vacation, access requests, HR) | `worklog.admin` |
| Training | `worklog.training` |
| Releases, hotfixes, deploys, monitoring | `worklog.releases` |
| Reviewing a colleague's PR | The colleague's ticket |
| Anything in `worklog.extra_rules` | What the rule says (the user's own rules win over this table) |

- Usual schedule: `workday`. The gap between its blocks is lunch (ignore Teams gaps there).
- The user may run coding agents in parallel, so commits on two tickets can overlap. Split the block between them.
- Jira: the site `jira.site`; get its cloudId with `getAccessibleAtlassianResources`.

# Paths

Write commands with absolute paths, not shell variables (`P=…; python3 $P/…`): the permission check rejects variables it can't resolve.

# Steps

## 1. Find the pending days

1. Candidate days: workdays from 15 workdays ago up to today (inclusive). If the user passed a date or range, use that.
2. Load your accountId with `atlassianUserInfo`. Then run `searchJiraIssuesUsingJql` with `worklogAuthor = currentUser() AND worklogDate >= "<first day>"`, fields `["summary","worklog"]`.
3. The response is large (often over 100 KB): extract it with `jq` (or Python) from the saved file instead of reading it. Add up your own worklogs (`author.accountId` = yours) per day of `started`. When `worklog.truncated` is true for an issue (common for the `worklog` tickets), run `listJiraIssueWorklogs` with `startedAfter` for that issue instead.
4. Pending = days below their daily total, including days before the user started using this skill. For each one, note how much is missing.
   - **Today, before the workday ends** (the end of today's last `workday` block): do not fill the rest of the day with guesses. Show what the evidence covers so far, then ask whether to wait and run `good-bye` again at the end of the day, or to fill the rest from what the user says they will work on.
5. Check the calendar for vacations, holidays or all-day absences. Ask about those days instead of filling them.

## 2. Gather evidence for the pending days

Be exhaustive: every source below, for every pending day, every page of results. A partial read is the main way this skill goes wrong, so never stop at the first page and never skip a source because another one already "looks enough". Get the user's email and name with `get_me` first.

With more than 2 pending days, run the sources as parallel subagents (one per source: Jira, mail, Teams, calendar), so their raw output stays out of the main context. Give each one the date range, the `timezone`, the user's email, accountId and the cloudId, and ask it to return **every** item as one line `day | start–end | ticket keys or topic | who with | evidence`, plus a count of items read per day. Run the local script yourself.

- **Local work:** `python3 <plugin>/scripts/activity.py <first day> <last day>` (`python` on Windows). It can take a few minutes over a long range: run it in the background and wait for it. It covers every repo, worktree and loose folder under the worktrees folder and `repos`, and prints in the `timezone`:
  - **Commits** with their branch, including the ones GitHub created when my PRs were merged (a commit on develop/master/release whose subject ends in `(#n)` is PR n being merged: it marks the merge, not the work), and **worktree activity** (reflog). `reset: moving to HEAD` usually means a tool (like Herdr) opened that worktree; a rebase or amend is also work on that ticket.
  - **Files edited**: blocks of continuous saving per repo, worktree or loose folder, committed or not. This is the main evidence for work that has no commit yet. Lines marked `bulk` are checkouts, pulls or installs: they only show the folder was opened then. Loose folders and files named after a ticket (`OEO-170`, `OEO-472.xlsx`) count for that ticket.
  - **Claude Code sessions**: blocks of prompts per folder, with the first prompt. The folder or the prompt usually names the ticket. Sessions survive removed worktrees, so they also cover work whose worktree is gone.
  - **GitHub (`github.owner`)**: my PRs and the reviews I submitted on other people's PRs, then my commits. A review's time goes to the colleague's PR ticket. Review times are exact. For my PRs the times are creation and last update, and anyone's comment or merge moves the update time, so use them as a hint, not as proof.
  - Each PR line has a `tickets` column with the Jira keys from the PR description, the branch's key first. The PR's ticket is the first one; the others are related tickets, not where the time goes. For local work with no PR, the key comes from the branch or folder name (`feature/BAR-1376-...` → BAR-1376).
- **Jira activity:** everything the user did in Jira, not only worklogs.
  - `getWorkActivity` with `activity: "all"`, `types: "jira,comments,docs"`, `from`/`to` as ISO datetimes with the `timezone` offset, `itemsPerSection: "100"`, `hydrate: "summary"`. If a section reports more items than it returned, narrow the window (one day at a time).
  - Also `searchJiraIssuesUsingJql` with `issuekey in updatedBy(currentUser(), "<first day>", "<last day> 23:59")`, fields `["summary","status","assignee","comment"]`, all pages. For each issue, keep the user's comments created in range (exact time) and, from the issue's changelog (`getJiraIssue` with `expand: "changelog"`; if that isn't accepted, find the changelog operation with `discover`), the user's own changes in range (transitions, edits, assignments).
  - A comment or transition is a timestamp on that ticket: it anchors a block but does not prove its length; size it with the evidence around it.
- **Mail:** `outlook_email_search` with `sender` = the user's email, `afterDateTime`/`beforeDateTime` for the range, `limit: 25`, paging with `offset` until there is no `nextOffset` (this finds the mail they sent: replies, forwards, new threads). Then the same without `sender` and with `recipient` = the user's email, to see the threads they were part of. Keep subject, time, the other people and any ticket key. A sent mail is exact; received mail is only context.
- **Teams:** `chat_message_search` with query `*`, `sender` = the user's email and the range, `limit: 25`, paging with `offset` until there is no `nextOffset`. This includes 1:1, group, meeting and channel messages. If a day has a gap with no other evidence, also search that window without `sender` to see the conversations the user was in. Compute each message's time from its `id` (epoch ms), not `createdDateTime`, which is sometimes shifted, and convert it to the `timezone`. Group messages into blocks per conversation with the topic in a few words, ticket keys and who it was with.
- **Calendar:** `outlook_calendar_search` with query `*`, the date range and `order: oldest`, `limit: 25`, paging with `offset` until there is no `nextOffset`. The result is large, so extract it with `jq` from the saved file. Ignore `isCancelled` events, events the user declined, and all-day out-of-office reminders that aren't real absences. Ignore `showAs: free` reservations unless Teams or other evidence shows the user was there.
- **Ticket titles:** one `searchJiraIssuesUsingJql` with `key in (...)` for every key seen in any source, to name them in the table and check the assignee and status.

Before proposing, check coverage: for every pending day, list how many items each source returned (commits, file blocks, Claude blocks, PR/review events, Jira comments/changes, mails sent, Teams messages, meetings). A source with 0 items on a workday is suspicious: re-run it for that day before accepting it, and say in the proposal if it stays empty. Never mark a gap ❓ until all sources have been checked for that window.

## 3. Propose

Show one table per day. Each row has: start time · ticket · duration · evidence, marked **✓** (commit, saved files, Claude session, Jira change, sent mail or meeting), **≈** (deduced from Teams or nearby evidence) or **❓** (gap or unknown ticket). Under each day, one line with the per-source counts from the coverage check. Each day adds up to its `workday_hours`. Show totals per day and per ticket. Below the table, ask about every ❓ in one go.

Ask for the OK to write it to Jira.

## 4. Write to Jira

Use `executeWrite` with `addOrEditJiraIssueWorklog` (`issueIdOrKey`, `timeSpent` like `1h 45m`, `started`, and a short `comment` in the user's language).

- `started` must carry the `timezone` offset for that date (it changes with daylight saving time). Get it with `python3 -c "import datetime,zoneinfo;print(datetime.datetime.fromisoformat('<day>T12:00').replace(tzinfo=zoneinfo.ZoneInfo('<timezone>')).strftime('%z'))"`.
- Write the first one alone. If it works, send the rest in parallel batches of one or two days.
- Afterwards, list the day totals again from the responses. Report any failure verbatim.

## 5. Time sheet

This session has no browser access, so do not try to open the HR tool. Give the user a table to copy, with one row per day written to Jira in this run: date, then entry and exit times from that day's `workday` blocks, and the day total. Remind them to skip any day their HR tool shows as a holiday or absence.

## 6. Close

Summarise in a few lines: days filled, hours per ticket, the time-sheet table, and anything left pending.
