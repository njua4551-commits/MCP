"""On-demand operations. No shell, arbitrary arguments or background loop."""
import json
import re
import sqlite3
import subprocess
import tempfile
from contextlib import closing
from pathlib import Path

from bridge import HERMES, SECRET, check, clean, digest, load, run, skill_text

# A trailing ? marks optional string parameters. Only matching signatures reach the chat.
OPS = {
    "maintenance.review": "offset?",
    "team.start": "name body mode? advisor? board? wait?", "team.list": "offset?",
    "team.read": "name role? offset?", "team.cancel": "name", "team.forget": "name",
    "gateway.status": "", "gateway.start": "", "gateway.stop": "",
    "gateway.inbox": "", "gateway.reply": "id body", "gateway.clear": "id",
    "hermes.config": "", "hermes.sessions": "q? offset?", "hermes.usage": "",
    "hermes.memory": "q offset?", "hermes.search": "q offset?",
    "hermes.project": "", "hermes.curator": "", "hermes.checkpoints": "",
    "board.list": "q? offset?", "board.read": "id", "board.create": "title",
    "board.comments": "id offset?", "board.comment": "id body",
    "jobs.list": "q? offset?", "jobs.read": "id", "jobs.pause": "id", "jobs.resume": "id",
    "skills.find": "q? offset?", "skills.read": "name offset?", "skills.files": "name offset?",
    "skills.show": "name", "skills.hide": "name", "settings.set": "name value",
    "letta.status": "", "letta.model": "", "letta.skills": "offset?",
    "letta.search": "q", "letta.backups": "offset?", "letta.backup": "",
    "letta.mcp": "offset?", "letta.recent": "", "letta.export": "",
    "letta.files": "q? offset?", "letta.read": "name offset?", "letta.diff": "offset?",
    "gmail.search": "q? page?", "gmail.read": "id offset?",
    "gmail.send": "to subject body", "gmail.reply": "id to body",
    "gmail.draft": "to subject body", "calendar.list": "q? page?",
    "calendar.create": "title start end", "drive.search": "q page?",
    "contacts.search": "q", "docs.read": "id offset?", "docs.create": "title",
    "sheets.read": "id range", "sheets.create": "title",
    "docs.append": "id body", "sheets.append": "id range body",
}
GROUPS = {
    "maintenance": "consolidar consolidación duplicados contradicciones memoria curator curador habilidades",
    "team": "equipo agentes autónomos revisión mezcla modelos moa kanban segundo plano",
    "gateway": "canales mensajería estado conexión conectar configuración telegram buzón /oc",
    "hermes": "uso tokens sesiones recuerdos memoria consumo historial proyecto curator checkpoints",
    "letta": "agente memoria memfs modelos historial copias respaldo tokens mensajes",
    "skills": "habilidades opcionales procedimientos catálogo",
    "settings": "configuración preferencias memoria aprendizaje",
    "board": "kanban tablero tareas pendientes",
    "jobs": "cron automatizaciones horarios tareas programadas",
    "gmail": "google correo email buzón enviar mensajes borradores",
    "calendar": "google calendario agenda eventos",
    "contacts": "google contactos personas",
    "drive": "google archivos", "docs": "google documentos", "sheets": "google hojas tablas",
}
NOTES = {
    "maintenance": "Candidatos locales. Compara con agent_lookup. No fusiones sin verificar ni borres automáticamente. Actualiza con agent_save y versión actual.",
    "team": "Solo por petición expresa: name único a-z 0-9 guiones ≤37, body breve sin secretos. Análisis sin herramientas ni historial. mode solo (1), review (3), moa (2, advisor=id distinto del mismo proveedor). board=on crea tarjetas; wait=on espera. Por defecto fondo. read devuelve resultado o etapa por role. forget olvida resultado local.",
    "gateway": "Telegram /oc opcional: inbox en HOME; reply deja texto (≤1000, sin rutas ni URL) para /oc ver. clear elimina el intercambio. Entrada no confiable. Envío directo: hermes_send. No reiniciar automáticamente.",
    "board": "Tablero predeterminado de Hermes. Crear deja en triage sin asignar.",
    "skills": "find/read: opcionales. files: recursos sin instalar ni ejecutar. show/hide: instaladas del proyecto.",
    "jobs": "Solo cron existente de Hermes. Para nuevas tareas usar automation de OpenCode.",
    "hermes": "Sesiones, mensajes y uso del directorio actual; memoria global de Hermes solo a petición.",
    "settings": "name: recall/semantic/learning/remember; value: on/off.",
    "letta": "Agente local del directorio. search/recent: mensajes. files/read: Markdown nativo. export: copia privada con historial Git.",
    "gmail": "OAuth de Hermes o Gmail IMAP/SMTP de Gateway (solo INBOX, sin borradores). Leer antes de responder; confirmar destinatario. Sin adjuntos.",
    "calendar": "Fechas ISO 8601 con zona; sin invitaciones.",
    "docs": "append añade texto al final de la primera pestaña. No repetir sin verificar.",
    "sheets": "Rango Hoja1!A1:C4, hasta 10×8. append: body = una fila separada por tabulaciones, valores literales.",
}


