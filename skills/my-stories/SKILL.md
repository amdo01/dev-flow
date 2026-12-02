---
name: my-stories
description: 'Trigger: my stories, which story branches do I have open. Lists your open story/* branches in the current repo: ones you opened PRs from or into, or committed to, not merged into develop yet.'
allowed-tools: Bash(python3 *), Bash(python *), Bash(git *), Bash(gh *)
metadata:
  author: Andrés Martínez del Olmo
  version: '1.0'
---

# Activation Contract

Load when the user runs `/dev-flow:my-stories` or asks which story branches they have open. Run it inside the repo. Answer in the user's language.

# Hard Rules

- Read-only: never change branches or files.

# Paths

Write commands with absolute paths, not shell variables (`P=…; python3 $P/…`): the permission check rejects variables it can't resolve.

# Steps

1. Run `python3 <plugin>/scripts/my_stories.py` (`python` on Windows) from the repo. `<plugin>` is two folders above this skill's base directory. It prints one branch per line.
2. Show them as a list. For each one, if `gh` works, add its open PR into the base branch (`gh pr list --head <branch> --json number,title,state`), if any. If there are none, say so.
