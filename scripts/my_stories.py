#!/usr/bin/env python3
"""Prints, one per line, my open story branches in the repo of the current folder.

A story/* branch is mine if I opened a PR from or into it, or it has commits of mine
(git config user.email) not in the base branch. It is open if it exists on origin and
is not merged into the base branch yet. Runs git fetch first."""
import json, os, subprocess, sys


def run(*args, cwd):
    r = subprocess.run(list(args), cwd=cwd, capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ""


common = run("git", "rev-parse", "--path-format=absolute", "--git-common-dir", cwd=".")
if not common:
    sys.exit("not inside a git repository")
repo = os.path.dirname(os.path.normpath(common))
base = run("git", "symbolic-ref", "--short", "refs/remotes/origin/HEAD", cwd=repo).removeprefix("origin/") or "develop"
run("git", "fetch", "origin", "--prune", "-q", cwd=repo)
me = run("git", "config", "user.email", cwd=repo)

candidates = set()
prs = run("gh", "pr", "list", "--author", "@me", "--state", "all", "--limit", "200", "--json", "headRefName,baseRefName", cwd=repo)
for pr in json.loads(prs or "[]"):
    candidates.update([pr["headRefName"], pr["baseRefName"]])
remote = run("git", "for-each-ref", "--format=%(refname:short)", "refs/remotes/origin/story/", cwd=repo).splitlines()
for ref in remote:
    if me and run("git", "log", "-1", "--format=%h", f"--author={me}", f"origin/{base}..{ref}", cwd=repo):
        candidates.add(ref.removeprefix("origin/"))

for story in sorted(c for c in candidates if c.startswith("story/")):
    if f"origin/{story}" not in remote:
        continue
    merged = subprocess.run(["git", "merge-base", "--is-ancestor", f"origin/{story}", f"origin/{base}"], cwd=repo).returncode == 0
    if not merged:
        print(story)