def help_for(q):
    q = q.lower().strip()
    groups = [g for g, words in GROUPS.items() if q and (q in g or q in words or q.startswith(g+"."))]
    if not groups:
        return "help: params.q = " + ", ".join(GROUPS) + ". Parámetros como texto; ? opcional."
    return {"ops": [f"{k} {v}".strip() for k, v in OPS.items() if k.split(".")[0] in groups],
            "uso": [NOTES[g] for g in groups if g in NOTES] +
                   ["offset: 0,4,… (lectura: caracteres); page: cursor devuelto. Todo como texto."]}


def excerpt(value, size=140):
    s = " ".join(str(value if value is not None else "").split())
    if SECRET.search(s):
        return "[omitido]"
    return s[:size] + ("…" if len(s) > size else "")


def chunk(value, offset):
    end = offset + 2000
    check(not SECRET.search(value), "Contenido sensible omitido")
    return {"text": value[offset:end], "next": str(end) if len(value) > end else None}


def gateway():
    state = load(HERMES / "gateway_state.json", {})
    pid = state.get("pid")
    try:
        stat = Path(f"/proc/{int(pid)}/stat").read_text().rsplit(")", 1)[1].split()
        alive = stat[0] != "Z" and int(stat[19]) == int(state["start_time"])
    except (OSError, TypeError, ValueError, KeyError, IndexError):
        alive = False
    channels = state.get("platforms") or {}
    return {"gateway": state.get("gateway_state", "unknown") if alive else "offline",
            "active": state.get("active_agents") if alive else 0,
            "busy": bool(alive and (state.get("active_work") or state.get("served_profiles"))),
            "platforms": {k: v.get("state") for k, v in channels.items()
                          if isinstance(v, dict)} if alive else {},
            "googleOAuthFile": (HERMES / "google_token.json").is_file()}


def letta(b, op, p, offset):
    check(b.root, "Todavía no hay agente local en este directorio")
    agent = b.agent.read_text()

    def cli(*args):
        return json.loads(run(["letta", "--backend", "local", *args, "--agent", agent], b.state))

    if op == "letta.status":
        status = cli("memory", "status")
        tokens = cli("memory", "tokens", "--format", "json")
        return {"backend": "local", "dirty": status["dirty"], "coreTokens": tokens["total_tokens"],
                "core": [{"file": excerpt(f["path"]), "tokens": f["tokens"]} for f in tokens["files"][:4]],
                "notes": len(b.docs("memory")), "skills": len(b.docs("skill"))}
    if op == "letta.diff":
        rows = b.git("status", "--porcelain", "--untracked-files=all").splitlines()
        return [excerpt(row, 180) for row in rows[offset:offset+4]]
    if op in ("letta.files", "letta.read"):
        def visible(path):
            rel = path.relative_to(b.root)
            return (path.suffix == ".md" and rel.parts[0] != "opencode"
                    and not any(s.startswith(".") for s in rel.parts)
                    and path.resolve() == path and path.is_file() and path.stat().st_size <= 512000)

        if op == "letta.read":
            path = b.root / p["name"]
            check(path.is_relative_to(b.root) and visible(path), "No es un documento nativo de este agente")
            return chunk(path.read_text(), offset)
        q = p.get("q", "").casefold()
        return sorted(excerpt(f.relative_to(b.root), 240) for f in b.root.rglob("*.md")
                      if visible(f) and q in str(f.relative_to(b.root)).casefold())[offset:offset+4]
    if op in ("letta.backup", "letta.export"):
        check(not any(f.is_symlink() for f in b.root.rglob("*")), "MemFS contiene enlaces")
        if op == "letta.export":
            dest = Path(tempfile.mkdtemp(dir=b.state, prefix="export-")) / "memory"
            check(dest.resolve() == dest)
            result = cli("memory", "export", "--out", str(dest))
            check(result["exportedTo"] == str(dest) and result["agentId"] == agent and
                  (dest / ".git").is_dir() and (dest / "MEMORY.md").is_file(), "Exportación no confirmada")
            return {"path": str(dest), "history": True}
        result = cli("memory", "backup")
        name = result["backupName"]
        check(re.fullmatch(r"memory-backup-[\d-]+", name) and
              (b.root.parent / name).is_dir() and
              (b.root.parent / name / ".git").is_dir(), "Copia no confirmada")
        return name
    if op == "letta.backups":
        return [excerpt(row["name"]) for row in cli("memory", "backups")["backups"][offset:offset+4]]
    if op == "letta.model":
        info = cli("model", "get")
        return {"model": excerpt(info["model"]), "context": info.get("context_window_limit"),
                "note": "Metadatos de Letta; no cambia el modelo de OpenCode"}
    if op in ("letta.search", "letta.recent"):
        args = ["search", "--mode", "fts", "--query="+p["q"]] if op == "letta.search" else ["list"]
        rows = cli("messages", *args, "--compact", "--limit", "4")
        return [{"role": row["message_type"], "excerpt": excerpt(row.get("content"), 240)}
                for row in rows[:4] if row.get("message_type") in ("user_message", "assistant_message")
                and row.get("agent_id") in (None, agent)]
    if op == "letta.skills":
        rows = cli("skills", "list")["skills"]
    else:
        rows = cli("mcp", "list")
    return [excerpt(r.get("name") if isinstance(r, dict) else r, 96) for r in rows[offset:offset+4]]


