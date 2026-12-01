# dev-flow

A Claude Code plugin for our development workflow: start a Jira subtask with its branch and worktree, get a morning summary, review and close PRs, and fill your worklogs at the end of the day.

These are Claude skills, so they work the same on macOS, Linux and Windows and use Claude's connectors (Jira, Outlook, Teams) instead of API tokens. With [Herdr](https://herdr.dev) installed they open spaces and tabs there; without it they work in the current Claude session.

## Commands

| Command | What it does |
|---|---|
| `/dev-flow:new-subtask OEO-574` | Creates the ticket's branch with the name Jira suggests, in a new worktree, installs dependencies and opens a Claude session that plans it. A sub-task gets a `feature/` branch from its story's branch, which is created from develop if missing. A story gets a `story/` branch from develop. |
| `/dev-flow:good-morning` | PRs waiting for your review, the state of yours, and what landed in the last 24 h |
| `/dev-flow:review-pr [n]` | Picks a PR and reviews it |
| `/dev-flow:close-pr [branch]` | Removes a merged PR's worktree, Herdr space and local branch |
| `/dev-flow:good-bye [days]` | Fills pending Jira worklogs from git, GitHub, your calendar and Teams, and gives you the Factorial time sheet |
| `/dev-flow:my-stories` | Your open story branches |

Run them inside a repo, except `good-bye`. None of them pushes, deletes or writes to Jira before showing you what it will do and asking.

## Install

1. Install [Claude Code](https://claude.com/claude-code), `git`, `gh` (logged in) and Python 3.
2. In claude.ai → Settings → Connectors, connect **Atlassian** (for `new-subtask` and `good-bye`) and **Microsoft 365** (for `good-bye`).
3. Clone the repo and run the installer:

   ```sh
   gh repo clone amdo01/dev-flow
   python3 dev-flow/install.py      # Windows: python dev-flow\install.py
   ```

   With several Claude accounts, run it again with `--claude-dir <folder>` for each extra one.

To update, run `git pull`. Claude reads the plugin straight from this folder, so new sessions pick up the changes.

## Configuration

Team defaults live in [`config/defaults.json`](config/defaults.json). To change something just for you, put only those keys in `~/.config/dev-flow/config.json`:

```json
{ "worklog": { "extra_rules": ["ECI testing and coordination → OEO-17"] } }
```

`python3 scripts/config.py` prints the merged result.

| Key | Used for |
|---|---|
| `jira.site`, `jira.projects` | Jira site, and the ticket prefixes to look for in PRs and branches |
| `github.owner` | GitHub organization `good-bye` searches |
| `repos` | Folders with your repos, for `good-bye` |
| `worktrees` | Where worktrees go. Empty: Herdr's worktrees folder, or `~/.herdr/worktrees` |
| `workday` | Working hours per weekday; the daily total comes from them |
| `worklog` | Tickets for meetings, admin, training and releases, plus your `extra_rules` |
| `review_command` | Skill that `review-pr` uses |
| `timezone` | Timezone for worklogs |

## Layout

`skills/<command>/SKILL.md` holds each command. `scripts/` holds the Python helpers they use: config, repo info, branch names, your stories, and activity for worklogs. `.claude-plugin/` makes this repo both the plugin and its marketplace.
