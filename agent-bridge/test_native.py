"""Real local Letta in a disposable HOME. No user account, Gateway or remote traffic."""
import base64
import json
import os
import re
import sqlite3
import tempfile
from pathlib import Path
from unittest.mock import patch


def rejected(callback, *args, **kwargs):
    try:
        callback(*args, **kwargs)
    except ValueError as error:
        assert "leaked" not in str(error)
        return
    raise AssertionError("Unexpected success")


def check_local(home, call):
    import bridge
    import native

    source = Path(__file__).with_name("index.ts").read_text()
    policies = re.findall(r"new Set\(\[(.*?)\]\)", source, re.S)
    ops = [re.findall(r'"([^"]+)"', rule) for rule in policies]
    flat = sum(ops, [])
    assert set(flat) == {*native.OPS, "help"} and len(flat) == len(set(flat))
    assert all(op.partition(".")[0] in native.GROUPS for op in flat if op != "help")
    assert not any(op.startswith(("gmail.", "hermes.", "board.", "jobs.")) for op in ops[0])
    assert "gmail.send" in ops[2] and "letta.export" in ops[2]
    assert "gmail.read id offset?" in call("help", q="correo")["ops"]
    rejected(call, "gateway.restart")
    rejected(call, "help", shell="abc")
    rejected(call, "gmail.send", to="a@example.org", subject="Demo", body="password=leaked")
    print(f"OK: {len(native.OPS)} operations match OpenCode policies and help; invalid calls blocked")

    hermes = home / ".hermes"
    for i in range(6):
        name = f"example-{i}"
        root = hermes / "hermes-agent/optional-skills" / name
        root.mkdir(parents=True)
        (root / "SKILL.md").write_text(
            f"---\nname: {name}\ndescription: Demo\n---\npassword=leaked\nPaso 1\n"+"x"*2200)
        (root / "manual").write_text("Demo")
    installed = hermes / "skills/example-0"
    installed.mkdir(parents=True)
    (installed / "SKILL.md").write_text("---\nname: example-0\ndescription: Demo\n---\nOriginal")
    assert len(call("skills.find")) == 4
    assert call("skills.find", offset="4")[0]["name"] == "example-5"
    text = call("skills.read", name="example-1")
    assert "leaked" not in text["text"] and "Paso 1" in text["text"] and text["next"] == "2000"
    assert call("skills.files", name="example-1")["files"] == ["manual"]
    assert not call("skills.hide", name="example-0")["example-0"]
    rejected(call, "skills.read", name="example-0")
    rejected(call, "skills.files", name="example-0")
    assert call("skills.show", name="example-0")["example-0"]
    for value in ("off", "off", "on"):
        assert call("settings.set", name="semantic", value=value)["semantic"] == (value == "on")
    print("OK: optional skills, deduplication, pagination, redaction, visibility and settings")

    with sqlite3.connect(hermes / "state.db") as db:
        db.executescript("""
            CREATE TABLE sessions(id, title, source, cwd, started_at, input_tokens, output_tokens,
                tool_call_count, message_count);
            CREATE TABLE messages(id,session_id,role,content,timestamp);
            INSERT INTO sessions VALUES(2,'Other','cli','/other',123,100,110,0,1);
            INSERT INTO messages VALUES(1,1,'user','Demo',123),(2,2,'user','Demo leaked',124),
                (3,1,'tool','Demo leaked',125),(4,1,'assistant','Demo password=leaked',126);
        """)
        db.execute("INSERT INTO sessions VALUES(1,'Test','cli',?,123,10,20,1,3)", (str(home),))
    db.close()
    assert call("hermes.usage")["input"] == 10
    assert len(call("hermes.sessions")) == 1
    hits = call("hermes.search", q="demo")
    assert len(hits) == 2 and "leaked" not in str(hits)
    assert not call("hermes.search", q="' OR 1=1 --")
    with patch("native.gateway", return_value={"gateway": "running", "active": 1}), \
            patch("native.run") as run:
        rejected(call, "gateway.stop")
        run.assert_not_called()
    with patch("native.gateway", side_effect=[{"gateway": "offline"}, {"gateway": "running"}]), \
            patch("native.run", return_value='{"state":"starting"}'):
        assert call("gateway.start")["ready"] is False
    print("OK: scoped history, no tool messages or credentials; Gateway busy and deadline guards")

    b = bridge.Bridge(home)
    try:
        revision = b.call("save", name="local", text="example", expected="")["revision"]
        version = b.call("search", name="local", offset=0)[0]["version"]
        b.call("delete", name="local", expected=version)
        b.call("restore", name="local", expected="", revision=revision)
        rejected(b.call, "restore", name="local", expected="", revision=revision)
    finally:
        b.lock.close()
    state = call("letta.status")
    assert not state["dirty"] and state["notes"] == 1 and state["coreTokens"] > 0
    assert "MEMORY.md" in call("letta.files")
    assert "text" in call("letta.read", name="MEMORY.md")
    rejected(call, "letta.read", name="../memory/MEMORY.md")
    rejected(call, "letta.read", name="opencode/memory/local.md")
    assert not call("letta.search", q="missing") and not call("letta.recent")
    assert call("letta.backup") in call("letta.backups")
    dest = Path(call("letta.export")["path"])
    assert dest.is_relative_to(home) and (dest / "opencode/memory/local.md").read_text().strip() == "example"
    assert not call("letta.diff")
    print("OK: real Letta MemFS, restore conflict, native files, messages, backup, export and clean Git")


