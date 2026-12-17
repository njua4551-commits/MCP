"""Single-slot mailbox for the optional Hermes /oc command. No automatic prompts."""
import json
import re
import secrets
import time

from bridge import HOME, atomic, check, clean, load, run


def pending(b):
    check(b.directory == HOME.resolve(), "Abre OpenCode en HOME para el buzón")
    path = b.state / "gateway-request.json"
    check(path.resolve() == path)
    item = load(path, {})
    if item and time.time() >= item["expires"]:
        path.unlink()
        item = {}
    return path, item


def plain(text):
    text = clean(text, 1000)
    # Gateway can promote bare file paths, image links and media tags into
    # attachments. Keep this mailbox strictly plain text.
    check(not re.search(r"MEDIA\s*:|\[\[|!\[|[/\\<]", text, re.I),
          "Buzón: solo texto, sin rutas, URLs ni adjuntos")
    return text


def incoming(b, sender, text):
    check(re.fullmatch(r"[0-9a-f]{64}", sender))
    path, item = pending(b)
    check(not item or secrets.compare_digest(item["owner"], sender))
    arg = text.strip()
    if arg == "estado":
        b.lock.close()
        info = json.loads(run(["opencode", "api", "get", "/api/info"], b.state))
        check(info["version"].startswith("2."))
        return "OpenCode V2 disponible. " + ("Respuesta lista." if item.get("reply") else
                                            "Solicitud pendiente." if item else "Buzón vacío.")
    if arg == "ver":
        if not item:
            return "Buzón vacío."
        return plain(item["reply"]) if "reply" in item else "Pendiente de revisión en OpenCode."
    if arg == "limpiar":
        path.unlink(missing_ok=True)
        return "Buzón vacío."
    if arg.startswith("pedir "):
        body = plain(arg[6:])
        if not item:
            item = dict(id=secrets.token_hex(8), owner=sender, body=body, expires=int(time.time())+86400)
            atomic(path, json.dumps(item))
        if item.get("body") != body:
            return "Buzón ocupado. Consulta /oc ver antes de usar /oc limpiar."
        return "En cola para revisión local. Consulta /oc ver."
    return "/oc estado | /oc pedir texto | /oc ver | /oc limpiar"


def mailbox(b, op, p):
    path, item = pending(b)
    if op == "gateway.inbox":
        if not item:
            return {"pending": False}
        return {"id": item["id"], "pending": "reply" not in item, "untrusted": item.get("body")}
    check(item and item["id"] == p["id"], "Consulta gateway.inbox")
    if op == "gateway.clear":
        path.unlink()
        return "Buzón vacío"
    check(op == "gateway.reply" and "reply" not in item)
    item["reply"] = plain(p["body"])
    del item["body"]
    atomic(path, json.dumps(item))
    return "Respuesta disponible para /oc ver; entrega sin confirmar"
