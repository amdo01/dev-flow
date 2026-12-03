---
name: good-bye
description: 'Trigger: good-bye, end of the day, fill worklogs, log hours, time sheet. Fills the pending Jira worklogs for every workday not filled yet and gives the time sheet to copy into your HR tool, from local git repos and worktrees, GitHub PRs and reviews, the Outlook calendar and Teams.'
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

Run these in parallel:

- **Commits, worktrees and GitHub:** `python3 <plugin>/scripts/activity.py <first day> <last day>` (`python` on Windows). It takes about 30 s and prints, in the `timezone`:
  - **Local git:** for every repo under the worktrees folder and `repos`, my commits with their branch and the worktree activity. `reset: moving to HEAD` usually means a tool (like Herdr) opened that worktree; a rebase or amend is also work on that ticket.
  - **GitHub (`github.owner`):** my PRs and the reviews I submitted on other people's PRs, then my commits. A review's time goes to the colleague's PR ticket. Review times are exact. For my PRs the times are creation and last update, and anyone's comment or merge moves the update time, so use them as a hint, not as proof.
  - Each PR line has a `tickets` column with the Jira keys from the PR description, the branch's key first. The PR's ticket is the first one; the others are related tickets, not where the time goes. If a PR has no key in its description, the column falls back to the branch name. For local commits with no PR, the key comes from the branch (`feature/BAR-1376-...` → BAR-1376).
- **Calendar:** `outlook_calendar_search` with query `*`, the date range and `order: oldest`. Page with `offset` until there is no `nextOffset`. The result is large, so extract it with `jq` from the saved file. Ignore `isCancelled` events and all-day "Casa" events. Ignore `showAs: free` lab reservations unless Teams shows the user joined.
- **Teams:** if there are 1–2 days, call `chat_message_search` yourself with query `*`, sender = the user's email and the range. For more days, delegate to one subagent so the messages stay out of the main context. Either way, compute the time from the message `id` (epoch ms), not `createdDateTime`, which is sometimes shifted. Convert it to the `timezone`. Return time blocks per day with the topic in a few words, ticket keys, and who it was with.
- **Ticket titles:** one `searchJiraIssuesUsingJql` with `key in (...)` for every key seen, to name them in the table and check the assignee and status.

## 3. Propose

Show one table per day. Each row has: start time · ticket · duration · evidence, marked **✓** (commit/calendar), **≈** (deduced from Teams) or **❓** (gap or unknown ticket). Each day adds up to its `workday_hours`. Show totals per day and per ticket. Below the table, ask about every ❓ in one go.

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
