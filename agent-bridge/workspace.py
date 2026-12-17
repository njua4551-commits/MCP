"""Hermes Google OAuth or its Gmail channel. No second credential store."""
import base64
import fcntl
import imaplib
import json
import re
import smtplib
import ssl
from datetime import UTC, datetime
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import parseaddr
from urllib.parse import quote

from bridge import HERMES, atomic, load
from native import chunk, excerpt

TOKEN = HERMES / "google_token.json"
GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
API = "https://www.googleapis.com"


class Problem(ValueError):
    """Only fixed diagnostics may cross into the conversation."""


def require(ok, error="Dato o respuesta no válidos"):
    if not ok:
        raise Problem(error)


def address(value):
    require(re.fullmatch(r"[a-zA-Z0-9._%+-]{1,64}@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,63}", value)
            and len(value) <= 254, "Indica una sola dirección de correo")
    return value


def channel():
    from dotenv import dotenv_values
    path = HERMES / ".env"
    if not path.is_file() or path.resolve() != path:
        return None
    env = dotenv_values(path, interpolate=False)
    if (env.get("EMAIL_IMAP_HOST") != "imap.gmail.com" or
            env.get("EMAIL_SMTP_HOST") != "smtp.gmail.com" or
            env.get("EMAIL_IMAP_PORT", "993") != "993" or
            env.get("EMAIL_SMTP_PORT", "587") not in ("465", "587") or
            not env.get("EMAIL_ADDRESS") or not env.get("EMAIL_PASSWORD")):
        return None
    return env


def available():
    configured = bool(channel())
    return {"gmailGatewayConfig": configured, "googleOAuthFile": TOKEN.is_file(),
            "priority": "OAuth" if TOKEN.is_file() else "Gateway" if configured else None, "verifiedLogin": False}


def authorize():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    require(TOKEN.resolve() == TOKEN and TOKEN.is_file(), "Falta OAuth de Google Workspace en Hermes")
    # Serialize refresh with other bridge calls. Preserve unrelated fields of the Hermes file.
    with (HERMES / ".opencode-oauth.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        raw = load(TOKEN, {})
        creds = Credentials.from_authorized_user_info(raw)
        if not creds.valid:
            creds.refresh(Request())
            require(creds.valid and load(TOKEN, {}) == raw, "OAuth cambió; revisa la conexión")
            refreshed = json.loads(creds.to_json())
            atomic(TOKEN, json.dumps({**raw, **refreshed}))
        return creds.token


def request(token, url, params=None, data=None):
    import requests
    # URLs are built exclusively below. Never follow a redirect or repeat a mutation.
    with requests.Session() as session:
        session.trust_env = False
        response = session.request("GET" if data is None else "POST", url,
                                   headers={"Authorization": "Bearer "+token},
                                   params=params, json=data, timeout=(4, 10), allow_redirects=False)
        require(200 <= response.status_code < 300,
                f"Google HTTP {response.status_code}; comprueba permisos y estado antes de repetir")
        return response.json()


def unpack(value):
    return base64.urlsafe_b64decode(value+"="*(-len(value) % 4))


def parsed(raw):
    require(len(raw) <= 2_000_000, "Mensaje demasiado grande; consulta Gmail")
    return BytesParser(policy=policy.default).parsebytes(raw)


def summary(msg, uid):
    return {"id": uid, "from": excerpt(msg["From"]), "subject": excerpt(msg["Subject"]),
            "date": excerpt(msg["Date"], 60)}


def display(msg, uid, offset):
    part = msg.get_body(preferencelist=("plain", "html"))
    require(part and not part.get_filename(), "Sin texto legible")
    text = part.get_content()
    if part.get_content_type() == "text/html":
        from html.parser import HTMLParser
        parts = []
        parser = HTMLParser()
        parser.handle_data = parts.append
        parser.feed(text)
        text = " ".join(parts)
    return {**summary(msg, uid), **chunk(text, offset)}


def compose(p, original=None):
    msg = EmailMessage()
    msg["To"] = address(p["to"])
    if original is not None:
        sender = parseaddr(str(original["From"]))[1]
        target = parseaddr(str(original["Reply-To"] or original["From"]))[1]
        require(sender and sender.casefold() == target.casefold() == p["to"].casefold(),
                "El remitente o Reply-To no coincide. Revisa el destinatario.")
        ref = str(original["Message-ID"] or "")
        require(re.fullmatch(r"<[^<>\s]+>", ref), "Falta Message-ID válido")
        msg["In-Reply-To"] = msg["References"] = ref
        subject = str(original["Subject"] or "")
        if not subject.lower().startswith("re:"):
            subject = "Re: "+subject
    else:
        subject = p["subject"]
    require(not re.search(r"[\r\n]", subject) and len(subject) <= 300, "Asunto no válido")
    msg["Subject"] = subject
    msg.set_content(p["body"])
    return msg


def inbox(env, p, offset):
    with imaplib.IMAP4_SSL("imap.gmail.com", 993, ssl_context=ssl.create_default_context(),
                          timeout=8) as box:
        box.login(address(env["EMAIL_ADDRESS"]), env["EMAIL_PASSWORD"])
        require(box.select("INBOX", readonly=True)[0] == "OK")
        validity = box.response("UIDVALIDITY")[1][0].decode("ascii")
        require(validity.isdigit())

        def fetch(uid, headers):
            field = "HEADER.FIELDS (FROM DATE SUBJECT)" if headers else ""
            ok, rows = box.uid("FETCH", uid, f"(BODY.PEEK[{field}]<0.2000001>)")
            require(ok == "OK" and rows and isinstance(rows[0], tuple), "Mensaje no disponible")
            return parsed(rows[0][1])

        if "id" in p:
            parts = p["id"].split(":")
            require(len(parts) == 2 and parts[0] == validity and re.fullmatch("[0-9]+", parts[1]),
                    "Identificador caducado; busca de nuevo")
            return fetch(parts[1], False)
        q = p.get("q", "in:inbox")
        require(not re.search(r"[\r\n]", q))
        box.literal = q.encode("utf-8")
        ok, result = box.uid("SEARCH", "CHARSET", "UTF-8", "X-GM-RAW")
        require(ok == "OK")
        ids = result[0].decode("ascii").split()[::-1]
        page = p.get("page", "0")
        require(re.fullmatch(r"[0-9]{1,7}", page))
        pos = int(page)
        return {"items": [summary(fetch(i, True), validity+":"+i) for i in ids[pos:pos+4]],
                "next": str(pos+4) if len(ids) > pos+4 else None}


def imap_mail(op, p, offset):
    env = channel()
    require(env, "Falta conectar Gmail: OAuth de Hermes o Email en Gateway con IMAP/SMTP de Gmail")
    require(op != "gmail.draft", "Guardar borradores requiere OAuth; puedes redactar en el chat")
    if op == "gmail.search":
        return inbox(env, p, offset)
    original = inbox(env, p, offset) if "id" in p else None
    if op == "gmail.read":
        return display(original, p["id"], offset)
    msg = compose(p, original)
    msg["From"] = address(env["EMAIL_ADDRESS"])
    ctx = ssl.create_default_context()
    tls = env.get("EMAIL_SMTP_PORT") == "465"
    server = (smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=8, context=ctx) if tls
              else smtplib.SMTP("smtp.gmail.com", 587, timeout=8))
    with server:
        if not tls:
            server.starttls(context=ctx)
        server.login(env["EMAIL_ADDRESS"], env["EMAIL_PASSWORD"])
        require(not server.send_message(msg), "Servidor no confirmó el envío")
    return "Aceptado por SMTP"


