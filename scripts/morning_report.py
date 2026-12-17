#!/usr/bin/env python3
"""morning_report.py init | schema <source> | check | render [--lang es|en] [--date YYYY-MM-DD]

The deterministic part of good-morning. Every run of the skill goes through it:

  init            computes the windows, runs github_inbox.py and activity.py, and writes
                  github.json, activity.txt, activity.json and context.json in today's
                  folder (~/.cache/dev-flow/morning/<date>). Prints the folder, the windows,
                  the Jira keys to fetch and the files still missing.
  schema <src>    prints exactly how to collect a source (jira, mail, calendar) and
                  the JSON shape to write. Give it verbatim to the subagent that collects it.
  check           validates every file. Exits 1 and lists what is missing or wrong.
  render          runs check, then applies every rule (Jira board, release risk, pending
                  mail, priorities) and prints the summary, followed by the facts
                  for the daily script. Also writes fixes.json (the numbered board warnings, each with its fixes).

A source may be {"status": "unavailable", "reason": "..."} when its connector is missing;
the summary then says so in its coverage line."""
import datetime as dt, json, os, re, subprocess, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config
from github_inbox import DAYS, key_regex, keys_in, workday_start, zone_of

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCES = ["github", "activity", "jira", "mail", "calendar"]
COLLECTED = ["jira", "mail", "calendar"]
CAP = 5

# ---------------------------------------------------------------- dates


def cfg_and_zone():
    cfg = config.load()
    return cfg, zone_of(cfg)


def is_workday(cfg, day):
    return bool((cfg.get("workday") or {}).get(DAYS[day.weekday()]))


def workdays_between(cfg, a, b):
    """Workdays after date a up to and including date b (negative if b < a)."""
    if b < a:
        return -workdays_between(cfg, b, a)
    n, d = 0, a
    while d < b:
        d += dt.timedelta(days=1)
        n += is_workday(cfg, d)
    return n


def ts(text):
    if not text:
        return None
    text = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", str(text).replace("Z", "+00:00"))
    return dt.datetime.fromisoformat(text)


def as_date(text):
    return dt.date.fromisoformat(str(text)[:10]) if text else None


def folder(day):
    return os.path.join(os.path.expanduser("~"), ".cache", "dev-flow", "morning", day.isoformat())


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


# ---------------------------------------------------------------- release calendar


def release_phase(cfg, today):
    """Where today falls in the release calendar (config releases.calendar)."""
    cal = sorted((cfg.get("releases") or {}).get("calendar") or [], key=lambda r: r["regression_start"])
    if not cal:
        return None
    for r in cal:
        end = as_date(r.get("deploy") or r["regression_end"])
        if today <= end:
            cut = as_date(r["regression_start"])
            if today < cut:
                phase = "sprint"
            elif today <= as_date(r["regression_end"]):
                phase = "regression"
            else:
                phase = "deploy"
            return {**r, "phase": phase, "workdays_to_cut": workdays_between(cfg, today, cut),
                    "branch": (cfg.get("releases") or {}).get("branch") or "develop"}
    return {"phase": "none", "last": cal[-1]["version"]}


def release_for(cfg, merged_day):
    """The release a change merged into the release branch on merged_day goes into."""
    cal = sorted((cfg.get("releases") or {}).get("calendar") or [], key=lambda r: r["regression_start"])
    for r in cal:
        if merged_day < as_date(r["regression_start"]):
            return r
    return None


# ---------------------------------------------------------------- activity


SECTION = re.compile(r"^#{1,3} ")


def parse_activity(text, regex):
    """Per ticket: the days with my own work, and yesterday-style counts per day."""
    tickets = {}
    kind = None
    for line in text.splitlines():
        if SECTION.match(line):
            low = line.lower()
            if "commits (" in low and "github" not in low:
                kind = "commit"
            elif "worktree activity" in low:
                kind = "worktree"
            elif low.startswith("# files edited"):
                kind = "edit"
            elif low.startswith("# claude code sessions"):
                kind = "session"
            elif "my prs active" in low:
                kind = "pr"
            elif "reviews i submitted" in low:
                kind = "review"
            elif "my commits on github" in low:
                kind = "gh_commit"
            elif line.startswith("# "):
                kind = None
            continue
        if not kind or not re.match(r"\d{4}-\d{2}-\d{2}", line):
            continue
        if "bulk:" in line or "reset: moving to HEAD" in line:
            continue
        parts = line.split("|")
        day = line[:10]
        if kind == "pr":
            keys = keys_in(regex, parts[3] if len(parts) > 3 else "") or keys_in(regex, parts[2] if len(parts) > 2 else "")[:1]
            detail = parts[-1]
        elif kind == "review":
            keys = keys_in(regex, parts[3] if len(parts) > 3 else "")[:1] or keys_in(regex, parts[2] if len(parts) > 2 else "")[:1]
            detail = f"{parts[1]} @{parts[4]} {parts[5]}" if len(parts) > 5 else line
        else:
            keys = keys_in(regex, *parts[1:3])
            detail = parts[2] if kind == "commit" and len(parts) > 2 else ""
        for key in keys[:1] if kind in ("commit", "worktree", "edit", "session") else keys:
            t = tickets.setdefault(key, {"days": {}, "review_only": True})
            d = t["days"].setdefault(day, {"commit": 0, "edit": 0, "session": 0, "pr": 0, "review": 0, "worktree": 0, "gh_commit": 0, "subjects": []})
            d[kind] += 1
            if kind != "review":
                t["review_only"] = False
            if detail and detail not in d["subjects"] and len(d["subjects"]) < 3:
                d["subjects"].append(detail.strip()[:100])
    return tickets


# ---------------------------------------------------------------- init


