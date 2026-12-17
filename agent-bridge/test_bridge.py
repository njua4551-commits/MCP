"""Integration smoke test. Run with the private bridge Python and Letta on PATH."""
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

        def call(op, directory=tmp, error=False, **args):
            data = json.dumps(dict(op=op, directory=directory, **args))
            reply = json.loads(subprocess.check_output(
                [sys.executable, "-I", Path(__file__).with_name("bridge.py").resolve()],
                cwd=home, env=env, input=data, text=True))
            assert ("error" in reply) == error, reply
            return reply.get("result")

        call("save", name="../escape", text="fuera", error=True)
        call("save", name="clave", text="password=123456", error=True)
        note = "El automóvil está aparcado en el garaje subterráneo."
        rev = call("save", name="coche", text=note)["revision"]
        call("save", name="duplicado", text=note)
        call("idle")
        assert next(store.glob("projects/*/groups.json")).is_file()
        result = call("recall", text="¿Dónde estacioné mi vehículo?")["notes"]
        assert len(result) == 1 and result[0]["text"] == note
        assert not call("search", directory=str(store))
        print("OK: isolation, secret filter, idle dedup, semantic recall", result[0]["score"])
        call("toggle", name="recall")
        assert not call("recall", text="automóvil")["notes"]
        call("delete", name="coche")
        call("restore", name="coche", revision=rev)
        assert call("search", text="coche")[0]["name"] == "coche"
        call("save", kind="skill", name="prueba", text="Verificar\nPaso 1")
        call("save", kind="skill", name="prueba", text="Verificar\nPaso 2")
        assert "Paso 2" in next((home / ".hermes/skills").rglob("SKILL.md")).read_text()
        call("visibility", name="prueba")
        call("view", name="prueba", error=True)
        call("toggle", name="learning")
        call("save", kind="skill", name="prueba", text="Verificar\nPaso 3", error=True)
        print("OK: disable recall, restore, update skill, hide skill, pause learning")
        agent = next(store.glob("projects/*/agent")).read_text()
        status = subprocess.check_output(
            ["letta", "--backend", "local", "memory", "status", "--agent", agent],
            cwd=home, env=env, text=True)
        assert json.loads(status)["dirty"] is False
        print("OK: Letta MemFS clean")


if __name__ == "__main__":
    main()
