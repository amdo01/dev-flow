#!/usr/bin/env python3
"""Prints, as JSON, what the routines need to know about the git repo in the current folder:
main folder, name, base branch, GitHub repo and the folder for its worktrees.
Works on macOS, Linux and Windows."""
import json, os, subprocess, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config


def git(*args, cwd=None):
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ""


common = git("rev-parse", "--path-format=absolute", "--git-common-dir")
if not common:
    sys.exit("not inside a git repository")
main = os.path.dirname(os.path.normpath(common))
base = git("symbolic-ref", "--short", "refs/remotes/origin/HEAD", cwd=main).removeprefix("origin/") or "develop"
r = subprocess.run(["gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"], cwd=main, capture_output=True, text=True)
github = r.stdout.strip() if r.returncode == 0 else None

root = config.load()["worktrees"]

print(json.dumps({
    "repo": main,
    "name": os.path.basename(main),
    "base": base,
    "github": github,
    "worktrees": os.path.join(root, os.path.basename(main)),
}, indent=2))