def run_init(args):
    cfg, zone = cfg_and_zone()
    now = dt.datetime.now(zone)
    today = now.date()
    out = folder(today)
    os.makedirs(out, exist_ok=True)
    # every run starts clean: never render with sources from an earlier run
    for name in [f"{s}.json" for s in SOURCES] + ["activity.txt", "context.json", "fixes.json"]:
        if os.path.isfile(os.path.join(out, name)):
            os.remove(os.path.join(out, name))
    since = workday_start(cfg, zone, 1)
    lookback = workday_start(cfg, zone, 5)
    activity_from = workday_start(cfg, zone, 3).date()
    py = sys.executable or "python3"
    gh = subprocess.Popen([py, os.path.join(HERE, "github_inbox.py"), "--since", since.isoformat(), "--json", os.path.join(out, "github.json")],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    with open(os.path.join(out, "activity.txt"), "w", encoding="utf-8") as f:
        act = subprocess.Popen([py, os.path.join(HERE, "activity.py"), activity_from.isoformat(), today.isoformat()],
                               stdout=f, stderr=subprocess.PIPE, text=True)
        _, act_err = act.communicate()
    _, gh_err = gh.communicate()
    problems = []
    if gh.returncode != 0:
        problems.append(f"github_inbox.py failed: {gh_err.strip()[:300]}")
    if act.returncode != 0:
        problems.append(f"activity.py failed: {act_err.strip()[:300]}")
    regex = key_regex(cfg)
    with open(os.path.join(out, "activity.txt"), encoding="utf-8") as f:
        tickets = parse_activity(f.read(), regex)
    with open(os.path.join(out, "activity.json"), "w", encoding="utf-8") as f:
        json.dump({"from": activity_from.isoformat(), "to": today.isoformat(), "tickets": tickets}, f, ensure_ascii=False, indent=1)

    keys = []
    if os.path.isfile(os.path.join(out, "github.json")):
        g = load(os.path.join(out, "github.json"))
        for pr in g.get("mine", []) + g.get("my_merged", []):
            keys += pr["keys"][:1]
    keys += [k for k, t in tickets.items() if not t["review_only"]]
    jcfg = cfg.get("jira") or {}
    board = jcfg.get("board") or jcfg.get("projects") or []
    keys = sorted(k for k in set(keys) if not board or k.split("-")[0] in board)
    context = {
        "today": today.isoformat(), "now": now.isoformat(), "timezone": cfg.get("timezone"),
        "since": since.isoformat(), "lookback": lookback.isoformat(),
        "previous_workday": since.date().isoformat(), "activity_from": activity_from.isoformat(),
        "jira_site": jcfg.get("site"), "jira_board": board,
        "mail_ignore": (cfg.get("mail") or {}).get("ignore") or [],
        "jira_keys": keys, "release": release_phase(cfg, today),
    }
    with open(os.path.join(out, "context.json"), "w", encoding="utf-8") as f:
        json.dump(context, f, ensure_ascii=False, indent=1)
    print(f"folder: {out}")
    for k in ("today", "since", "lookback", "previous_workday"):
        print(f"{k}: {context[k]}")
    print(f"jira_keys: {', '.join(keys) or '(none)'}")
    rel = context["release"]
    if rel and rel.get("phase") not in (None, "none"):
        print(f"release: {rel['version']} · phase {rel['phase']} · cut {rel['regression_start']} · deploy {rel.get('deploy')}")
    for p in problems:
        print(f"ERROR: {p}")
    missing = [s for s in COLLECTED if not os.path.isfile(os.path.join(out, f"{s}.json"))]
    print(f"to collect: {', '.join(missing) or 'nothing'} (morning_report.py schema <source>)")
    sys.exit(1 if problems else 0)


# ---------------------------------------------------------------- schemas (how to collect each source)


SCHEMAS = {
"jira": """Collect Jira for the morning summary. Read-only: change nothing.

1. cloudId: getAccessibleAtlassianResources (the one for jira_site). accountId: atlassianUserInfo.
2. Board: searchJiraIssuesUsingJql, view "compact" with the fields below, maxResults 100, paging with nextPageToken until isLast:
   assignee = currentUser() AND (sprint in openSprints() OR statusCategory = "In Progress") AND project in (<jira_board>)
   (drop the project clause when jira_board is empty). Fields: summary,status,issuetype,parent,updated,duedate,
   timetracking,timeoriginalestimate,timeestimate,timespent,subtasks,assignee. Seconds come from timetracking
   (originalEstimateSeconds, remainingEstimateSeconds, timeSpentSeconds) when the time* fields are missing.
   In the same turn, also run the sprint search: assignee = currentUser() AND sprint in openSprints()
   AND project in (<jira_board>), fields ["status"] only. in_sprint is true exactly for the keys it returns.
   In the same turn too, step 3 (it doesn't depend on step 2: drop duplicates afterwards).
3. Extra keys: the same search as step 2 with key in (<jira_keys>) instead of the assignee/sprint clause.
4. Parents: one search key in (...) with the same fields, for the parents of steps 2–3 not already in the list.
5. Comments: searchJiraIssuesUsingJql with
   (assignee = currentUser() OR reporter = currentUser() OR watcher = currentUser()) AND updated >= "<since date>"
   AND project in (<jira_board>)
   (orderBy updated DESC, maxResults 15: at most 15 issues), then listJiraIssueComments (orderBy "-created",
   maxResults 10) for each of those issues, all in parallel.
   Keep comments created at or after `since`.
6. Sprint: executeRead "listJiraBoards" (inputs projectKeyOrId = the project of most board issues), then
   executeRead "listJiraBoardSprints" (boardId, state "active"). Keep name, goal and end date. No discover call.
   If either fails, sprint: null.
7. When a response is large, it is saved to a file: extract the fields with jq or python, don't read it whole.
   When it comes inline, copy its fields exactly.
8. Integrity: every issue and every field in the file comes from a response of this run. Never add an issue
   you didn't fetch (no placeholders for parents or epics), never guess a field: leave it out instead. If a
   search fails, write what the others returned and name the failed step in your reply.
Write <folder>/jira.json with the Write tool:
{
  "source": "jira", "status": "ok", "complete": true, "pages": <search pages read>,
  "account_id": "...",
  "sprint": {"name": "...", "goal": "... or null", "end": "YYYY-MM-DD or null"} or null,
  "issues": [ {"key": "ABC-1", "summary": "...", "type": "Subtarea", "status": "Work in progress",
               "status_category": "new|indeterminate|done", "assignee_me": true, "in_sprint": true,
               "parent": "ABC-0 or null", "updated": "ISO datetime", "due": "YYYY-MM-DD or null",
               "estimate_s": 3600 or null, "remaining_s": 0 or null, "spent_s": 7200 or null,
               "subtasks": [{"key": "ABC-2", "status": "...", "status_category": "..."}]} ],
  "comments": [ {"key": "ABC-1", "author": "Name", "created": "ISO datetime", "text": "first 200 characters",
                 "by_me": false, "addressed_to_me": true, "answered": false} ]
}
issues holds steps 2, 3 and 4 (parents too, with assignee_me as it is). addressed_to_me: it asks or requests something from me (mentions me, or asks the assignee
while I'm the assignee), and not from someone else it mentions. answered: a later comment by me exists on that issue. complete: true only after every
page of every search was read. If the Atlassian connector is missing write
{"source": "jira", "status": "unavailable", "reason": "..."}.""",

"mail": """Collect mail from real people that the user hasn't read this week. Read-only: never send, open, move or mark.
Get the user's email with get_me.

1. In one turn, in parallel:
   a. Unread: outlook_email_search with query "isread:false", afterDateTime = <lookback>, brief true, limit 25,
      offsets 0, 25, 50 and 75 at once; if the last one still has nextOffset, the next four in one more turn
      (at most 8 pages). Brief results have only sender, subject and date.
   b. Flagged: outlook_email_search with flagStatus "flagged", brief true, 1 page.
2. People: drop every message whose sender address or name contains any of mail_ignore (case-insensitive), is
   my own address, or is clearly automated (notifications, alerts, reports, invites, newsletters, tools).
   What is left are the candidate senders.
3. Details: for each candidate sender (at most 12, the most recent first), in parallel in one turn:
   outlook_email_search with sender = <their address>, recipient = <my email>, afterDateTime = <lookback>, limit 5
   (full results: they carry isRead and a summary). Keep only their messages with isRead false.
   Never call read_resource.
Write <folder>/mail.json with one item per unread message from those people, plus every flagged message:
{
  "source": "mail", "status": "ok", "complete": true, "pages": <pages read>, "me": "<email>",
  "items": [ {"received": "ISO datetime with offset", "from": "Name", "subject": "...", "unread": true,
              "flagged": false, "ask": "what they want from me, in a few words, in the user's language"} ]
}
Leave out read messages that aren't flagged. No items is a valid answer.
If the Microsoft 365 connector is missing: {"source": "mail", "status": "unavailable", "reason": "..."}.""",

"calendar": """Collect today's calendar. Read-only.

1. outlook_calendar_search with query "*", afterDateTime = <today> 00:00, beforeDateTime = <today> 23:59,
   order "oldest", limit 25, every page while the response has nextOffset.
Write <folder>/calendar.json:
{
  "source": "calendar", "status": "ok", "complete": true, "pages": <pages read>,
  "events": [ {"start": "ISO datetime with offset", "end": "ISO datetime with offset", "subject": "...",
               "organizer": "Name", "cancelled": false, "response": "accepted|tentativelyAccepted|declined|notResponded|organizer|none",
               "show_as": "busy|tentative|free|oof|workingElsewhere", "all_day": false} ]
}
Include every event as it comes (the script filters). Convert times to the timezone.
If the Microsoft 365 connector is missing: {"source": "calendar", "status": "unavailable", "reason": "..."}.""",
}

ATL, M365 = "mcp__claude_ai_Atlassian_MCP__", "mcp__claude_ai_Microsoft_365__"
TOOLS = {
    "jira": [ATL + n for n in ("getAccessibleAtlassianResources", "atlassianUserInfo", "searchJiraIssuesUsingJql",
                               "listJiraIssueComments", "executeRead")],
    "mail": [M365 + n for n in ("get_me", "outlook_email_search")],
    "calendar": [M365 + "outlook_calendar_search"],
}
INPUTS = {
    "jira": ["jira_site", "jira_board", "jira_keys", "since", "timezone"],
    "mail": ["lookback", "timezone", "mail_ignore"],
    "calendar": ["today", "timezone"],
}

COMMON = """
Rules for every source (they keep the run cheap; follow them exactly):
- Do the work yourself. Never launch subagents or agents.
- Load all the tools you need with one ToolSearch call, and read context.json once.
- Independent calls go in parallel in the same turn: fewer turns, less context re-read.
- Page caps are hard limits. If a search still has nextOffset at its cap, stop, keep what you have and add
  its name (e.g. "to_me", "received") to "capped": [...] in the file. complete is then still true: it means
  every page up to the caps was read.
- Don't re-read or quote large results; keep only the fields the file needs.
- Write the file once, as compact JSON (one line, no indentation), leaving out optional fields that are null
  or empty. Then run check once and fix only what it lists."""

REQUIRED = {
    "jira": {"issues": {"key": str, "summary": str, "status": str, "status_category": str, "assignee_me": bool, "updated": str},
             "comments": {"key": str, "author": str, "created": str, "by_me": bool, "addressed_to_me": bool, "answered": bool}},
    "mail": {"items": {"received": str, "from": str, "subject": str, "unread": bool, "flagged": bool, "ask": str}},
    "calendar": {"events": {"start": str, "end": str, "subject": str, "cancelled": bool, "response": str, "show_as": str}},
}


def run_schema(args):
    srcs = [a for a in args if a in SCHEMAS]
    if not srcs:
        sys.exit(f"usage: morning_report.py schema {'|'.join(SCHEMAS)} [more sources]")
    cfg, zone = cfg_and_zone()
    out = folder(dt.datetime.now(zone).date())
    print(f"Folder: {out}")
    ctx_path = os.path.join(out, "context.json")
    ctx = load(ctx_path) if os.path.isfile(ctx_path) else {}
    names = sorted({n for s in srcs for n in TOOLS[s]})
    print(f"Tools (load them all with this one ToolSearch query): select:{','.join(names)}")
    print("Inputs (already read from context.json for you; don't read it again):")
    for k in sorted({k for s in srcs for k in INPUTS[s]}):
        v = ctx.get(k)
        print(f"  {k}: {', '.join(v) if isinstance(v, list) else v}")
    for s in srcs:
        print(f"\n===== {s}\n{SCHEMAS[s]}")
    print(COMMON)


# ---------------------------------------------------------------- check


def validate(out):
    problems, data = [], {}
    if not os.path.isfile(os.path.join(out, "context.json")):
        return [f"context.json missing: run morning_report.py init"], data
    data["context"] = load(os.path.join(out, "context.json"))
    for src in SOURCES:
        path = os.path.join(out, f"{src}.json")
        if not os.path.isfile(path):
            problems.append(f"{src}: missing ({'morning_report.py schema ' + src if src in COLLECTED else 'run init again'})")
            continue
        try:
            d = load(path)
        except Exception as e:
            problems.append(f"{src}: not valid JSON ({e})")
            continue
        data[src] = d
        if src not in COLLECTED:
            continue
        if d.get("status") == "unavailable":
            if not d.get("reason"):
                problems.append(f"{src}: unavailable without a reason")
            continue
        if d.get("status") != "ok":
            problems.append(f"{src}: status must be ok or unavailable")
        if d.get("complete") is not True:
            problems.append(f"{src}: complete is not true: read every page up to the caps, then set it")
        if "capped" in d and not isinstance(d["capped"], list):
            problems.append(f"{src}: capped must be a list of the searches that hit their page cap")
        if not isinstance(d.get("pages"), int) or d["pages"] < 1:
            problems.append(f"{src}: pages must be the number of pages read (>= 1)")
        for field, shape in REQUIRED[src].items():
            items = d.get(field)
            if not isinstance(items, list):
                problems.append(f"{src}: {field} must be a list")
                continue
            for i, item in enumerate(items):
                for name, typ in shape.items():
                    if not isinstance(item.get(name), typ):
                        problems.append(f"{src}: {field}[{i}].{name} must be {typ.__name__}")
                        break
                for name in ("received", "last_at", "start", "end", "created", "updated"):
                    if name in shape and isinstance(item.get(name), str):
                        try:
                            ts(item[name])
                        except ValueError:
                            problems.append(f"{src}: {field}[{i}].{name} is not an ISO datetime")
                if len(problems) > 30:
                    return problems, data
    return problems, data


def run_check(args):
    cfg, zone = cfg_and_zone()
    out = folder(dt.date.fromisoformat(args[args.index("--date") + 1]) if "--date" in args else dt.datetime.now(zone).date())
    problems, _ = validate(out)
    if problems:
        print("\n".join(f"- {p}" for p in problems))
        sys.exit(1)
    print("ok")


# ---------------------------------------------------------------- labels

L = {
"es": {
    "title": "Buenos días", "first": "Para hoy", "prs": "PRs", "to_review": "Para revisar", "followups": "Seguimiento",
    "mine": "Tuyas con tareas", "waiting_others": "{n} más tuyas esperando a otros", "stale": "Paradas {d}+ días: {list} (¿cerrar o retomar?)",
    "mentioned": "Te mencionan", "story_moves": "Mergeado en tus ramas story", "jira": "Jira", "fixes": "Tablero Jira (dime cuáles aplico)",
    "unanswered": "Comentarios sin responder", "today": "Hoy", "no_meetings": "sin reuniones",
    "release": "Release", "coverage": "Cobertura", "more": "+{n} más", "direct": "directa", "team": "vía equipo",
    "rereview": " (re-revisión)", "old": "{a}", "overdue": "atrasado", "new": "nuevo", "unavailable": "no disponible", "capped": "recortado", "move_to": "Pasar a **{target}**",
    "mail": "correo", "issues_gh": "Issues de GitHub asignadas",
    "phase_sprint": "{v}: corte de {b} el {cut} (en {n} días laborables) · regresión {rs}–{re} · despliegue {dep}",
    "phase_regression": "{v} en regresión hasta el {re} (despliegue {dep}). Lo que entre ahora en {b} va a la siguiente release",
    "phase_deploy": "{v} regresionada, despliegue el {dep}",
    "phase_none": "El calendario de releases acaba en {last}: actualízalo en la config",
    "risk_title": "⚠️ En {b} sin probar",
    "risk_line": "{key} ({status}) · en {b} desde {when} · entra en {rel}{mine}",
    "risk_open": "{pr} va a {b}: si se mergea antes del {cut} sin probar, entra en {v}",
    "risk_none": "Nada tuyo en {b} sin probar",
    "fix_move": "{key} ({status}) → {target}: {why}", "fix_start": "{key} ({status}) → {target}: {why}",
    "why_pr_open": "tiene la PR {pr} abierta", "why_merged": "su PR {pr} está mergeada",
    "why_merged_story": "su PR {pr} está mergeada en {base}", "why_merged_dev": "su PR {pr} está mergeada en {b}",
    "why_story_dev": "su story llegó a {b} ({pr})", "why_parent_done": "su historia {parent} está publicada",
    "via": "pasando por", "do_merge": "🔀 Validada por QA, mergear a {b}: {key}",
    "why_work": "hay trabajo tuyo ({days})", "why_parent_progress": "tiene subtareas en curso",
    "why_children_done": "todas sus subtareas están terminadas", "fix_assign": "{key} no está asignado a ti y has trabajado en él ({days}): ¿asignártelo?",
    "fix_stale": "{key} ({status}) sin actividad desde {last}: ¿bloqueado? Márcalo o comenta el impedimento",
    "fix_estimate": "{key}: {spent} imputadas de {est} estimadas, quedan {rem}: actualiza la estimación restante",
    "fix_due": "{key} venció el {due} y sigue en {status}: coméntalo en la daily",
    "fix_sprint_end": "{key} sigue en {status} y el sprint acaba el {end}: coméntalo en la daily",
    "fix_children_done": "{key} ({status}): {why}, ¿cerrarla o avanzarla?",
    "next_status": "el siguiente estado",
    "forgotten": "Asignadas a ti, fuera del sprint y sin movimiento en 30+ días ({n}): {list} · ¿cerrar, reasignar o devolver al backlog?",
    "cov_gh": "GitHub ✓ {a} por revisar · {b} seguimiento · {c} tuyas",
    "codes": {"fix_ci": "arreglar CI", "ci_running": "CI en curso", "conflicts": "resolver conflictos",
              "answer_threads": "contestar {n} hilo(s) de revisión", "read_comments": "leer {n} comentario(s)",
              "changes_requested": "cambios pedidos por {by}", "review_from": "revisión de {by}",
              "no_reviewer": "sin revisor", "ready_to_merge": "aprobada, lista para mergear", "approved_by": "aprobada por {by}",
              "new_commits": "commits nuevos desde tu revisión", "threads_answered": "{n} hilo(s) contestado(s)",
              "new_comments": "{n} comentario(s) nuevo(s)", "you_requested_changes": "pediste cambios"},
    "do_comm": "{icon} **{who}** · hace {ago} · {ask}", "do_review": "👀 Revisar PR de @{a}{re}: {pr}",
    "do_followup": "👀 {notes}: {pr}", "do_mine": "🔧 {todo}: {pr}", "do_jira_comment": "💬 {key} · contestar a {who} en Jira",
    "watch": "Para vigilar", "nothing": "Nada pendiente 🎉", "ends": "acaba", "all_ok": "todas las fuentes ✓",
    "rel_short": "{v}: corte {cut} ({n} días lab.)",
    "w_untested": "🧪 En {b} sin probar (entra en {rel}): ", "w_waiting": "⏳ Tuyas esperando a otros: ",
    "w_news": "🔔 Novedades en PRs que revisaste: ", "w_mentioned": "🔔 Te mencionan: ", "w_story": "🔀 Mergeado en tus ramas story: ",
    "w_forgotten": "🗂️ Asignadas, fuera del sprint y sin movimiento {d}+ días (¿cerrar o devolver?): ",
    "w_stale": "💤 PRs paradas {d}+ días (¿cerrar o retomar?): ", "w_issues": "Issues de GitHub asignadas: ",
    "src_jira": "Jira", "src_mail": "correo", "src_calendar": "calendario",
    "act_review": "Revisar {pr} de @{a}", "act_followup": "Mirar {pr}: {notes}", "act_mine": "{pr}: {todo}",
    "act_comm": "Responder a {who} ({src}): {ask}", "act_jira_comment": "Responder en {key} a {who}",
    "act_risk": "Probar o avisar: {key} está en {b} sin probar y entra en {rel}",
    "facts": "Datos para el guion de la daily (no los muestres tal cual)",
},
"en": {
    "title": "Good morning", "first": "Today", "prs": "PRs", "to_review": "To review", "followups": "Follow-ups",
    "mine": "Yours with something to do", "waiting_others": "{n} more of yours waiting on others", "stale": "Idle {d}+ days: {list} (close or revive?)",
    "mentioned": "Mentioning you", "story_moves": "Merged into your story branches", "jira": "Jira", "fixes": "Jira board (tell me which to apply)",
    "unanswered": "Unanswered comments", "today": "Today", "no_meetings": "no meetings",
    "release": "Release", "coverage": "Coverage", "more": "+{n} more", "direct": "direct", "team": "via team",
    "rereview": " (re-review)", "old": "{a}", "overdue": "overdue", "new": "new", "unavailable": "unavailable", "capped": "capped", "move_to": "Move to **{target}**",
    "mail": "mail", "issues_gh": "GitHub issues assigned",
    "phase_sprint": "{v}: {b} is cut on {cut} (in {n} workdays) · regression {rs}–{re} · deploy {dep}",
    "phase_regression": "{v} in regression until {re} (deploy {dep}). What reaches {b} now goes to the next release",
    "phase_deploy": "{v} regression done, deploy on {dep}",
    "phase_none": "The release calendar ends at {last}: update it in the config",
    "risk_title": "⚠️ In {b} and not tested",
    "risk_line": "{key} ({status}) · in {b} since {when} · goes into {rel}{mine}",
    "risk_open": "{pr} targets {b}: if merged before {cut} without testing, it goes into {v}",
    "risk_none": "Nothing of yours in {b} untested",
    "fix_move": "{key} ({status}) → {target}: {why}", "fix_start": "{key} ({status}) → {target}: {why}",
    "why_pr_open": "its PR {pr} is open", "why_merged": "its PR {pr} is merged",
    "why_merged_story": "its PR {pr} is merged into {base}", "why_merged_dev": "its PR {pr} is merged into {b}",
    "why_story_dev": "its story reached {b} ({pr})", "why_parent_done": "its story {parent} is released",
    "via": "via", "do_merge": "🔀 QA validated, merge into {b}: {key}",
    "why_work": "you worked on it ({days})", "why_parent_progress": "it has subtasks in progress",
    "why_children_done": "all its subtasks are done", "fix_assign": "{key} isn't assigned to you and you worked on it ({days}): assign it to you?",
    "fix_stale": "{key} ({status}) no activity since {last}: blocked? Flag it or comment the impediment",
    "fix_estimate": "{key}: {spent} logged of {est} estimated, {rem} remaining: update the remaining estimate",
    "fix_due": "{key} was due {due} and is still {status}: raise it at the daily",
    "fix_sprint_end": "{key} is still {status} and the sprint ends {end}: raise it at the daily",
    "fix_children_done": "{key} ({status}): {why}, close or move it?",
    "next_status": "the next status",
    "forgotten": "Assigned to you, outside the sprint and idle for 30+ days ({n}): {list} · close, reassign or send back to the backlog?",
    "cov_gh": "GitHub ✓ {a} to review · {b} follow-ups · {c} yours",
    "codes": {"fix_ci": "fix CI", "ci_running": "CI running", "conflicts": "resolve conflicts",
              "answer_threads": "answer {n} review thread(s)", "read_comments": "read {n} comment(s)",
              "changes_requested": "changes requested by {by}", "review_from": "review from {by}",
              "no_reviewer": "no reviewer", "ready_to_merge": "approved, ready to merge", "approved_by": "approved by {by}",
              "new_commits": "new commits since your review", "threads_answered": "{n} thread(s) answered",
              "new_comments": "{n} new comment(s)", "you_requested_changes": "you requested changes"},
    "do_comm": "{icon} **{who}** · {ago} ago · {ask}", "do_review": "👀 Review @{a}'s PR{re}: {pr}",
    "do_followup": "👀 {notes}: {pr}", "do_mine": "🔧 {todo}: {pr}", "do_jira_comment": "💬 {key} · reply to {who} in Jira",
    "watch": "Keep an eye on", "nothing": "Nothing pending 🎉", "ends": "ends", "all_ok": "all sources ✓",
    "rel_short": "{v}: cut {cut} ({n} workdays)",
    "w_untested": "🧪 In {b} untested (goes into {rel}): ", "w_waiting": "⏳ Yours, waiting on others: ",
    "w_news": "🔔 News on PRs you reviewed: ", "w_mentioned": "🔔 Mentioning you: ", "w_story": "🔀 Merged into your story branches: ",
    "w_forgotten": "🗂️ Assigned, out of the sprint and idle {d}+ days (close or hand back?): ",
    "w_stale": "💤 PRs idle {d}+ days (close or resume?): ", "w_issues": "GitHub issues assigned: ",
    "src_jira": "Jira", "src_mail": "mail", "src_calendar": "calendar",
    "act_review": "Review {pr} by @{a}", "act_followup": "Check {pr}: {notes}", "act_mine": "{pr}: {todo}",
    "act_comm": "Reply to {who} ({src}): {ask}", "act_jira_comment": "Reply on {key} to {who}",
    "act_risk": "Test or warn: {key} is in {b} untested and goes into {rel}",
    "facts": "Facts for the daily script (don't show them as they are)",
},
}

WEEK = {"es": ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"], "en": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]}


def fmt_day(lang, d):
    d = as_date(d) if not isinstance(d, dt.date) else d
    return f"{WEEK[lang][d.weekday()]} {d.day}/{d.month}" if d else "?"


def code(lang, item):
    by = ", ".join(item.get("by") or [])
    return L[lang]["codes"].get(item["code"], item["code"]).format(n=item.get("n"), by=by)


def pr_ref(pr):
    return f"{pr['repo']}#{pr['number']}"


def ago(now, when):
    if not when:
        return "?"
    hours = (now - when).total_seconds() / 3600
    return f"{max(int(hours), 0)}h" if hours < 48 else f"{int(hours // 24)}d"


def hm(seconds):
    if seconds is None:
        return "?"
    h, m = divmod(int(seconds) // 60, 60)
    return f"{h}h{m:02d}" if m else f"{h}h"


def capped(lang, lines, cap=CAP):
    shown = lines[:cap]
    if len(lines) > cap:
        shown.append(L[lang]["more"].format(n=len(lines) - cap))
    return shown


# ---------------------------------------------------------------- Jira flow


def flow_for(cfg, key, issue_type=None):
    """The workflow of a ticket: its project's flow, or the one of its issue type when the
    project lists several (jira.flow.<PROJECT>.workflows, each with types, order, transitions
    and the states start/review/qa/merge_wait/release/done/tested/resolved)."""
    flows = (cfg.get("jira") or {}).get("flow") or {}
    project = flows.get(key.split("-")[0]) or flows.get("default") or {}
    workflows = project.get("workflows")
    if not workflows:
        flow = dict(project)
        flow.setdefault("qa", flow.get("merged"))  # older configs
        return flow
    wanted = (issue_type or "").lower()
    chosen = next((w for w in workflows if wanted in [t.lower() for t in w.get("types", [])]), workflows[0])
    return {**chosen, "story_prefix": project.get("story_prefix", "story/")}


def path_to(flow, status, target):
    """Shortest chain of legal transitions from status to target (without passing through
    the discarded state), or None when the workflow has no transitions or no way there."""
    graph = {k.lower(): v for k, v in (flow.get("transitions") or {}).items()}
    if not graph or not status or not target:
        return None
    skip = (flow.get("discarded") or "").lower()
    queue, seen = [(status, [])], {status.lower()}
    while queue:
        node, path = queue.pop(0)
        for nxt in graph.get(node.lower(), []):
            if nxt.lower() in seen or (nxt.lower() == skip and nxt.lower() != target.lower()):
                continue
            if nxt.lower() == target.lower():
                return path + [nxt]
            seen.add(nxt.lower())
            queue.append((nxt, path + [nxt]))
    return None


def position(flow, status):
    order = [s.lower() for s in flow.get("order") or []]
    return order.index(status.lower()) if status and status.lower() in order else None


def before(flow, status, target):
    """True if status comes before target in the project's flow (None: unknown)."""
    a, b = position(flow, status), position(flow, target)
    return None if a is None or b is None else a < b


def tested(flow, issue):
    if issue["status_category"] == "done":
        return True
    target = flow.get("tested")
    if not target:
        return None
    b = before(flow, issue["status"], target)
    return None if b is None else not b


# ---------------------------------------------------------------- render


def run_render(args):
    cfg, zone = cfg_and_zone()
    lang = args[args.index("--lang") + 1] if "--lang" in args else "en"
    lang = lang if lang in L else "en"
    t = L[lang]
    now = dt.datetime.now(zone)
    today = dt.date.fromisoformat(args[args.index("--date") + 1]) if "--date" in args else now.date()
    out = folder(today)
    problems, data = validate(out)
    if problems:
        print("NOT READY. Fix these and run render again:")
        print("\n".join(f"- {p}" for p in problems))
        sys.exit(1)
    ctx, gh, act = data["context"], data["github"], data["activity"]["tickets"]
    since = ts(ctx["since"])
    ok = {s: data[s].get("status") == "ok" for s in COLLECTED}
    jira = data["jira"] if ok["jira"] else {"issues": [], "comments": [], "sprint": None}
    issues = {i["key"]: i for i in jira.get("issues", [])}
    branch = gh.get("release_branch") or "develop"
    rel = ctx.get("release")
    lines = []

    # ---- release
    risk_items, risk_open = [], []
    if rel and rel.get("phase") and rel["phase"] != "none":
        v, dep = rel["version"], fmt_day(lang, rel.get("deploy")) if rel.get("deploy") else "?"
        phase_text = t[f"phase_{rel['phase']}"].format(v=v, b=branch, cut=fmt_day(lang, rel["regression_start"]),
                                                      n=rel["workdays_to_cut"], rs=fmt_day(lang, rel["regression_start"]),
                                                      re=fmt_day(lang, rel["regression_end"]), dep=dep)
    elif rel and rel.get("phase") == "none":
        phase_text = t["phase_none"].format(last=rel["last"])
    else:
        phase_text = None
    seen_keys = set()
    for pr in gh.get("my_merged", []):
        when = pr.get("in_release_branch")
        key = (pr["keys"] or [None])[0]
        if not when or not key or key in seen_keys:
            continue
        seen_keys.add(key)
        issue = issues.get(key)
        if not issue:
            continue
        flow = flow_for(cfg, key, issue.get("type"))
        if tested(flow, issue) is not False:
            continue
        r = release_for(cfg, as_date(when))
        if r and as_date(r.get("deploy") or r["regression_end"]) < today:
            continue  # already released
        risk_items.append({"key": key, "status": issue["status"], "when": when, "release": r["version"] if r else "?", "pr": pr_ref(pr)})
    if rel and rel.get("phase") == "sprint" and rel["workdays_to_cut"] <= 3:
        for pr in gh.get("mine", []):
            if pr["base"] == branch and not pr["draft"]:
                risk_open.append(pr)

    # ---- Jira checks
    fixes = []

    to_merge = []

    def fix(kind, text, key, target=None, path=None, asks=None):
        item = {"n": len(fixes) + 1, "kind": kind, "key": key, "target": target, "text": text}
        if kind == "transition":
            steps = path or [target]
            item["path"] = steps
            prev = [issues[key]["status"]] + steps[:-1]
            item["asks"] = [f"{a} → {b}: {asks[f'{a}>{b}']}" for a, b in zip(prev, steps) if f"{a}>{b}" in asks]
        fixes.append(item)

    open_by_key, merged_by_key = {}, {}
    for pr in gh.get("mine", []):
        if pr["keys"]:
            open_by_key.setdefault(pr["keys"][0], pr)
    for pr in gh.get("my_merged", []):
        if pr["keys"]:
            merged_by_key.setdefault(pr["keys"][0], pr)
    two_back = workday_start(cfg, zone, 2).date()
    forgotten = []
    for key, issue in issues.items():
        if issue["status_category"] == "done":
            continue
        flow = flow_for(cfg, key, issue.get("type"))
        status = issue["status"]
        mine = issue.get("assignee_me")
        work_days = sorted(d for d, x in act.get(key, {}).get("days", {}).items()
                           if any(x[k] for k in ("commit", "edit", "session", "pr", "gh_commit")))
        pr_open, pr_merged = open_by_key.get(key), merged_by_key.get(key)
        story = flow.get("story_prefix") or "story/"
        target, why = None, None
        if mine and flow.get("resolved"):
            # incident flow: merged into the release branch means resolved
            if pr_merged and not pr_open and pr_merged["base"] == branch:
                target, why = flow["resolved"], t["why_merged_dev"].format(pr=pr_ref(pr_merged), b=branch)
        elif mine and pr_merged and not pr_open:
            if (pr_merged.get("head") or "").startswith(story) and pr_merged["base"] == branch:
                # the story branch itself reached develop: QA was done on its ephemeral environment
                target, why = flow.get("release"), t["why_story_dev"].format(pr=pr_ref(pr_merged), b=branch)
            elif pr_merged["base"].startswith(story) and pr_merged.get("in_release_branch"):
                target, why = flow.get("release"), t["why_story_dev"].format(pr=pr_ref(pr_merged), b=branch)
            elif pr_merged["base"].startswith(story):
                target, why = flow.get("qa"), t["why_merged_story"].format(pr=pr_ref(pr_merged), base=pr_merged["base"])
            elif pr_merged["base"] == branch:
                # small task or bug straight to develop: QA tests in develop
                target, why = flow.get("qa"), t["why_merged_dev"].format(pr=pr_ref(pr_merged), b=branch)
        elif mine and pr_open and not pr_open["draft"] and flow.get("review"):
            target, why = flow["review"], t["why_pr_open"].format(pr=pr_ref(pr_open))
        if not target and (work_days or pr_open) and flow.get("start") and (issue["status_category"] == "new" or before(flow, status, flow["start"])):
            target = flow["start"]
            why = t["why_pr_open"].format(pr=pr_ref(pr_open)) if pr_open else t["why_work"].format(days=", ".join(fmt_day(lang, d) for d in work_days[-3:]))
        parent = issues.get(issue.get("parent") or "")
        if flow.get("done_shortcut") and parent and parent["status_category"] == "done" and parent["status"] != (flow.get("discarded") or "") \
                and issue["status_category"] != "done":
            target, why = flow.get("done"), t["why_parent_done"].format(parent=parent["key"])
        if target and before(flow, status, target):
            fix("transition", t["fix_move"].format(key=key, status=status, target=target, why=why), key, target,
                path_to(flow, status, target), flow.get("asks") or {})
        if mine and status.lower() == (flow.get("merge_wait") or "").lower() and not (pr_merged and pr_merged["base"] == branch) \
                and rel and rel.get("phase") == "sprint":
            to_merge.append(key)
        if not mine and work_days and not issue.get("subtasks"):
            fix("assign", t["fix_assign"].format(key=key, days=", ".join(fmt_day(lang, d) for d in work_days[-3:])), key)
        last = max([as_date(d) for d in work_days] + [as_date(issue["updated"])] +
                   ([as_date(pr_open["updated"])] if pr_open else []), default=None)
        if mine and not issue.get("in_sprint") and last and workdays_between(cfg, last, today) > 30:
            forgotten.append(key)
            continue
        if mine and issue["status_category"] == "indeterminate" and not issue.get("subtasks"):
            started = not flow.get("start") or before(flow, status, flow["start"]) is False
            in_dev = not flow.get("review") or before(flow, status, flow["review"]) is not False
            if started and in_dev and last and last < two_back:
                fix("ask", t["fix_stale"].format(key=key, status=status, last=fmt_day(lang, last)), key)
        est, rem, spent = issue.get("estimate_s"), issue.get("remaining_s"), issue.get("spent_s")
        developing = issue["status_category"] == "indeterminate" and (not flow.get("review") or before(flow, status, flow["review"]) is not False)
        if mine and developing and est and spent and (spent > est or rem == 0):
            fix("estimate", t["fix_estimate"].format(key=key, spent=hm(spent), est=hm(est), rem=hm(rem)), key)
        if mine and issue.get("due") and as_date(issue["due"]) < today:
            fix("raise", t["fix_due"].format(key=key, due=fmt_day(lang, issue["due"]), status=status), key)
        sprint_end = as_date((jira.get("sprint") or {}).get("end"))
        if mine and issue.get("in_sprint") and sprint_end and issue["status_category"] == "new" and 0 <= workdays_between(cfg, today, sprint_end) <= 2:
            fix("raise", t["fix_sprint_end"].format(key=key, status=status, end=fmt_day(lang, sprint_end)), key)
        subs = issue.get("subtasks") or []
        if subs and all(s.get("status_category") == "done" for s in subs) and mine:
            fix("ask", t["fix_children_done"].format(key=key, status=status, why=t["why_children_done"]), key)
        elif subs and issue["status_category"] == "new" and any(s.get("status_category") == "indeterminate" for s in subs):
            target = flow.get("start") or t["next_status"]
            fix("transition", t["fix_move"].format(key=key, status=status, target=target, why=t["why_parent_progress"]), key, flow.get("start"))
    unanswered = [c for c in jira.get("comments", []) if not c["by_me"] and c["addressed_to_me"] and not c["answered"]]
    # numbered warning lines: one per target status for moves, one per other fix
    moves, groups = {}, []
    for f in fixes:
        if f["kind"] == "transition" and f.get("target"):
            if f["target"] not in moves:
                moves[f["target"]] = {"text": None, "fixes": []}
                groups.append(moves[f["target"]])
            moves[f["target"]]["fixes"].append(f)
        else:
            groups.append({"text": f["text"], "fixes": [f]})
    for n, g in enumerate(groups, 1):
        g["n"] = n
        if g["text"] is None:
            g["text"] = f"{t['move_to'].format(target=g['fixes'][0]['target'])}: {', '.join(x['key'] for x in g['fixes'])}"
    with open(os.path.join(out, "fixes.json"), "w", encoding="utf-8") as f:
        json.dump(groups, f, ensure_ascii=False, indent=1)

    # ---- mail
    comms = []
    if ok["mail"]:
        for m in data["mail"]["items"]:
            if m["flagged"] or m["unread"]:
                when = ts(m["received"])
                comms.append({"src": t["mail"], "who": m["from"], "what": m["ask"] or m["subject"], "subject": m["subject"],
                              "when": when, "overdue": when < since})
    comms.sort(key=lambda c: (not c["overdue"], c["when"]))

    # ---- how things are named: a ticket is always "KEY name", a PR always "KEY name · repo#n" (linked)
    def short(text, n=45):
        text = re.sub(r"^\s*(\[[^\]]*\]\s*)+", "", text or "").strip()
        return text if len(text) <= n else text[:n - 1].rstrip() + "…"

    def tk(key, n=45):
        name = issues.get(key, {}).get("summary")
        return f"**{key}** {short(name, n)}" if name else f"**{key}**"

    def cap1(text):
        return text[:1].upper() + text[1:]

    def pr_link(pr):
        return f"[{pr['repo'].split('-')[0]}#{pr['number']}]({pr['url']})"

    def pr_label(pr, n=45, url=False):
        key = (pr.get("keys") or [None])[0]
        head = tk(key, n) if key and key in issues else short(pr["title"], n)
        # url=True: the plain URL, which any terminal makes clickable
        return f"{head} · {pr['url']}" if url else f"{head} · {pr_link(pr)}"

    # ---- one list of things to do today, each item once, in priority order
    actions = []
    for c in comms:
        if c["overdue"]:
            actions.append(t["do_comm"].format(icon="📧" if c["src"] == t["mail"] else "💬", who=c["who"], ago=ago(now, c["when"]), ask=short(c["what"], 110)))
    for pr in sorted(gh.get("review_requested", []), key=lambda p: (not p["direct"], p["created"])):
        if not pr["draft"]:
            actions.append(t["do_review"].format(a=pr["author"], pr=pr_label(pr, url=True), re=t["rereview"] if pr["my_last_review"] else ""))
    fu = gh.get("followups", [])
    for pr in fu:
        if any(n["code"] in ("new_commits", "threads_answered") for n in pr["notes"]):
            actions.append(t["do_followup"].format(pr=pr_label(pr, url=True), notes=cap1("; ".join(code(lang, n) for n in pr["notes"]))))
    order = ["answer_threads", "changes_requested", "read_comments", "conflicts", "fix_ci", "no_reviewer", "ready_to_merge"]
    idle_limit = 30
    stale = [p for p in gh.get("mine", []) if ts(p["updated"]) and (now - ts(p["updated"])).days >= idle_limit]
    active = [p for p in gh.get("mine", []) if p not in stale]
    mine_todo = [p for p in active if any(x["code"] in order for x in p["todo"])]
    mine_todo.sort(key=lambda p: min(order.index(x["code"]) for x in p["todo"] if x["code"] in order))
    for pr in mine_todo:
        actions.append(t["do_mine"].format(pr=pr_label(pr, url=True), todo=cap1("; ".join(code(lang, x) for x in pr["todo"]))))
    for k in to_merge:
        actions.append(t["do_merge"].format(key=tk(k), b=branch))
    for c in unanswered:
        actions.append(t["do_jira_comment"].format(key=tk(c["key"]), who=c["author"]))
    for c in comms:
        if not c["overdue"]:
            actions.append(t["do_comm"].format(icon="📧" if c["src"] == t["mail"] else "💬", who=c["who"], ago=ago(now, c["when"]), ask=short(c["what"], 110)))

    # ---- things to keep an eye on (nothing to do right now)
    watch = []
    if risk_items:
        watch.append(t["w_untested"].format(b=branch, rel=risk_items[0]["release"]) + "; ".join(tk(r["key"], 35) for r in risk_items))
    for pr in risk_open:
        watch.append(t["risk_open"].format(pr=pr_label(pr), b=branch, cut=fmt_day(lang, rel["regression_start"]), v=rel["version"]))
    waiting = [p for p in active if p not in mine_todo]
    if waiting:
        watch.append(t["w_waiting"] + "; ".join(pr_label(p, 35) + (f" ({'; '.join(code(lang, x) for x in p['wait'])})" if p["wait"] else "") for p in waiting[:CAP]))
    news = [p for p in fu if not any(n["code"] in ("new_commits", "threads_answered") for n in p["notes"])]
    if news:
        watch.append(t["w_news"] + "; ".join(f"{pr_label(p, 35)} ({'; '.join(code(lang, n) for n in p['notes'])})" for p in news[:CAP]))
    mn = gh.get("mentioned", [])
    if mn:
        watch.append(t["w_mentioned"] + "; ".join(pr_label(p, 35) for p in mn[:CAP]))
    moves_story = [p for p in gh.get("merged_org", []) if p.get("affects")]
    if moves_story:
        watch.append(t["w_story"] + "; ".join(f"{pr_link(p)} → {p['base']}" for p in moves_story[:CAP]))
    if forgotten:
        watch.append(t["w_forgotten"].format(d=30) + ", ".join(f"**{k}**" for k in forgotten[:8]) + (" …" if len(forgotten) > 8 else ""))
    if stale:
        watch.append(t["w_stale"].format(d=idle_limit) + ", ".join(pr_link(p) for p in stale))
    if gh.get("issues"):
        watch.append(t["w_issues"] + ", ".join(pr_link(i) for i in gh["issues"][:CAP]))

    # ---- output
    head = [f"## ☀️ {t['title']} · {fmt_day(lang, today)}"]
    sub = []
    sprint = jira.get("sprint")
    if sprint and sprint.get("name"):
        sub.append(sprint["name"] + (f" ({t['ends']} {fmt_day(lang, sprint['end'])})" if sprint.get("end") else ""))
    if rel and rel.get("phase") == "sprint":
        sub.append(t["rel_short"].format(v=rel["version"], cut=fmt_day(lang, rel["regression_start"]), n=rel["workdays_to_cut"]))
    elif phase_text:
        sub.append(phase_text)
    if ok["calendar"]:
        events = [e for e in data["calendar"]["events"] if not e["cancelled"] and e["response"] != "declined"
                  and e["show_as"] != "free" and not e.get("all_day")]
        events.sort(key=lambda e: e["start"])
        sub.append("📅 " + (", ".join(f"{ts(e['start']).astimezone(zone).strftime('%H:%M')} {e['subject']}" for e in events) or t["no_meetings"]))
    lines += head + ([" · ".join(sub)] if sub else [])

    lines.append(f"\n### {t['first']}")
    if actions:
        lines += [f"{i}. {a}" for i, a in enumerate(actions[:10], 1)]
        if len(actions) > 10:
            lines.append(t["more"].format(n=len(actions) - 10))
    else:
        lines.append(t["nothing"])

    if watch:
        lines.append(f"\n### {t['watch']}")
        lines += [f"- {w}" for w in watch]

    if groups:
        lines.append(f"\n### {t['fixes']}")
        for g in groups:
            if g["fixes"][0]["kind"] == "transition" and g["fixes"][0].get("target"):
                def via(f):
                    extra = f" ({t['via']} {' → '.join(f['path'][:-1])})" if len(f.get("path") or []) > 1 else ""
                    return tk(f["key"], 35) + extra + (" ⚠ " + "; ".join(f["asks"]) if f.get("asks") else "")
                lines.append(f"{g['n']}. → **{g['fixes'][0]['target']}**: " + "; ".join(via(f) for f in g["fixes"]))
            else:
                key = g["fixes"][0]["key"]
                lines.append(f"{g['n']}. " + g["text"].replace(key, tk(key, 35), 1))

    problems_cov = []
    for s_ in COLLECTED:
        d = data[s_]
        if d.get("status") != "ok":
            problems_cov.append(f"{t['src_' + s_]} ⚠ {t['unavailable']}")
        elif d.get("capped"):
            problems_cov.append(f"{t['src_' + s_]} ⚠ {t['capped']}")
    lines.append(f"\n_{t['coverage']}: " + (" · ".join(problems_cov) if problems_cov else t["all_ok"]) + "_")
    rr = gh.get("review_requested", [])
    print("\n".join(lines))

    # ---- facts for the daily script
    prev = ctx["previous_workday"]
    print(f"\n<!-- {t['facts']} -->")
    sprint = jira.get("sprint")
    if sprint:
        print(f"sprint: {sprint.get('name')} · goal: {sprint.get('goal') or '-'} · ends {sprint.get('end') or '-'}")
    if phase_text:
        print(f"release: {phase_text}")
    print(f"yesterday ({prev}):")
    for key, tk in sorted(act.items()):
        d = tk["days"].get(prev)
        if not d:
            continue
        summary = issues.get(key, {}).get("summary", "")
        counts = ", ".join(f"{k} {v}" for k, v in d.items() if k != "subjects" and v)
        print(f"- {key} {summary[:70]} · {counts} · {' | '.join(d['subjects'])}")
    in_progress = [i for i in issues.values() if i.get("assignee_me") and i["status_category"] == "indeterminate"
                   and i["key"] not in forgotten and (i.get("in_sprint") or i["key"] in act)
                   and tested(flow_for(cfg, i["key"], i.get("type")), i) is not True][:10]
    print("in progress (mine): " + "; ".join(f"{i['key']} {i['summary'][:50]} ({i['status']})" for i in in_progress))
    print("first things: " + " | ".join(actions[:CAP]))
    blockers = [f"{pr_ref(p)} waiting review {ago(now, ts(p['created']))} ({'; '.join(code(lang, x) for x in p['wait'])})"
                for p in active if not p["todo"] and any(x["code"] == "review_from" for x in p["wait"]) and ts(p["updated"]) < since]
    blockers += [f"{pr_ref(p)} CI failing" for p in active if any(x["code"] == "fix_ci" for x in p["todo"])]
    blockers += [f["text"] for f in fixes if f["kind"] in ("ask", "raise")]
    blockers += [f"{r['key']} in {branch} untested → {r['release']}" for r in risk_items]
    print("possible impediments: " + (" | ".join(blockers) or "none"))


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("init", "schema", "check", "render"):
        sys.exit(__doc__)
    {"init": run_init, "schema": run_schema, "check": run_check, "render": run_render}[sys.argv[1]](sys.argv[2:])


if __name__ == "__main__":
    main()