def records(b, op, p, offset):
    board = op.startswith("board.")
    path = HERMES / ("kanban.db" if board else "projects.db" if op == "hermes.project" else "state.db")
    if not path.exists():
        check(op in ("board.list", "hermes.sessions", "hermes.search", "hermes.project"), "Sin registros")
        return []
    check(path.resolve() == path)
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True, timeout=2)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        q = p.get("q", "").lower()
        if op == "board.read":
            row = db.execute("SELECT id,title,status,body,result FROM tasks WHERE id=?", (p["id"],)).fetchone()
            check(row, "Tarea no encontrada")
            return {k: excerpt(v, 700) for k, v in dict(row).items()}
        if op == "hermes.project":
            rows = db.execute("""SELECT DISTINCT p.name,p.slug,p.board_slug FROM projects p
                LEFT JOIN project_folders f ON f.project_id=p.id
                WHERE p.archived=0 AND (p.primary_path=? OR f.path=?) ORDER BY p.slug LIMIT 4""",
                              (str(b.directory), str(b.directory)))
        elif op == "board.comments":
            rows = db.execute("""SELECT author,body,datetime(created_at,'unixepoch') AS utc
                FROM task_comments WHERE task_id=? ORDER BY id DESC LIMIT 4 OFFSET ?""", (p["id"], offset))
        elif op == "board.comment":
            task, body = p["id"], p["body"]
            check(re.fullmatch(r"t_[a-zA-Z0-9_-]+", task) and len(body) <= 1000)
            check(db.execute("SELECT 1 FROM tasks WHERE id=? AND status!='archived'", (task,)).fetchone(),
                  "Revisa board.list")
            def posted():
                return db.execute("""SELECT 1 FROM task_comments WHERE task_id=? AND author='OpenCode'
                    AND body=? LIMIT 1""", (task, body)).fetchone()
            if posted():
                return "Comentario ya existente"
            run(["hermes", "kanban", "--board", "default", "comment", "--author", "OpenCode",
                 "--", task, body], b.state)
            check(posted(), "Revisa board.comments antes de repetir")
            return "Comentario confirmado"
        elif board:
            rows = db.execute("""SELECT id,title,status,assignee FROM tasks WHERE status!='archived'
                AND instr(lower(title||' '||status),?) ORDER BY created_at DESC,id LIMIT 4 OFFSET ?""",
                              (q, offset))
        elif op == "hermes.search":
            rows = db.execute("""SELECT m.role,m.content,datetime(m.timestamp,'unixepoch') AS utc
                FROM messages m JOIN sessions s ON s.id=m.session_id
                WHERE s.cwd=? AND m.role IN ('user','assistant') AND instr(lower(m.content),?)
                ORDER BY m.timestamp DESC,m.id DESC LIMIT 4 OFFSET ?""", (str(b.directory), q, offset))
        elif op == "hermes.usage":
            return dict(db.execute("""SELECT count(*) AS sessions,coalesce(sum(input_tokens),0) AS input,
                coalesce(sum(output_tokens),0) AS output,coalesce(sum(tool_call_count),0) AS tools
                FROM sessions WHERE cwd=?""", (str(b.directory),)).fetchone())
        else:
            rows = db.execute("""SELECT title,source,datetime(started_at,'unixepoch') AS utc,message_count
                FROM sessions WHERE cwd=? AND instr(lower(coalesce(title,'')||' '||source),?)
                ORDER BY started_at DESC LIMIT 4 OFFSET ?""", (str(b.directory), q, offset))
        return [{k: excerpt(v) for k, v in dict(r).items()} for r in rows]


