"""Exercise the actual OpenCode subprocess protocol without either agent installed."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch


def migration():
    import os
    import shutil
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, HOME=tmp):
        import bridge
        import migrate_memory as migration
        home = Path(tmp)
        assert bridge.HOME == home
        b = bridge.Bridge(home)
        with patch.object(b, "docs", return_value={
            "juegos": "Revisa el juego azul",
            "archivo": "Auditoría de facturas",
        }), patch.object(bridge, "model_ready", return_value=False):
            assert [n["name"] for n in b.call("recall", text="(revisa auditoría)")["notes"]] == ["archivo"]
            assert not b.call("recall", text="revisa presupuesto")["notes"]
            assert b.call("search", text="revisa auditoria")
            assert b.call("recall", text="auditoría de facturas")["notes"][0]["name"] == "archivo"
            assert b.call("recall", text="revisa juego azul")["notes"][0]["name"] == "juegos"
        agent = "agent-local-" + "a" * 36
        src = migration.MEMFS / agent / "memory"
        src.mkdir(parents=True)
        (b.state / "agent").write_text(agent)
        migration.git(src, "init", "-q", "-b", "main", "--template=")
        (src / "private").write_text("excluded")
        migration.git(src, "add", "private")
        migration.git(src, "commit", "-qm", "initial")
        for kind in ("memory", "skill"):
            folder = src / "opencode" / kind
            folder.mkdir(parents=True)
            for name, value in (("tema","inicial"), ("tema",None), ("nuevo","actual")):
                path = folder / (name + ".md")
                if value:
                    path.write_text(value + "\n")
                else:
                    path.unlink()
                migration.git(src, "add", "-A")
                migration.git(src, "commit", "-qm", f"OpenCode: {kind}/{name}")
                if value == "inicial" and kind == "memory":
                    old = migration.git(src, "rev-parse", "HEAD").decode().strip()
        head = migration.git(src, "rev-parse", "HEAD")
        b.lock.close()
        dest = bridge.DATA / "memory-v1"
        with patch.object(migration, "copy_memory", side_effect=InterruptedError):
            try:
                migration.migrate(True)
            except InterruptedError:
                pass
            assert not dest.exists()
        migration.migrate()
        assert not dest.exists()
        migration.migrate(True)
        try:
            migration.migrate(True)
        except ValueError:
            pass
        else:
            raise AssertionError("Duplicate activation")
        migration.migrate(True, "skill")
        assert migration.git(src, "rev-parse", "HEAD") == head
        shutil.rmtree(migration.MEMFS)
        b = bridge.Bridge(home)
        assert b.call("search")[0]["text"] == "actual"
        assert not (b.notes / "private").exists()
        assert not (b.notes / "opencode/skill").exists()
        assert not (b.learned / "opencode/memory").exists()
        assert b.git("log", "--format=%s", root=b.learned).count("OpenCode:") == 3
        assert b.git("log", "--format=%s", root=b.notes).count("OpenCode:") == 3
        b.call("restore", name="tema", revision=old, expected="")
        assert b.call("search", name="tema")[0]["text"] == "inicial"
        b.lock.close()
        print("OK: interruption, retry, duplicate activation, restore old revision without source")


def main():
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        data = home / ".local/share/agent-bridge"
        (data / "memory-v1").mkdir(parents=True)
        other = home / "other"
        other.mkdir()
        tools = home / "bin"
        tools.mkdir()
        (tools / "git").symlink_to("/usr/bin/git")
        env = dict(HOME=tmp, PATH=str(tools), LANG="C.UTF-8")

        def request(op, directory=home, **args):
            payload = json.dumps(dict(directory=str(directory), op=op, **args))
            return json.loads(subprocess.check_output(
                [sys.executable, "-IB", str(Path(__file__).with_name("bridge.py").resolve())],
                env=env, text=True, input=payload, timeout=12))

        def call(*args, **kwargs):
            reply = request(*args, **kwargs)
            assert "result" in reply, reply.get("error")
            return reply["result"]

        rev = call("save", name="color", text="Preferencia azul", expected="")["revision"]
        assert not call("search", other)
        assert call("recall", text="azul")["notes"][0]["name"] == "color"
        assert not call("recall", text="mecanismo irrelevante")["notes"]
        assert "error" in request("save", name="../ruta", text="dato")
        assert "error" in request("save", name="clave", text="password=ejemplo")
        version = call("search", name="color")[0]["version"]
        with ThreadPoolExecutor(2) as pool:
            answers = list(pool.map(lambda t: request("save", name="color", text=t,
                                                      expected=version), ["rojo", "verde"]))
        assert sum("result" in x for x in answers) == 1
        assert not call("recall", text="azul")["notes"]
        call("delete", name="color", expected=call("search")[0]["version"])
        assert not call("search")
        call("restore", name="color", revision=rev, expected="")
        call("idle")
        assert call("search")[0]["version"] == version
        assert call("status")["memory"] == 1
        assert not (home / ".letta").exists() and not (home / ".hermes").exists()
        repo, = (data / "memory-v1").iterdir()
        assert not repo.stat().st_mode & 0o077
        assert not subprocess.check_output(["git", "-C", str(repo), "status", "--porcelain"])
        repo.rename(other / "backup")
        repo.symlink_to(other / "backup")
        assert "error" in request("search")
        print("OK: standalone, project isolation, stale writes, history, permissions and links")


if __name__ == "__main__":
    main()
    migration()
