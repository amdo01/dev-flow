---
name: review-pr
description: 'Trigger: review PR, which PR should I review. Picks a pull request (by number, or from the ones waiting for your review) and has Claude review it: in a new Herdr tab when Herdr is installed, otherwise here.'
argument-hint: '[pr number]'
allowed-tools: Bash(python3 *), Bash(python *), Bash(gh *), Bash(herdr-app *)
metadata:
  author: Andrés Martínez del Olmo
  version: '1.0'
---

# Activation Contract

Load when the user runs `/dev-flow:review-pr [number]` or asks to review a PR. Run it inside the repo. Answer in the user's language.

# Hard Rules

- With Herdr, this skill only picks the PR and opens the tab; the review happens there. Never approve the PR.

# Paths

Write commands with absolute paths, not shell variables (`P=…; python3 $P/…`): the permission check rejects variables it can't resolve.

# Steps

1. Run `python3 <plugin>/scripts/config.py` and `python3 <plugin>/scripts/repo_info.py` (`python` on Windows); `<plugin>` is two folders above this skill's base directory.
2. Take the PR number from the arguments, dropping a leading `#`.
   - Without one, list the PRs waiting for my review: `gh pr list -R <github> --search "review-requested:@me" --json number,title,author`.
   - Ask with AskUserQuestion which one to review, or let me type another number. If there are none, ask for a number.
3. Choose the review command: `review_command` from the config plus the number (`/pr-workflow:code-review <n>`) if that skill is available in this session; otherwise `/code-review <n>`.
4. **Without Herdr** (`herdr` false in the config): run the review command's skill here, in this session, and stop.
5. **With Herdr**, open the tab in the repo's Herdr space:
   - Find the space: `herdr-app ls` gives JSON with `.spaces[]` (`id`, `name`, `folder`). Pick the one whose `folder` is the repo, or whose `name` is the repo name.
   - If it exists: `herdr-app do tab.new --space <id> --folder <repo> --name "review #<n>" --argv '["claude"]' --focus false --task "<command>"`.
   - If not: `herdr-app do space.new --folder <repo> --argv '["claude"]' --focus false --task "<command>"`.
6. Say in one line which PR is being reviewed and where.