def oauth_mail(token, op, p, offset):
    if op == "gmail.search":
        results = request(token, GMAIL+"/messages", paging(p, q=p.get("q", "in:inbox")))
        items = []
        for row in results.get("messages", [])[:4]:
            uid = identifier(row["id"])
            data = request(token, GMAIL+"/messages/"+uid, {"format": "metadata",
                                                            "metadataHeaders": ["From", "Subject", "Date"]})
            headers = {h["name"].lower(): excerpt(h["value"]) for h in data["payload"]["headers"]
                       if h["name"].lower() in ("from", "subject", "date")}
            items.append({"id": uid, **headers})
        return {"items": items, "next": results.get("nextPageToken")}
    message = {}
    original = None
    if "id" in p:
        uid = identifier(p["id"])
        data = request(token, GMAIL+"/messages/"+uid, {"format": "raw"})
        original = parsed(unpack(data["raw"]))
        if op == "gmail.read":
            return display(original, uid, offset)
        message["threadId"] = data["threadId"]
    msg = compose(p, original)
    message["raw"] = base64.urlsafe_b64encode(msg.as_bytes(policy=policy.SMTP)).decode()
    draft = op == "gmail.draft"
    result = request(token, GMAIL+("/drafts" if draft else "/messages/send"),
                     data={"message": message} if draft else message)
    require(result.get("id"), "Sin confirmación de Gmail; revisa antes de repetir")
    return {"id": result["id"], "status": "borrador" if draft else "aceptado por Gmail"}


def identifier(value):
    require(re.fullmatch("[a-zA-Z0-9_-]{1,200}", value), "Identificador no válido")
    return value


def paging(p, **kwargs):
    return {**kwargs, "maxResults": 4, "pageToken": p.get("page")}


