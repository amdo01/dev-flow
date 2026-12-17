# dev-flow

A Claude Code plugin for our development workflow: start a Jira subtask with its branch and worktree, get a morning summary, review and close PRs, and fill your worklogs at the end of the day.

These are Claude skills, so they work the same on macOS, Linux and Windows and use Claude's connectors (Jira, Outlook, Teams) instead of API tokens. With [Herdr](https://herdr.dev) installed they open spaces and tabs there; without it they work in the current Claude session.

## Commands

| Command | What it does |
|---|---|
| `/dev-flow:new-subtask ABC-123` | Creates the ticket's branch with the name Jira suggests, in a new worktree, installs dependencies and opens a Claude session that plans it. A sub-task gets a `feature/` branch from its story's branch, which is created from develop if missing. A story gets a `story/` branch from develop. |
| `/dev-flow:good-morning` | Morning secretary. With a work setup: what you left pending (PRs by you and your `github.team`, your issues on the `jira.board` projects with board fixes you approve, unread mail from real people this week), today's meetings, the release calendar, and a script for the daily scrum (yesterday, blockers, today). Board fixes follow each issue type's workflow from `jira.flow` and are applied through legal transitions only. Otherwise: the current repo's PRs and what landed in the last 24 h |
| `/dev-flow:review-pr [n]` | Picks a PR and reviews it |
| `/dev-flow:close-pr [branch]` | Removes a merged PR's worktree, Herdr space and local branch |
| `/dev-flow:good-bye [days]` | Fills pending Jira worklogs from git, GitHub, your calendar and Teams, and gives you the time sheet for your HR tool |
| `/dev-flow:my-stories` | Your open story branches |

Run them inside a repo, except `good-bye` and `good-morning` with a work setup. None of them pushes, deletes or writes to Jira before showing you what it will do and asking.

## Install

1. Install [Claude Code](https://claude.com/claude-code), `git`, `gh` (logged in) and Python 3.
2. In claude.ai → Settings → Connectors, connect **Atlassian** (for `new-subtask`, `good-morning` and `good-bye`) and **Microsoft 365** (for `good-morning` and `good-bye`).
3. Clone the repo and run the installer:

   ```sh
   git clone <this repo's URL> dev-flow
   python3 dev-flow/install.py      # Windows: python dev-flow\install.py
   ```

   With several Claude accounts, run it again with `--claude-dir <folder>` for each extra one.

To update, run `git pull`, then `claude plugin marketplace update dev-flow` and `claude plugin update dev-flow@dev-flow`, and restart Claude. Claude keeps a copy of each version, so a change only reaches it when `version` in `.claude-plugin/plugin.json` goes up.

## Configuration

[`config/defaults.json`](config/defaults.json) has neutral defaults. Put your team's values, and anything just for you, in `~/.config/dev-flow/config.json`; it only needs the keys you change. A team can share one such file and each person adds their own lines. For example:

```json
{
  "timezone": "Europe/Berlin",
  "jira": { "site": "acme.atlassian.net", "projects": ["ABC", "XYZ"], "board": ["ABC"] },
  "github": { "owner": "acme", "team": ["teammate1", "teammate2"] },
  "mail": { "ignore": ["noreply", "notifications@github.com", "datadog"] },
  "repos": ["~/code/acme"],
  "worklog": {
    "meetings": "ABC-1", "admin": "ABC-1", "training": "ABC-2", "releases": "ABC-3",
    "extra_rules": ["Support for customer X → ABC-42"]
  },
  "releases": {
    "branch": "develop",
    "calendar": [
      { "version": "v1.4.0", "sprint_start": "2027-01-04", "sprint_end": "2027-01-22",
        "regression_start": "2027-01-25", "regression_end": "2027-01-29", "deploy": "2027-02-01" }
    ]
  }
}
```

`jira.flow.<PROJECT>.workflows` describes each issue type's workflow (`types`, `order`, `transitions` and the states `start`, `review`, `qa`, `merge_wait`, `release`, `done`, `tested`, or `resolved` for incident flows; `asks` lists transitions that need a field). `jira.board` limits good-morning to your squad's projects (default: all of `jira.projects`), `github.team` to PRs by you and those logins (default: the whole organization), and `mail.ignore` lists sender fragments that are never a person.

`python3 scripts/config.py` prints the merged result.

| Key | Used for |
|---|---|
| `jira.site` | Your Jira site. Required by `new-subtask` and `good-bye` |
| `jira.projects` | Ticket prefixes to look for in PRs and branches. Empty: any `ABC-123` |
| `github.owner` | GitHub organization or user `good-morning` and `good-bye` search. Empty: `good-bye` skips GitHub and `good-morning` only looks at the current repo. With it and the Jira or Microsoft 365 connector, `good-morning` runs its work mode |
| `repos` | Folders with your repos, for `good-bye` |
| `worktrees` | Where worktrees go. Empty: Herdr's worktrees folder, or `~/.herdr/worktrees` |
| `workday` | Working hours per weekday (default 9–13 and 14–17, Monday to Friday); the daily total comes from them |
| `worklog` | Tickets for meetings, admin, training and releases (required by `good-bye`), plus your `extra_rules` |
| `jira.flow` | Per project (or `default`): the workflow's statuses in `order`, and which one is `start`, `review`, `merged` (where a ticket goes when its PR is merged) and `tested` (safe to release). `good-morning` uses it to propose status fixes and to spot untested work. Empty: only Jira's status categories are used |
| `releases` | `branch` the releases are cut from (default `develop`) and the `calendar`: one entry per release with `version`, `sprint_start`, `sprint_end`, `regression_start` (the cut), `regression_end` and `deploy`. `good-morning` warns about your work in that branch that isn't tested before it goes into a release |
| `review_command` | Skill that `review-pr` uses. Empty: `/code-review` |
| `timezone` | Timezone for worklogs. Empty: the computer's |

## Layout

`skills/<command>/SKILL.md` holds each command. `scripts/` holds the Python helpers they use: config, repo info, branch names, your stories, activity for worklogs, the GitHub organization inbox, and `morning_report.py`, which gathers, checks and renders the morning summary (sources are cached in `~/.cache/dev-flow/morning/<date>`). `.claude-plugin/` makes this repo both the plugin and its marketplace.
