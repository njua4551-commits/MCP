"""Local advisory maintenance and a durable ledger for bounded OpenCode work."""
import json
import re
import secrets
import time
from itertools import combinations

from bridge import (
    HERMES,
    atomic,
    check,
    clean,
    digest,
    load,
    run,
    skill_body,
    valid_name,
    words,
)


def scan(b):
    # Do not modify either copy of a skill. An external Curator run can change
    # just one of them, in which case even an otherwise valid merge is unsafe.
    issues = []
    counts = {}
    vectors = load(b.state / "vectors.json", {}) if b.cfg["semantic"] else {}
    for kind, enabled in (("memory", b.cfg["remember"]), ("skill", b.cfg["learning"])):
        docs = b.docs(kind) if enabled else {}
        if kind == "skill":
            docs = {k: v for k, v in docs.items() if k not in b.cfg["hidden"]}
        counts[kind] = len(docs)
        # Bound the quadratic portion independently of the size of the project store.
        keys = sorted(docs, key=lambda k: b.file(kind, k).stat().st_mtime_ns, reverse=True)[:192]
        items = {}
        for key in keys:
            text = docs[key]
            if kind == "skill":
                path = HERMES / "skills/opencode" / f"oc-{b.key}-{key}" / "SKILL.md"
                if (path.resolve() != path or not path.is_file() or path.stat().st_size > 36000
                        or path.read_text().strip() != text):
                    issues.append({"kind": kind, "name": key, "reason": "external-change"})
                    continue
                text = skill_body(text)
                if len(text.splitlines()) < 2:
                    issues.append({"kind": kind, "name": key, "reason": "missing-steps"})
            items[key] = (text, words(text), vectors.get(digest(text)))
        for a, c in combinations(items, 2):
            x, wx, vx = items[a]
            y, wy, vy = items[c]
            common = len(wx & wy)
            same = x == y
            if not same and common < 2:
                continue
            score = common / max(1, len(wx | wy))
            if vx and vy and score >= 0.25:
                score = max(score, sum(i*j for i, j in zip(vx, vy)))
            if same or score >= 0.84:
                reason = "duplicate" if same else "similar"
                if not same and re.findall(r"\b(?:\d+|no|nunca|sin)\b", x.lower()) != re.findall(
                        r"\b(?:\d+|no|nunca|sin)\b", y.lower()):
                    reason = "compare-values"
                issues.append({"kind": kind, "name": a, "other": c, "reason": reason})
            if len(issues) >= 200:
                break
    report = dict(counts=counts, recentLimit=192, issues=issues[:200], truncated=len(issues) >= 200)
    atomic(b.state / "review.json", json.dumps(report))
    return report


def review(b, offset):
    report = scan(b)
    issues = report.pop("issues")
    return {**report, "found": len(issues), "items": issues[offset:offset+4]}


ROLES = {"solo": ["respuesta"], "review": ["propuesta", "crítica", "síntesis"],
         "moa": ["referencia", "síntesis"]}


def job_file(b, name):
    check(valid_name(name), "Nombre: a-z, 0-9 y guiones, máximo 37")
    path = b.state / "team" / (name + ".json")
    check(path.resolve() == path)
    return path


def read_job(path):
    job = load(path, None)
    check(job, "Trabajo inexistente")
    if job["state"] == "running" and time.time() >= job["deadline"]:
        job["state"] = "expired"
        atomic(path, json.dumps(job))
    return job


def summary(job):
    fields = ("name", "state", "mode", "models", "roles", "cards", "started", "failure")
    return {k: job[k] for k in fields if k in job} | {"completed": len(job["results"])}


