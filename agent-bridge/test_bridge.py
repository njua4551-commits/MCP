"""Integration smoke test. Run with the private bridge Python and Letta on PATH."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def main():
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        (home / ".hermes/skills").mkdir(parents=True)
        store = home / ".local/share/agent-bridge"
        store.mkdir(parents=True)
        (store / "model").symlink_to(Path.home() / ".local/share/agent-bridge/model")
        env = {"HOME": tmp, "PATH": os.environ["PATH"], "LANG": "C.UTF-8"}

        def request(op, directory=tmp, **args):
            data = json.dumps(dict(op=op, directory=directory, **args))
            return json.loads(subprocess.check_output(
                [sys.executable, "-I", Path(__file__).with_name("bridge.py").resolve()],
                cwd=home, env=env, input=data, text=True))

        def call(op, directory=tmp, error=False, **args):
            reply = request(op, directory, **args)
            assert ("error" in reply) == error, reply
            return reply.get("result")

        call("save", name="../escape", text="fuera", error=True)
        call("save", name="clave", text="password=123456", error=True)
        call("save", name="clave", text='{"password": "dummy"}', error=True)
        call("save", kind="skill", name="vacia", text="# Título", error=True)
        assert not call("status")["initialized"]
        print("OK: invalid inputs and quoted credentials rejected before agent creation")

        config = home / ".hermes/config.yaml"
        builtin = home / ".hermes/skills/builtin/SKILL.md"
        builtin.parent.mkdir()
        builtin.write_text("---\nname: builtin\ndescription: Demo\n---\nTexto")
        config.write_text("skills:\n")
        assert call("status")["skills"] == 1
        config.write_text("skills:\n  platform_disabled:\n    cli: builtin\n")
        assert not call("skills")
        call("view", name="builtin", error=True)
        config.write_text("skills: [")
        assert not call("status")["hermes"]
        config.unlink()
        builtin.unlink()
        print("OK: empty, disabled and malformed Hermes settings")

        fake = home / "hermes"
        fake.write_text('#!/bin/sh\ntouch "$HOME/invoked"\ncat "$HOME/reply"\n')
        fake.chmod(0o700)
        env["PATH"] = f"{home}:{env['PATH']}"
        call("send", name="telegram", text="Reporte MEDIA:/tmp/dummy", error=True)
        assert not (home / "invoked").exists()
        for result in ({"success": True, "skipped": True}, {"error": "demo"}, {"success": True}):
            (home / "reply").write_text(json.dumps(result))
            call("send", name="telegram", text="Hola", error=result != {"success": True})
        print("OK: attachments blocked, skipped and failed sends distinguished (mock Hermes)")
        note = "El automóvil está aparcado en el garaje subterráneo."
        rev = call("save", name="coche", text=note)["revision"]
        call("save", name="duplicado", text=note)
        call("idle")
        assert next(store.glob("projects/*/groups.json")).is_file()
        result = call("recall", text="¿Dónde estacioné mi vehículo?")["notes"]
        assert len(result) == 1 and result[0]["text"] == note
        assert not call("search", directory=str(store))
        print("OK: isolation, secret filter, idle dedup, semantic recall", result[0]["score"])

        (store / "model").unlink()
        (store / "model").mkdir()
        (store / "model/model_quantized.onnx").write_bytes(b"incomplete")
        assert not call("status")["model"]
        assert call("recall", text="garaje")["notes"]
        print("OK: missing tokenizer reported, lexical retrieval still available")
        before = call("recall", text="automóvil")
        call("toggle", name="recall")
        after = call("recall", text="automóvil")
        assert not after["notes"] and before["generation"] != after["generation"]
        call("delete", name="coche")
        call("restore", name="coche", revision=rev)
        assert call("search", text="coche")[0]["name"] == "coche"
        call("restore", name="duplicado", revision=rev, error=True)
        version = next(row["version"] for row in call("search") if row["name"] == "coche")
        with ThreadPoolExecutor(max_workers=2) as pool:
            replies = list(pool.map(lambda text: request("save", name="coche", expected=version,
                                                        text=text), ("cambio A", "cambio B")))
        assert sum("result" in row for row in replies) == 1, replies
        assert any("Otra sesión" in row.get("error", "") for row in replies)
        call("delete", name="coche", expected=version, error=True)
        call("save", name="coche", expected="", text="duplicado", error=True)
        assert next(row["text"] for row in call("search") if row["name"] == "coche") in ("cambio A", "cambio B")
        print("OK: simultaneous edits: 1 commit, 1 conflict; stale deletion and duplicate creation blocked")
        skill = "Verificar --- local\nPaso 1"
        skill_rev = call("save", kind="skill", name="prueba", text=skill)["revision"]
        assert call("view", name="prueba") == skill
        call("save", kind="skill", name="prueba", text="Verificar\nPaso 2")
        assert "Paso 2" in next((home / ".hermes/skills").rglob("SKILL.md")).read_text()
        call("restore", kind="skill", name="prueba", revision=skill_rev)
        assert call("view", name="prueba") == skill
        call("visibility", name="prueba")
        call("view", name="prueba", error=True)
        assert call("skills", name="prueba")[0]["hidden"]
        assert not call("skills", name="prueba", offset=0)
        call("toggle", name="learning")
        call("save", kind="skill", name="prueba", text="Verificar\nPaso 3", error=True)
        print("OK: disable recall, restore, update skill, hide skill, pause learning")
        for i in range(6):
            call("save", name=f"mesa-{i}", text=f"QR de la mesa {i}")
        first = call("search", text="qr", offset=0)
        second = call("search", text="qr", offset=4)
        assert len(first) == 4 and len(second) == 2
        assert first + second == call("search", text="qr")
        assert call("search", name=second[1]["name"], offset=0) == [second[1]]
        assert not call("search", name="inexistente", offset=0)
        call("search", offset=-1, error=True)
        print("OK: complete panel, hidden skills, paged chat, exact name and version")
        agent = next(store.glob("projects/*/agent")).read_text()
        status = subprocess.check_output(
            ["letta", "--backend", "local", "memory", "status", "--agent", agent],
            cwd=home, env=env, text=True)
        assert json.loads(status)["dirty"] is False
        print("OK: Letta MemFS clean")


if __name__ == "__main__":
    main()