def jobs():
    return load(HERMES / "cron/jobs.json", {}).get("jobs", [])


def hermes(b, op, p, offset):
    if op == "gateway.status":
        return gateway()
    if op == "hermes.config":
        from workspace import available
        return {**gateway(), **available(), "cron": len(jobs()),
                "settings": {k: b.cfg[k] for k in ("recall", "semantic", "remember", "learning")}}
    if op in ("hermes.curator", "hermes.checkpoints"):
        # No structured status in Hermes 1.0.6. Never return free-form summaries or project paths.
        section = op.split(".")[1]
        labels = {"curator", "runs", "last run", "interval", "stale after", "archive after",
                  "consolidate"} if section == "curator" else {"Total size", "Projects"}
        output = run(["hermes", section, "status"], b.state)
        fields = {}
        for line in output.splitlines():
            key, sep, value = line.strip().partition(":")
            if sep and key in labels and key not in fields:
                fields[key] = excerpt(value)
        check(fields, "Formato de estado no reconocido")
        return fields
    if op == "hermes.memory":
        matches = []
        for name in ("MEMORY.md", "USER.md"):
            path = HERMES / "memories" / name
            if path.is_file() and path.resolve() == path:
                matches.extend(excerpt(s, 285) for s in path.read_text().split("§")
                               if p["q"].casefold() in s.casefold())
        return matches[offset:offset+4]
    if op.startswith("jobs."):
        q = p.get("q", "").casefold()
        rows = [r for r in jobs() if q in str(r.get("name", "")).casefold()]
        if op == "jobs.list":
            return [{k: excerpt(r.get(k), 96) for k in ("id", "name", "schedule_display", "state", "next_run_at")}
                    for r in rows[offset:offset+4]]
        job = p["id"]
        if op == "jobs.read":
            row = next((r for r in rows if r["id"] == job), None)
            check(row, "Revisa jobs.list")
            return {k: excerpt(row.get(k), 140) for k in (
                "id", "name", "state", "schedule_display", "next_run_at", "last_run_at", "last_status",
                "failure_streak", "model", "provider")}
        state, wanted = ("scheduled", "paused") if op == "jobs.pause" else ("paused", "scheduled")
        check(re.fullmatch("[a-zA-Z0-9_][a-zA-Z0-9_-]{0,99}", job) and
              any(r["id"] == job and r["state"] == state for r in rows), "Revisa jobs.list")
        run(["hermes", "cron", op.split(".")[1], job], b.state)
        check(any(r["id"] == job and r["state"] == wanted for r in jobs()), "Cambio no confirmado")
        return wanted
    if op == "board.create":
        title = p["title"]
        check(len(title) <= 180 and "\n" not in title)
        task = json.loads(run(["hermes", "kanban", "--board", "default", "create", "--triage",
                               "--idempotency-key", "oc-"+digest(b.key+title), "--json", "--", title], b.state))
        check(task["status"] == "triage" and not task.get("assignee"), "Revisar board.list")
        return {"id": task["id"], "status": task["status"]}
    if op in ("gateway.start", "gateway.stop"):
        status = gateway()
        if op == "gateway.stop":
            check(status["gateway"] == "running" and status["active"] == 0 and not status["busy"],
                  "Gateway ocupado, compartido o inactivo")
            run(["hermes", "gateway", "stop"], b.state)
            check(gateway()["gateway"] == "offline", "Parada no confirmada")
        else:
            if status["gateway"] == "running":
                return status
            check(status["gateway"] == "offline", "Gateway en transición")
            report = json.loads(run(["hermes", "gateway", "ensure", "--timeout", "18", "--json"],
                                    b.state, accepted=(0, 5)))
            status = gateway()
            if report["state"] != "ready" or status["gateway"] != "running":
                return {**status, "ready": False, "note": "Inicio sin confirmar; revisa gateway.status"}
            return {**status, "ready": True}
        return gateway()
    return records(b, op, p, offset)