def check_mail(home, call):
    import workspace as w

    message = (b"From: sender@example.org\r\nSubject: Demo\r\nMessage-ID: <1@example.org>\r\n"
               b"Content-Type: text/plain; charset=utf-8\r\n\r\nMensaje")
    target = {"to": "sender@example.org", "body": "Gracias"}
    new = {**target, "subject": "Test"}
    rejected(call, "gmail.search")
    (home / ".hermes/.env").write_text(
        "EMAIL_IMAP_HOST=imap.gmail.com\nEMAIL_SMTP_HOST=smtp.gmail.com\n"
        "EMAIL_ADDRESS=demo@example.org\nEMAIL_PASSWORD=leaked\n")
    assert call("hermes.config")["priority"] == "Gateway"
    with patch("imaplib.IMAP4_SSL") as imap, patch("smtplib.SMTP") as smtp:
        box = imap.return_value.__enter__.return_value
        box.select.return_value = ("OK", [])
        box.response.return_value = ("UIDVALIDITY", [b"13"])
        box.uid.side_effect = lambda cmd, *_: (("OK", [b"1 2 3 4 5"]) if cmd == "SEARCH"
                                               else ("OK", [(b"body", message)]))
        server = smtp.return_value
        server.send_message.return_value = {}
        results = call("gmail.search", q="número")
        assert results["next"] == "4" and results["items"][0]["id"] == "13:5"
        assert call("gmail.read", id="13:5")["text"] == "Mensaje"
        box.select.assert_called_with("INBOX", readonly=True)
        assert "BODY.PEEK" in box.uid.call_args.args[2]
        rejected(call, "gmail.read", id="14:5")
        rejected(call, "gmail.draft", **new)
        rejected(call, "gmail.reply", id="13:5", to="another@example.org", body="No")
        rejected(call, "gmail.send", **{**new, "subject": "Hi\nBcc: x@example.org"})
        server.send_message.assert_not_called()
        assert "SMTP" in call("gmail.reply", id="13:5", **target)
        server.starttls.assert_called_once()
        assert server.send_message.call_args.args[0]["In-Reply-To"] == "<1@example.org>"
        server.send_message.side_effect = OSError("leaked")
        rejected(call, "gmail.send", **new)
    print("OK: mocked Gmail IMAP/SMTP, read-only, UID, TLS, recipient, header and error checks")

    w.TOKEN.write_text(json.dumps({"token": "fake", "client_id": "test", "client_secret": "fake",
                                   "refresh_token": "fake", "expiry": "2099-12-01T00:00:00Z"}))
    assert call("hermes.config")["priority"] == "OAuth"
    with patch("requests.Session.request") as request:
        response = request.return_value
        response.status_code = 200
        raw = {"raw": base64.urlsafe_b64encode(message).decode(), "threadId": "123"}
        response.json.side_effect = [
            {"messages": [{"id": "m1"}]}, {"payload": {"headers": [{"name": "Subject", "value": "Demo"}]}},
            raw, raw, {"id": "m2"}, {"id": "d1"}, {"id": "m3"}]
        assert call("gmail.search")["items"][0]["subject"] == "Demo"
        assert call("gmail.read", id="m1")["text"] == "Mensaje"
        assert call("gmail.reply", id="m1", **target)["id"] == "m2"
        assert request.call_args.kwargs["json"]["threadId"] == "123"
        assert call("gmail.draft", **new)["status"] == "borrador"
        assert request.call_args.args[1].endswith("/drafts")
        assert call("gmail.send", **new)["id"] == "m3"
        assert request.call_args.kwargs["allow_redirects"] is False
        response.status_code = 302
        rejected(call, "gmail.send", **new)
        response.status_code = 200
        response.json.side_effect = [
            {"items": [{"summary": "Demo"}]}, {"status": "confirmed", "id": "event"},
            {"files": [{"id": "1", "name": "a", "mimeType": "text/plain"}]}, {}, {"results": []},
            {"documentId": "doc"}, {"body": {"content": []}}, {"documentId": "doc", "replies": [{}]},
            {"spreadsheetId": "sheet"}, {"values": [["a"]]},
            {"updates": {"updatedRows": 1, "updatedColumns": 2, "updatedRange": "Test!A1:B1"}}]
        assert call("calendar.list")["items"][0]["title"] == "Demo"
        assert call("calendar.create", title="Demo", start="2035-01-01T12:00Z", end="2035-01-01T13:00Z")
        assert call("drive.search", q="a")["items"][0]["id"] == "1"
        assert call("contacts.search", q="Demo") == []
        assert call("docs.create", title="Demo")["id"] == "doc"
        assert call("docs.read", id="doc")["text"] == ""
        assert call("docs.append", id="doc", body="Demo")["appended"]
        assert call("sheets.create", title="Demo")["id"] == "sheet"
        rejected(call, "sheets.read", id="sheet", range="Test!A1:B50")
        assert call("sheets.read", id="sheet", range="Test!A1:B1") == [["a"]]
        assert call("sheets.append", id="sheet", range="Test!A1:B1", body="a\t=1")["range"] == "Test!A1:B1"
        assert request.call_args.kwargs["params"]["valueInputOption"] == "RAW"
    print("OK: mocked OAuth Gmail, Calendar, Drive, Contacts, Docs and Sheets; no external sends")


def main():
    with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"HOME": tmp}), \
            patch("socket.socket.connect", side_effect=AssertionError("Unexpected network")):
        import bridge
        home = Path(tmp)
        assert bridge.HOME == home

        def call(op, **params):
            b = bridge.Bridge(home)
            try:
                return b.call("native", name=op, params=params)
            finally:
                b.lock.close()

        check_local(home, call)
        check_mail(home, call)


if __name__ == "__main__":
    main()
