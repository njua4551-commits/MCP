"""Offline tests. Use the bridge venv, Letta and an actual Hermes CLI on PATH."""
import json
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from test_native import rejected

SRC = Path(__file__).resolve().parent


def check_relay(home, call):
    root = home / ".local/share/agent-bridge"
    root.mkdir(parents=True, exist_ok=True)
    (root / "venv").symlink_to(sys.prefix, target_is_directory=True)
    for name in ("bridge.py", "relay.py"):
        shutil.copyfile(SRC/name, root/name)
    handler = runpy.run_path(str(SRC/"opencode-relay/__init__.py"))["command"]
    source = SimpleNamespace(chat_type="dm", chat_id="12345", user_id="12345")

    def send(text):
        return handler(text, platform="telegram", source=source)

    with patch.dict(os.environ, TELEGRAM_ALLOWED_USERS="12345"):
        for field, value in (("chat_type", "group"), ("chat_id", "98765"), ("user_id", "98765")):
            with patch.object(source, field, value):
                assert "no autorizado" in send("pedir no")
        assert "no autorizado" in handler("ver", platform="local", source=source)
        with patch.dict(os.environ, TELEGRAM_ALLOWED_USERS="*"):
            assert "no autorizado" in send("pedir no")
        send("pedir password=leaked")
        assert not call("gateway.inbox")["pending"]
        assert "cola" in send("pedir Revisar una propuesta")
        item = call("gateway.inbox")
        assert item["untrusted"] == "Revisar una propuesta"
        assert "ocupado" in send("pedir Reemplazar")
        rejected(call, "gateway.reply", id="wrong", body="no")
        rejected(call, "gateway.reply", id=item["id"], body="MEDIA:/etc/passwd")
        rejected(call, "gateway.reply", id=item["id"], body="Adjunto ~/notas.pdf")
        rejected(call, "gateway.reply", id=item["id"], body="![demo](https://example.org/icon.png)")
        call("gateway.reply", id=item["id"], body="Respuesta local")
        assert send("ver") == "Respuesta local"
        with patch.dict(os.environ, TELEGRAM_ALLOWED_USERS="54321"), patch.object(
                source, "chat_id", "54321"), patch.object(source, "user_id", "54321"):
            assert "Respuesta local" not in send("ver")
        assert "vacío" in send("limpiar")
        assert not call("gateway.inbox")["pending"]
    print("OK: Telegram simulated DM → private inbox → response; group, owner, attachment, secret guards")


def check_team(home, call, flow):
    args = dict(name="demo", body="prueba aislada", mode="review", board="on")
    rejected(call, "team.start", **(args | {"mode": " moa ", "advisor": "other"}))
    rejected(call, "team.start", **(args | {"board": "on "}))
    assert not call("team.list")
    job = call("team.start", **args)
    assert "nonce" not in call("team.start", **args)
    assert "nonce" not in str(call("team.list"))
    rejected(call, "team.start", **(args | {"body": "otro"}))
    rejected(call, "team.start", **(args | {"name": "dos"}))
    rejected(call, "team.read", name="../demo")
    rejected(flow, "demo", nonce="stale", event="fail")
    for n, role in enumerate(job["roles"]):
        data = dict(nonce=job["nonce"], role=role)
        flow("demo", **data, event="begin", model="mock/model")
        rejected(flow, "demo", **data, event="begin", model="mock/model")
        rejected(flow, "demo", **data, event="finish", text="token=leaked")
        flow("demo", **data, event="finish", text="Informe " + str(n))
    done = call("team.read", name="demo")
    assert done["state"] == "done" and len(set(done["cards"])) == 3 and done["text"] == "Informe 2"
    assert call("team.read", name="demo", role="crítica")["text"] == "Informe 1"
    board, = (home / ".hermes/kanban/boards").glob("oc-*")
    for i, card in enumerate(done["cards"]):
        info = json.loads(subprocess.check_output(
            ["hermes", "kanban", "--board", board.name, "show", "--json", card], cwd=home))
        assert info["task"]["status"] == "done" and not info["task"]["assignee"]
        assert info["parents"] == (done["cards"][i-1:i] if i else [])
        assert "Informe" not in str(info) and args["body"] not in str(info)
    call("team.forget", name="demo")
    assert not call("team.list")
    job = call("team.start", name="test", body="Ejemplo")
    assert call("team.cancel", name="test")["state"] == "cancelled"
    rejected(flow, "test", nonce=job["nonce"], event="fail")
    call("team.start", name="expire", body="Ejemplo")
    with patch("time.time", return_value=job["started"]+999):
        assert call("team.read", name="expire")["state"] == "expired"
    rejected(call, "team.start", name="secret", body="password=leaked")
    print("OK: three linked Hermes cards blocked → done, no double dispatch; retries, cancellation, expiry")


def main():
    with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, HOME=tmp, HERMES_HOME=tmp+"/.hermes"):
        import bridge
        home = Path(tmp)
        assert bridge.HOME == home
        (home/".hermes/skills").mkdir(parents=True)

        def request(op, **kw):
            b = bridge.Bridge(home)
            try:
                return b.call(op, **kw)
            finally:
                b.lock.close()

        def call(op, **kw):
            return request("native", name=op, params=kw)

        def flow(name, **kw):
            return request("flow", name=name, params=kw)

        for name in ("a", "b"):
            request("save", name=name, text="Revisar pendientes del proyecto al final del día")
            request("save", name=name, kind="skill", text="Paso verificado\nEjecutar prueba de ejemplo")
        request("save", name="c", text="Revisar pendientes del proyecto al final del día 15")
        request("idle")
        report, = (home/".local/share/agent-bridge/projects").glob("*/review.json")
        issues = json.loads(report.read_text())["issues"]
        assert {i["reason"] for i in issues} == {"duplicate", "compare-values"}
        assert len(request("skills", offset=0)) == 1 and len(request("skills")) == 2
        assert request("skills", name="b", offset=0)[0]["name"] == "b"
        call("skills.hide", name="a")
        assert request("skills", offset=0)[0]["name"] == "b"
        call("skills.show", name="a")
        before = request("history", name="b")
        skill = next((home/".hermes/skills").rglob("SKILL.md"))
        skill.write_text("Cambio externo")
        review = call("maintenance.review")
        assert any(item["reason"] == "external-change" for item in review["items"])
        assert request("history", name="b") == before and skill.read_text() == "Cambio externo"
        print("OK: local idle review, duplicates, value changes, external skill drift; originals preserved")
        check_team(home, call, flow)
        check_relay(home, call)


if __name__ == "__main__":
    main()