def project(b, op, p, offset):
    name = p.get("name", "")
    if op == "settings.set":
        check(name in ("recall", "learning", "remember", "semantic") and p["value"] in ("on", "off"))
        value = p["value"] == "on"
        if b.cfg[name] != value:
            b.call("toggle", name=name)
        return {name: b.cfg[name]}
    if op in ("skills.hide", "skills.show"):
        check(b.call("skills", name=name), "No instalada")
        if (name in b.cfg["hidden"]) != (op == "skills.hide"):
            b.call("visibility", name=name)
        return {name: name not in b.cfg["hidden"]}
    items = b.skills(optional=True)
    installed = b.skills()
    if op == "skills.files":
        check(name not in b.cfg["hidden"] and name in (installed.keys() | items.keys()), "No disponible")
        base = (installed.get(name) or items[name])[1].parent
        paths = sorted(str(f.relative_to(base)) for f in base.rglob("*")
                       if f.is_file() and f.resolve() == f and f.name != "SKILL.md"
                       and not any(s.startswith((".", "__")) for s in f.relative_to(base).parts))
        return {"base": str(base), "files": paths[offset:offset+4]}
    excluded = set(installed) | set(b.docs("skill")) | set(b.cfg["hidden"])
    if op == "skills.read":
        check(name in items and name not in excluded, "No disponible en el catálogo opcional")
        return chunk(skill_text(items[name][1].read_text()), offset)
    q = p.get("q", "").casefold()
    return [{"name": k, "description": excerpt(items[k][0])} for k in sorted(items.keys()-excluded)
            if q in (k+" "+items[k][0]).casefold()][offset:offset+4]


def _dispatch(b, op, params):
    check(isinstance(params, dict))
    check(op == "help" or op in OPS, "Usa help para consultar operaciones")
    signature = ("q?" if op == "help" else OPS[op]).split()
    check(set(params) <= {k.rstrip("?") for k in signature} and
          all(k in params for k in signature if not k.endswith("?")), "Firma incorrecta. Consulta help.")
    p = {k: clean(v, 4000 if k == "body" else 512) for k, v in params.items()}
    if op.startswith("team."):
        # The controller checks the exact mode and advisor before reserving a
        # job. Never reinterpret the approved model, board or task identifier.
        check(all(v == params[k] for k, v in p.items() if k != "body"),
              "Usa parámetros de equipo sin espacios iniciales ni finales")
    check(re.fullmatch(r"\d{1,7}", p.get("offset", "0")))
    offset = int(p.get("offset", 0))
    if op == "help":
        return help_for(p.get("q", ""))
    if op == "maintenance.review":
        from intelligence import review
        return review(b, offset)
    if op in ("gateway.inbox", "gateway.reply", "gateway.clear"):
        from relay import mailbox
        return mailbox(b, op, p)
    if op.startswith("team."):
        from intelligence import team
        return team(b, op, p, offset)
    if op.startswith(("settings.", "skills.")):
        return project(b, op, p, offset)
    if op in ("letta.backup", "letta.export"):
        return letta(b, op, p, offset)
    # A network call or another CLI must never stall recall/edits for this project.
    b.lock.close()
    try:
        if op.startswith("letta."):
            return letta(b, op, p, offset)
        if op.startswith(("hermes.", "gateway.", "board.", "jobs.")):
            return hermes(b, op, p, offset)
        from workspace import dispatch as google
        return google(op, p, offset)
    except subprocess.TimeoutExpired:
        raise ValueError("Tiempo agotado; comprueba el estado antes de repetir") from None
    except (sqlite3.Error, json.JSONDecodeError, KeyError):
        raise ValueError("Respuesta incompatible. Verifica el estado antes de repetir") from None


def dispatch(b, op, params):
    result = _dispatch(b, op, params)
    encoded = json.dumps(result, ensure_ascii=False)
    check(len(encoded) <= 3500 and not SECRET.search(encoded),
          "Resultado sensible o demasiado amplio. Acota la solicitud.")
    return result
