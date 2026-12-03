---
name: new-subtask
description: 'Trigger: new subtask, start a ticket, create the branch for a Jira ticket. Reads the Jira ticket, creates its branch with the name Jira suggests (sub-task → feature/, story → story/) in a new git worktree, from the story branch (created from develop if missing), and opens a new Claude session (a Herdr space when Herdr is installed) that plans it.'
argument-hint: '<jira ticket, e.g. ABC-123>'
allowed-tools: Bash(git *), Bash(gh *), Bash(herdr-app *), Bash(python3 *), Bash(python *), Bash(pnpm install*), Bash(npm ci*), Bash(yarn install*), mcp__claude_ai_Atlassian_MCP__atlassianUserInfo, mcp__claude_ai_Atlassian_MCP__getAccessibleAtlassianResources, mcp__claude_ai_Atlassian_MCP__getJiraIssue
metadata:
  version: '1.0'
---

# Activation Contract

Load when the user runs `/dev-flow:new-subtask [ticket]` or asks to start work on a Jira ticket in a new branch or worktree. Run it from inside the repo. Answer in the user's language.

# Hard Rules

- The branch name ALWAYS comes from Jira, through `branch_name.py`. NEVER ask the user for a name or description, and never write the slug by hand.
- NEVER create, push or check out anything before the user confirms the summary (step 5).
- NEVER touch the user's current folder: no checkout, stash or reset there. Everything happens in the new worktree, on origin, or as a fast-forward of the base branch.
- If Jira is not reachable, STOP at step 1. There is no fallback to a hand-made name.
- Stop and explain on any failing command; do not improvise destructive fixes (no `--force`, no deleting branches).

# Paths

Write commands with absolute paths, not shell variables (`P=…; python3 $P/…`): the permission check rejects variables it can't resolve. `<plugin>` is the plugin root: two folders above this skill's base directory. Run its scripts with `python3` (`python` on Windows).

# Steps

1. **Config and Jira connection.** Run `<plugin>/scripts/config.py`. Call the Atlassian connector's `atlassianUserInfo`, and `getAccessibleAtlassianResources` for the `cloudId` of the site in `jira.site`, which `getJiraIssue` needs. If the tool doesn't exist or fails, stop and tell the user to connect Atlassian (claude.ai → Settings → Connectors, or `/mcp` in Claude Code), then run the skill again. If `jira.site` is empty, stop and tell the user to set it in the file `config.py --path` prints. If the configured site is not among the accessible ones, say so and stop.
2. **Ticket.** Take it from the arguments; if there are none, ask for it (format `ABC-123`). Upper-case it. Call `getJiraIssue` with fields `summary`, `issuetype`, `parent`. If the issue doesn't exist or you can't see it, stop and say so.
3. **Repo.** Run `<plugin>/scripts/repo_info.py`. It gives `repo` (main folder), `name`, `base` (usually develop) and `worktrees` (where worktrees go). Then `git -C <repo> fetch origin --prune`.
4. **Branch and parent**, from the issue type:

   | Jira issue | Branch | Branches from (and the PR targets) |
   |---|---|---|
   | Sub-task (`issuetype.subtask` = true) | `feature/…` with the sub-task's key and summary | the parent story's branch |
   | Story (`Story`, `Historia`, `Historia de usuario`) | `story/…` with its key and summary | `base` |
   | Anything else (Task, Bug…) | `feature/…` | `base` |

   - Name every branch with `<plugin>/scripts/branch_name.py <prefix> <key> "<summary>"`.
   - **Story branch of a sub-task:** list `git -C <repo> branch -r --list "origin/story/<STORY-KEY>*"` and keep exact matches: `story/<STORY-KEY>` or `story/<STORY-KEY>-…`. A match whose name differs from Jira's still counts; use it as it is.
     - One match: that's the parent.
     - Several: ask which one.
     - None: the parent is a **new** story branch named with `branch_name.py story <STORY-KEY> "<story summary>"`, created in step 6.
   - If the branch already exists locally (`git show-ref --verify refs/heads/<branch>`), stop: tell the user it exists and where its worktree is (`git worktree list`).
   - If it exists only on origin, the worktree will check it out as it is (tracking it) instead of creating it.
   - The worktree folder is `<worktrees from repo_info>/<branch with "/" replaced by "-">`.
5. **Confirm.** Show a short summary and ask with AskUserQuestion (Create / Cancel):
   - ticket: key, type, summary; and the story (key and summary) for a sub-task
   - branch, and where it comes from; say it's new and will be created on origin from develop when the story branch doesn't exist yet
   - the PR target
   - the folder
6. **New story branch** (only when step 4 said so):
   - Update the base: `git -C <repo> fetch origin <base>`.
     - If `base` is checked out in `<repo>`, run `git -C <repo> merge --ff-only origin/<base>`; if that fails, just say local develop wasn't updated.
     - If `base` isn't checked out in any worktree, run `git -C <repo> fetch origin <base>:<base>`.
   - Create it on origin straight from the updated base: `git -C <repo> push origin "origin/<base>:refs/heads/<story-branch>"`. Quote the refspec. In zsh, never write `$var:r…` unbraced.
7. **Worktree.**
   - New branch: `git -C <repo> fetch origin <parent>`, then `git -C <repo> worktree add --no-track -b <branch> <folder> origin/<parent>`.
   - Branch already on origin: `git -C <repo> worktree add --track -b <branch> <folder> origin/<branch>`.
8. **Dependencies.** In the folder, run the install that matches the lockfile:
   - `pnpm-lock.yaml` → `pnpm install --prefer-offline`
   - `package-lock.json` → `npm ci --prefer-offline`
   - `yarn.lock` → `yarn install --frozen-lockfile`
   - none → skip.
9. **Planning session.** The new session answers in the language of its first message, so write the task text below in the user's language (the one they use with you), not in English, and end it with "Answer in <that language>." (also in that language). The English text is only the template.
   - When `herdr` is true in the config, open a Herdr space:

     ```
     herdr-app do space.new --folder <folder> --argv '["claude"]' --focus false --task "Read Jira ticket <KEY> and propose an implementation plan. This branch (<branch>) comes from <parent> and its PR must target <parent>. Do not write any code until I confirm the plan."
     ```

   - Without Herdr, give the user the command to start it themselves: `cd <folder> && claude "Read Jira ticket <KEY> and propose an implementation plan…"`, with the same task text.
10. **Report** in 3–4 lines: the branch, where it comes from, the folder, and where the planning session is. Add the story branch if it was created.