def team(b, op, p, offset):
    if op == "team.list":
        files = sorted((b.state / "team").glob("*.json"), key=lambda f: f.stat().st_mtime, reverse=True)
        return [summary(read_job(job_file(b, f.stem))) for f in files[offset:offset+4]]
    path = job_file(b, p["name"])
    if op == "team.start":
        mode = p.get("mode", "solo")
        check(mode in ROLES and all(p.get(k, "off") in ("on", "off") for k in ("board", "wait")))
        check(("advisor" in p) == (mode == "moa"), "advisor solo para moa")
        fingerprint = digest(json.dumps({k: v for k, v in p.items() if k != "wait"}, sort_keys=True))
        if path.exists():
            job = read_job(path)
            check(job["fingerprint"] == fingerprint, "Nombre ocupado. Revisa team.read")
            return summary(job)
        for f in path.parent.glob("*.json"):
            check(read_job(job_file(b, f.stem))["state"] != "running", "Ya hay un trabajo activo en el proyecto")
        now = int(time.time())
        job = dict(name=p["name"], mode=mode, roles=ROLES[mode], models=[], started=now,
                   state="running", deadline=now+600, results=[], cards=[], fingerprint=fingerprint,
                   board=p.get("board") == "on", nonce=secrets.token_hex(16))
        atomic(path, json.dumps(job))
        # The nonce goes only to the local controller and is never sent to a model.
        return {**summary(job), "nonce": job["nonce"]}
    job = read_job(path)
    if op == "team.cancel":
        if job["state"] == "running":
            job["state"] = "cancelled"
            atomic(path, json.dumps(job))
        return summary(job)
    if op == "team.forget":
        check(job["state"] != "running", "Cancela primero")
        path.unlink()
        return "Resultado local eliminado; no elimina tarjetas de Hermes"
    check(op == "team.read")
    role = p.get("role", job["roles"][-1])
    check(role in job["roles"])
    index = job["roles"].index(role)
    if index >= len(job["results"]):
        return summary(job)
    text = job["results"][index]
    return {**summary(job), "role": role, "text": text[offset:offset+1600],
            "next": str(offset+1600) if len(text) > offset+1600 else None}


def card(b, job, index, finish):
    # Blocked cards cannot be picked up by a second dispatcher, even with a
    # default assignee. No prompts, results or agent credentials go to Hermes.
    board = "oc-" + b.key
    root = HERMES / "kanban/boards" / board
    check(root.resolve() == root)
    args = ["hermes", "kanban", "--board", board]
    if not (root / "kanban.db").is_file():
        check(not index and not finish)
        run(["hermes", "kanban", "boards", "create", board], b.state)
    key = "oc-" + digest(job["nonce"] + str(index))
    title = f"{job['name']} · {job['roles'][index]} · {key[:15]}"
    if not finish:
        parents = ["--parent", job["cards"][-1]] if index else []
        row = json.loads(run([*args, "create", "--initial-status", "blocked", *parents,
                              "--idempotency-key", key, "--json", "--", title], b.state))
        check(row["status"] == "blocked" and not row["assignee"] and re.fullmatch("t_[a-f0-9]+", row["id"]))
        return row["id"]
    task = job["cards"][index]
    info = json.loads(run([*args, "show", "--json", task], b.state))
    row = info["task"]
    check(row["status"] == "blocked" and not row["assignee"] and row["title"] == title
          and info["parents"] == (job["cards"][index-1:index] if index else []),
          "La tarjeta cambió fuera del puente")
    run([*args, "complete", task, "--result", "OpenCode: respuesta recibida"], b.state)
    check(json.loads(run([*args, "show", "--json", task], b.state))["task"]["status"] == "done")


def advance(b, name, p):
    """Controller only. No chat tool accepts these verbs or the per-run nonce."""
    path = job_file(b, name)
    job = read_job(path)
    check(job["nonce"] == p["nonce"] and job["state"] == "running", "Trabajo no activo")
    index = len(job["results"])
    event = p["event"]
    if event == "fail":
        stage = p.get("stage", "unknown")
        check(stage in ("begin", "generation", "finish", "unknown"))
        job["failure"] = stage
        job["state"] = "failed"
    else:
        check(p["role"] == job["roles"][index])
        if event == "begin":
            check(len(job["models"]) == index)
            job["models"].append(clean(p["model"], 128))
        else:
            check(event == "finish" and len(job["models"]) == index+1)
            job["results"].append(clean(p["text"], 12000))
            if index+1 == len(job["roles"]):
                job["state"] = "done"
        if job["board"]:
            # Never hold the memory lock during Hermes startup. A cancelled
            # or superseded run must not overwrite a newer ledger.
            b.lock.close()
            task = card(b, job, index, event == "finish")
            fresh = type(b)(b.directory)
            try:
                old = read_job(path)
                check(old["nonce"] == job["nonce"] and old["state"] == "running"
                      and len(old["results"]) == index and len(old["models"]) == index+(event == "finish"))
                if task:
                    job["cards"].append(task)
                atomic(path, json.dumps(job))
            finally:
                fresh.lock.close()
            return summary(job)
    atomic(path, json.dumps(job))
    return summary(job)
