---
name: good-morning
description: 'Trigger: good morning, buenos días, empezar el día, qué PRs tengo, qué ha cambiado. Morning summary for the current repo: PRs waiting for your review, your open PRs and what they need, and what landed in the last 24h on develop and your story branches. Read-only.'
allowed-tools: Bash(python3 *), Bash(python *), Bash(git *), Bash(gh *)
metadata:
  author: Andrés Martínez del Olmo
  version: '1.0'
---

# Activation Contract

Load when the user runs `/dev-flow:good-morning` or asks how their day starts in a repo: PRs to review, the state of their PRs, what's new. Run it inside the repo. Talk to the user in Spanish.

# Hard Rules

- Read-only: never comment on, approve, merge, push, check out or change anything.
- Be brief: this is read at 9 in the morning. Short lines, no padding.

# Paths

Write commands with absolute paths, not shell variables (`P=…; python3 $P/…`): the permission check rejects variables it can't resolve. `<plugin>` is the plugin root: two folders above this skill's base directory. Run its scripts with `python3` (`python` on Windows).

# Steps

1. Run `<plugin>/scripts/repo_info.py` for the repo, base branch and GitHub repo, and `<plugin>/scripts/my_stories.py` for your open story branches. Both can run at the same time.
2. **PRs** (with `gh -R <github>`):
   - PRs waiting for my review: `gh pr list --search "review-requested:@me" --json number,title,author,createdAt,isDraft`.
   - My open PRs: `gh pr list --author @me --json number,title,baseRefName,reviewDecision,mergeable,statusCheckRollup,isDraft`.

   For each PR, write one line of what it is and one line of what I have to do: review it, answer comments, fix CI, resolve conflicts, or nothing (waiting).
3. **What's new in the last 24h.** On `origin/<base>` and on each story branch (`origin/story/…`): `git log --since="24 hours ago" --no-merges --format="%h %an %s"`.
   - Group the commits by branch and skip branches with no changes.
   - Say whether any of my open PRs may be affected, for example because its base branch moved or it touches the same files (`git diff --stat`).
4. **Answer** with two sections, `PRs de hoy` and `Novedades`. Finish with at most 3 suggested next steps.

If `gh` isn't logged in, say so and do only step 3.
