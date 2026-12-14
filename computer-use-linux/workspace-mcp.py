#!/usr/bin/python3
"""Adaptador stdio compacto de agent-workspace-linux para OpenCode."""
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
from threading import Lock, Thread

from x11 import prepare


GUIDE = """Session-private desktop. Omit id throughout unless naming one.
workspace_start once (purpose, acknowledge_hidden_workspace=true); stop when done.
launch_app: command array, wait_window=true; separate single-instance profiles.
Prefer ui_find/read/invoke/set_value, batch, paste_window (64 KiB; Ctrl+Shift+V
in terminals). Verify before retrying. Only if needed: screenshot_window,
read screenshot.path, click_window relative to window. Preview: mcp-ver ID.
Use linux-real only for explicit host/Hyprland requests."""

TOOLS = set("""
start status stop list doctor launch_app list_apps wait_app kill_app read_app_log
list_windows wait_window active_window focus_window move_window resize_window
close_window minimize_window show_window pointer move_pointer click click_window
drag drag_window scroll scroll_window key key_window type_text type_window
paste_text paste_window set_clipboard get_clipboard observe batch screenshot
screenshot_window ui_tree ui_find ui_read ui_invoke ui_set_value
""".split())


def catalog(tools):
    for tool in tools:
        name = tool["name"].removeprefix("workspace_")
        if not tool["name"].startswith("workspace_") or name not in TOOLS:
            continue
        # Se resume la salida; no anunciar el esquema completo del daemon.
        tool.pop("outputSchema", None)
        props = tool["inputSchema"].get("properties", {})
        if name == "start":
            tool["description"] = "Start this session's X11 desktop. Optional id is a local alias."
            for key in ("open_viewer", "viewer_always_on_top", "session", "portal"):
                props.pop(key, None)
        elif name == "list":
            tool["description"] = "List only this session's desktops."
        elif name == "batch":
            tool["description"] = "Run ordered steps. Use paste for text. No final image unless requested."
            props["screenshot"] = {"type": "boolean", "default": False}
        elif name in ("type_text", "type_window"):
            tool["description"] += " Uses private Ctrl+V for spaces, non-ASCII, multiline or long text."
        yield tool


def needs_paste(text):
    return isinstance(text, str) and (len(text) > 80 or " " in text or not text.isascii()
                                      or not text.isprintable() or text.startswith("-"))


# Un mismo servidor stdio puede atender varias sesiones. La clave viene de
# OpenCode, no de los argumentos del modelo. Sobrevive a una reconexión.
connection_scope = "lv-" + secrets.token_hex(8)


def session_scope(params):
    session = (params.get("_meta") or {}).get("ai.opencode/sessionID")
    if not isinstance(session, str) or not session:
        return connection_scope
    return "lv-" + hashlib.blake2s(session.encode(), digest_size=8).hexdigest()


def owns(scope, workspace):
    return workspace == scope or workspace.startswith(scope + "-")


def scoped_id(scope, alias):
    if alias is None:
        return scope
    if not isinstance(alias, str) or not re.fullmatch(r"[a-zA-Z0-9_-]+", alias):
        raise ValueError("Invalid workspace id")
    if owns(scope, alias):
        return alias
    if re.match(r"lv-[0-9a-f]{16}(?:-|$)", alias):
        raise ValueError("Workspace belongs to another session")
    return scope + "-" + alias


def adapt_call(params, scope):
    name = params["name"]
    if not name.startswith("workspace_") or name.removeprefix("workspace_") not in TOOLS:
        raise ValueError("Unknown workspace tool")
    args = params.setdefault("arguments", {})
    if not isinstance(args, dict):
        raise ValueError("Expected workspace arguments")
    if name not in ("workspace_list", "workspace_doctor"):
        args["id"] = scoped_id(scope, args.get("id"))
    if name == "workspace_start":
        args["open_viewer"] = False
        args["session"] = {"backend": "x11"}
        args.pop("portal", None)
    elif name == "workspace_batch":
        args.setdefault("screenshot", False)
        for step in args.get("steps") or []:
            if (isinstance(step, dict) and step.get("action") in ("type", "type_text")
                    and needs_paste(step.get("text"))):
                step["action"] = "paste"
    elif name in ("workspace_type_text", "workspace_type_window") and needs_paste(args.get("text")):
        params["name"] = name.replace("_type_", "_paste_")


