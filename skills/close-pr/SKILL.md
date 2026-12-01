---
name: close-pr
description: 'Trigger: cerrar PR, close PR, limpiar worktree, borrar rama mergeada. Cleans up after a merged PR: removes the branch worktree, closes its Herdr space if there is one, and deletes the local branch.'
argument-hint: '[branch]'
allowed-tools: Bash(python3 *), Bash(python *), Bash(git *), Bash(gh *), Bash(herdr-app *)
metadata:
  author: Andrés Martínez del Olmo
  version: '1.0'
---

# Activation Contract

Load when the user runs `/dev-flow:close-pr [branch]` or asks to clean up a merged PR's worktree or branch. Run it inside the repo. Talk to the user in Spanish.

# Hard Rules

- NEVER remove anything before the user confirms (step 3).
- NEVER use `--force` (`worktree remove --force`, `branch -D`), and never delete remote branches. If git refuses, explain why and stop.
- Never touch the repo's main folder.

# Paths

Write commands with absolute paths, not shell variables (`P=…; python3 $P/…`): the permission check rejects variables it can't resolve.

# Steps

1. Run `python3 <plugin>/scripts/repo_info.py` (`python` on Windows); `<plugin>` is two folders above this skill's base directory.
2. Find the worktree:
   - `git -C <repo> worktree list --porcelain` gives the worktrees and their branches. Leave out the main folder.
   - With a branch argument, use its worktree; if it has none, say so and stop.
   - Without one, list the worktrees with their PR state (`gh pr list -R <github> --head <branch> --state all --json number,state`) and ask which one, merged ones first.
3. Show the worktree, its PR and state, and whether it has uncommitted changes (`git -C <folder> status --porcelain`) or unpushed commits (`git -C <folder> log @{u}..`). Ask for confirmation, defaulting to cancel. Warn more strongly if the PR isn't merged.
4. Close the worktree, in this order:
   - Remove it: `git -C <repo> worktree remove <folder>`.
   - Close its Herdr space, only if `herdr-app` exists: in `herdr-app ls`, find the space whose `folder` is that folder, then `herdr-app do space.close --id <id> --confirmed true`.
   - Delete the local branch: `git -C <repo> branch -d <branch>`. If git says it isn't merged (common after a squash merge) and the PR is merged, tell me; don't force it.
5. Report what was removed in one line per item.
