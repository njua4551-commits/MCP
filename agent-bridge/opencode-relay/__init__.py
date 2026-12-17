"""Hermes Gateway plugin: an explicitly bound private chat, never a catch-all hook."""
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path


def command(raw_args, *, platform="", source=None):
    owner = os.getenv("TELEGRAM_ALLOWED_USERS", "").strip()
    if not (platform == "telegram" and re.fullmatch(r"[1-9][0-9]{3,19}", owner)
            and source and source.chat_type == "dm" and not getattr(source, "thread_id", None)
            and str(source.user_id) == str(source.chat_id) == owner):
        return "Canal no autorizado."
    home = Path.home()
    root = home / ".local/share/agent-bridge"
    payload = dict(directory=str(home), op="relay", text=raw_args,
                   name=hashlib.sha256(("telegram:" + owner).encode()).hexdigest())
    try:
        result = subprocess.run([root/"venv/bin/python", "-I", root/"bridge.py"], cwd=root,
                                env={"HOME": str(home), "PATH": f"{home}/.local/bin:/usr/bin", "LANG": "C.UTF-8"},
                                input=json.dumps(payload), capture_output=True, text=True,
                                check=True, timeout=12)
        return json.loads(result.stdout)["result"]
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        return "Sin confirmación del puente. Revisa /oc estado antes de repetir."


def register(ctx):
    ctx.register_command("oc", handler=command, description="Buzón privado de OpenCode")