def fields(obj, keys):
    return {k: obj[k] for k in keys.split() if k in obj}


def compact(data, name, scope):
    if data.get("ok") is False:
        return data
    status = data.pop("status", None)
    if status and name in ("workspace_start", "workspace_stop", "workspace_status"):
        data["status"] = fields(status, "id ready display width height session")
    for key in ("target_handles", "save_hint", "viewer_auto_open"):
        data.pop(key, None)
    mode = data.get("agent_mode")
    if mode and mode.get("control_mode") == "active":
        data.pop("agent_mode")
    if data.get("ok") and len(data) > 2:
        data.pop("message", None)
    if "apps" in data:
        data["apps"] = [fields(app, "id name pid running exit_status") for app in data["apps"]]
    if name == "workspace_list":
        return {"workspaces": [fields(ws, "id running purpose display")
                               for ws in data.get("workspaces", []) if owns(scope, ws["id"])]}
    if name == "workspace_ui_set_value":
        element = data.get("result", {}).get("element", {})
        if "text" in element:
            # AT-SPI devuelve hasta 4000 caracteres; no repetir el contenido escrito.
            element["reported_chars"] = len(element.pop("text"))
    if name == "workspace_observe" and data.get("active_window") in data.get("windows", []):
        data["active_window"] = fields(data["active_window"], "id title")
    return data


output_lock = Lock()


def send(message):
    with output_lock:
        print(json.dumps(message, ensure_ascii=False, separators=(",", ":")), flush=True)


def forward(child):
    for raw in child.stdout:
        message = json.loads(raw)
        result = message.get("result")
        call = pending.pop(message.get("id"), None) if "method" not in message else None
        if isinstance(result, dict):
            if "serverInfo" in result:
                result["instructions"] = GUIDE
            elif "tools" in result:
                result["tools"] = list(catalog(result["tools"]))
            elif call and result.get("structuredContent") is not None and not result.get("isError"):
                data = compact(result["structuredContent"], *call)
                result["structuredContent"] = data
                result["isError"] = data.get("ok") is False
                result["content"] = [{"type": "text", "text": json.dumps(data, ensure_ascii=False,
                                      separators=(",", ":"))}] + [
                    c for c in result.get("content", []) if c["type"] != "text"]
        send(message)


pending = {}


def main():
    prepare()
    binary = Path.home() / ".local/bin/agent-workspace-linux"
    # El servidor no necesita el display físico ni el bus de la sesión anfitriona.
    for key in ("DISPLAY", "WAYLAND_DISPLAY", "WAYLAND_SOCKET", "XAUTHORITY",
                "DBUS_SESSION_BUS_ADDRESS", "AT_SPI_BUS_ADDRESS", "HYPRLAND_INSTANCE_SIGNATURE"):
        os.environ.pop(key, None)
    with subprocess.Popen([str(binary) if binary.is_file() else binary.name, "mcp", "--headless"],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as child:
        reader = Thread(target=forward, args=(child,))
        reader.start()
        try:
            for raw in sys.stdin:
                message = json.loads(raw)
                if message.get("method") == "tools/call":
                    params = message["params"]
                    name, scope = params["name"], session_scope(params)
                    try:
                        adapt_call(params, scope)
                    except ValueError as exc:
                        send({"jsonrpc": "2.0", "id": message["id"],
                              "error": {"code": -32602, "message": str(exc)}})
                        continue
                    pending[message["id"]] = (name, scope)
                print(json.dumps(message, ensure_ascii=False), file=child.stdin, flush=True)
        finally:
            child.stdin.close()
            reader.join()


if __name__ == "__main__":
    main()
