#!/usr/bin/env python3
"""config.py [--path]

Prints the dev-flow configuration as JSON: config/defaults.json (the team's values)
with ~/.config/dev-flow/config.json on top (yours; only the keys you want to change).
Adds what the skills derive from it:
  worktrees     folder for new worktrees: "worktrees", else Herdr's worktrees.directory,
                else ~/.herdr/worktrees
  herdr         whether the herdr-app CLI is available
  workday_hours hours per workday, from the schedule ("8h15")
With --path it prints the path of your config file instead."""
import json, os, shutil, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
USER = os.path.join(os.path.expanduser("~"), ".config", "dev-flow", "config.json")


def merge(base, over):
    for k, v in over.items():
        base[k] = merge(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v
    return base


def load():
    with open(os.path.join(ROOT, "config", "defaults.json"), encoding="utf-8") as f:
        cfg = json.load(f)
    if os.path.isfile(USER):
        with open(USER, encoding="utf-8") as f:
            merge(cfg, json.load(f))
    cfg["repos"] = [os.path.expanduser(p) for p in cfg.get("repos") or []]
    worktrees = cfg.get("worktrees")
    if not worktrees:
        herdr_home = os.environ.get("HERDR_APP_HOME") or os.path.join(os.path.expanduser("~"), ".config", "herdr-app")
        try:
            with open(os.path.join(herdr_home, "settings.json"), encoding="utf-8") as f:
                worktrees = (json.load(f).get("worktrees") or {}).get("directory")
        except Exception:
            pass
    cfg["worktrees"] = os.path.expanduser(worktrees or os.path.join("~", ".herdr", "worktrees"))
    cfg["herdr"] = shutil.which("herdr-app") is not None
    hours = {}
    for day, blocks in (cfg.get("workday") or {}).items():
        minutes = 0
        for block in blocks:
            start, end = block.split("-")
            (h1, m1), (h2, m2) = (map(int, start.split(":")), map(int, end.split(":")))
            minutes += (h2 * 60 + m2) - (h1 * 60 + m1)
        hours[day] = f"{minutes // 60}h{minutes % 60:02d}" if minutes % 60 else f"{minutes // 60}h"
    cfg["workday_hours"] = hours
    return cfg


if __name__ == "__main__":
    print(USER if sys.argv[1:] == ["--path"] else json.dumps(load(), ensure_ascii=False, indent=2))