def google(token, op, p, offset):
    if op.startswith("gmail."):
        return oauth_mail(token, op, p, offset)
    if op == "calendar.list":
        data = request(token, API+"/calendar/v3/calendars/primary/events",
                       paging(p, q=p.get("q"), timeMin=datetime.now(UTC).isoformat(),
                              singleEvents="true", orderBy="startTime"))
        return {"items": [{"title": excerpt(r.get("summary")), "start": r.get("start"),
                           "end": r.get("end")} for r in data.get("items", [])[:4]],
                "next": data.get("nextPageToken")}
    if op == "calendar.create":
        start, end = (datetime.fromisoformat(p[k]) for k in ("start", "end"))
        require(start.tzinfo and end.tzinfo and start < end, "Usa fechas con zona y fin posterior")
        data = request(token, API+"/calendar/v3/calendars/primary/events", data={
            "summary": p["title"], "start": {"dateTime": start.isoformat()},
            "end": {"dateTime": end.isoformat()}})
        require(data.get("id") and data.get("status") == "confirmed", "Evento no confirmado")
        return {"id": data["id"]}
    if op == "drive.search":
        q = p["q"].replace("\\", "\\\\").replace("'", "\\'")
        data = request(token, API+"/drive/v3/files", {"q": f"name contains '{q}' and trashed=false",
                       "pageSize": 4, "pageToken": p.get("page"), "fields": "nextPageToken,files(id,name,mimeType)"})
        return {"items": [{k: excerpt(r[k], 150) for k in ("id", "name", "mimeType")}
                          for r in data.get("files", [])[:4]], "next": data.get("nextPageToken")}
    if op == "contacts.search":
        url = "https://people.googleapis.com/v1/people:searchContacts"
        request(token, url, {"query": "", "readMask": "names", "pageSize": 1})
        data = request(token, url,
                       {"query": p["q"], "readMask": "names,emailAddresses", "pageSize": 4})
        return [{"name": excerpt(next(iter(r["person"].get("names", [])), {}).get("displayName")),
                 "email": excerpt(next(iter(r["person"].get("emailAddresses", [])), {}).get("value"))}
                for r in data.get("results", [])[:4]]
    docs = "https://docs.googleapis.com/v1/documents"
    sheets = "https://sheets.googleapis.com/v4/spreadsheets"
    if op == "docs.read":
        data = request(token, docs+"/"+identifier(p["id"]))
        return chunk("".join(e.get("textRun", {}).get("content", "") for block in data["body"]["content"]
                             for e in block.get("paragraph", {}).get("elements", [])), offset)
    if op == "docs.append":
        result = request(token, docs+"/"+identifier(p["id"])+":batchUpdate", data={
            "requests": [{"insertText": {"text": p["body"], "endOfSegmentLocation": {}}}]})
        require(result.get("documentId") == p["id"] and result.get("replies"), "Verifica el documento")
        return {"id": result["documentId"], "appended": True}
    if op in ("sheets.read", "sheets.append"):
        cells = re.fullmatch(r"[^!/\r\n]{1,90}!([A-Za-z]{1,3})([1-9]\d{0,6})(?::([A-Za-z]{1,3})([1-9]\d{0,6}))?", p["range"])
        require(cells, "Rango: Hoja1!A1:C4")
        def column(s):
            result = 0
            for ch in s.upper():
                result = result*26 + ord(ch)-64
            return result
        width = column(cells[3] or cells[1])-column(cells[1])+1
        if cells[3]:
            require(0 <= int(cells[4])-int(cells[2]) < 10 and
                    1 <= width <= 8, "Usa un rango menor")
        url = sheets+"/"+identifier(p["id"])+"/values/"+quote(p["range"], safe="")
        if op == "sheets.append":
            row = p["body"].split("\t")
            require(len(row) <= width and not re.search(r"[\n\r]", p["body"]), "Usa una fila dentro del rango")
            result = request(token, url+":append", {"valueInputOption": "RAW", "insertDataOption": "INSERT_ROWS"},
                             {"values": [row]})
            updates = result.get("updates", {})
            require(updates.get("updatedRows") == 1 and updates.get("updatedColumns") == len(row),
                    "Verifica la hoja antes de repetir")
            return {"range": updates["updatedRange"]}
        rows = request(token, url).get("values", [])
        require(len(rows) <= 10 and all(len(row) <= 8 for row in rows), "Usa un rango menor")
        return [[excerpt(v, 60) for v in row] for row in rows]
    if op == "docs.create":
        return {"id": request(token, docs, data={"title": p["title"]})["documentId"]}
    require(op == "sheets.create")
    return {"id": request(token, sheets, data={"properties": {"title": p["title"]}})["spreadsheetId"]}


def dispatch(op, p, offset):
    try:
        if op.startswith("gmail.") and not TOKEN.exists():
            return imap_mail(op, p, offset)
        return google(authorize(), op, p, offset)
    except Problem as error:
        raise ValueError(str(error)) from None
    except Exception:  # noqa: BLE001 - never propagate upstream text
        # Provider/IMAP errors can contain addresses, message bodies, URLs or tokens.
        raise ValueError("Sin confirmación. Revisa la cuenta y el estado antes de repetir") from None
