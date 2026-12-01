#!/usr/bin/env python3
"""install.py [--claude-dir DIR ...]

Installs (or updates) the dev-flow plugin in Claude Code from this folder, on macOS,
Linux or Windows. With --claude-dir it installs it in that Claude config folder
(CLAUDE_CONFIG_DIR) instead of the default one; repeat it for several accounts.

It also lets Claude read this folder (permissions.additionalDirectories), which the
skills need when blockReadsOutsideWorkingDirectories is on."""
import argparse, json, os, shutil, subprocess, sys

ROOT = os.path.dirname(os.path.abspath(__file__))
parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
parser.add_argument("--claude-dir", action="append", default=[], help="Claude config folder (CLAUDE_CONFIG_DIR)")
args = parser.parse_args()

claude = shutil.which("claude")
if not claude:
    sys.exit("Claude Code is not installed: https://claude.com/claude-code")
for tool in ("git", "gh"):
    if not shutil.which(tool):
        print(f"warning: {tool} is not installed; the skills need it")


def run(env, *cmd):
    return subprocess.run([claude, *cmd], env=env, capture_output=True, text=True)


for target in args.claude_dir or [None]:
    env = dict(os.environ)
    env.pop("CLAUDE_CONFIG_DIR", None)
    if target:
        env["CLAUDE_CONFIG_DIR"] = os.path.expanduser(target)
    where = target or "~/.claude"

    if "dev-flow" not in run(env, "plugin", "marketplace", "list").stdout:
        r = run(env, "plugin", "marketplace", "add", ROOT)
        if r.returncode:
            sys.exit(f"could not add the marketplace in {where}:\n{r.stderr or r.stdout}")
    run(env, "plugin", "marketplace", "update", "dev-flow")
    installed = "dev-flow@dev-flow" in run(env, "plugin", "list").stdout
    r = run(env, "plugin", "update" if installed else "install", "dev-flow@dev-flow")
    if r.returncode:
        sys.exit(f"could not install the plugin in {where}:\n{r.stderr or r.stdout}")

    settings_path = os.path.join(os.path.expanduser(target) if target else os.path.join(os.path.expanduser("~"), ".claude"), "settings.json")
    try:
        with open(settings_path, encoding="utf-8") as f:
            settings = json.load(f)
    except FileNotFoundError:
        settings = {}
    dirs = settings.setdefault("permissions", {}).setdefault("additionalDirectories", [])
    if ROOT not in dirs:
        dirs.append(ROOT)
        os.makedirs(os.path.dirname(settings_path), exist_ok=True)
        with open(settings_path, "w", encoding="utf-8") as f:
            json.dump(settings, f, ensure_ascii=False, indent=2)
            f.write("\n")
    print(f"dev-flow installed in {where}")

user_config = os.path.join(os.path.expanduser("~"), ".config", "dev-flow", "config.json")
print(f"Team defaults: {os.path.join(ROOT, 'config', 'defaults.json')}")
print(f"Your overrides (optional): {user_config}" + ("" if os.path.isfile(user_config) else " (not created)"))
