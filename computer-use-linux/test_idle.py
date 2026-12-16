"""Prueba opcional del visor y del cierre de un escritorio X11 aislado."""
import os
from pathlib import Path
import runpy
import secrets
import tempfile
import time
from unittest.mock import patch

from test_isolation import client


def check_view(display_name, folder):
    from Xlib import X, display

    watch = runpy.run_path(str(Path(__file__).with_name("mcp-ver")))["watch_changes"]
    with patch.dict(os.environ, XAUTHORITY=str(folder / "Xauthority")):
        connection = display.Display(display_name)
    try:
        root = connection.screen().root
        changed = watch(connection, root)
        assert changed is not None, "La prueba requiere XDamage"
        window = root.create_window(20, 20, 100, 80, 0, X.CopyFromParent)
        window.map()
        connection.sync()
        time.sleep(0.5)
        assert changed()
        assert not changed(), "Una pantalla estática no necesita otro fotograma"
        gc = window.create_gc(foreground=0xff00)
        for x in range(10):
            window.fill_rectangle(gc, x, 0, 8, 8)
        connection.sync()
        assert changed(), "No se detectó el repintado de la aplicación"
        assert not changed(), "Los cambios de un intervalo deben agruparse"
    finally:
        connection.close()


def check_idle():
    session = "ses_" + secrets.token_hex(16)
    with tempfile.TemporaryDirectory() as tmp, patch.dict(
        os.environ, XDG_RUNTIME_DIR=tmp, AGENT_WORKSPACE_EMPTY_TIMEOUT_SECONDS="2"
    ), client() as call:
        status = call(session, "start", purpose="Idle test",
                      acknowledge_hidden_workspace=True)["status"]
        folder = Path(tmp) / "agent-workspace-linux" / status["id"]

        def running():
            return any(ws["id"] == status["id"] and ws["running"]
                       for ws in call(session, "list")["workspaces"])

        try:
            call(session, "launch_app", command=["/usr/bin/sleep", "6"], wait_window=False)
            check_view(status["display"], folder)
            time.sleep(3)
            assert running(), "Se interrumpió un proceso sin ventana"
            deadline = time.monotonic() + 12
            while running() and time.monotonic() < deadline:
                time.sleep(0.5)
            assert not running(), "El escritorio vacío no se liberó"
        finally:
            if running():
                call(session, "stop")


if __name__ == "__main__":
    check_idle()
    print("OK: XDamage, background app and empty desktop timeout")
