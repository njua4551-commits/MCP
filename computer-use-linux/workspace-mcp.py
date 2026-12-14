#!/usr/bin/python3
"""Adaptador stdio compacto de agent-workspace-linux para OpenCode."""
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Thread

from x11 import prepare


GUIDE = """Private Linux desktops: reuse the requested id or workspace_start once
(id, purpose, acknowledge_hidden_workspace=true). Open installed apps with workspace_launch_app
(command array, wait_window=true, separate profile for single-instance apps).
Prefer list_windows, ui_find/read/invoke and ui_set_value for editable fields.
Use paste_window for Unicode or long text (64 KiB; Ctrl+Shift+V in terminals);
check the result before retrying. Batch known steps. No routine screenshots.
If accessibility is insufficient, use workspace_screenshot_window and read
screenshot.path; click_window uses window-relative pixels. Capture the full
virtual desktop only when window scope is insufficient.
Stop only your own finished workspace. Preview: mcp-ver ID. For an explicit
request to use the real desktop or a Hyprland workspace, use linux-real."""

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
            tool["description"] = "Start a private X11 desktop. Use a unique id, purpose and acknowledge_hidden_workspace=true."
            for key in ("open_viewer", "viewer_always_on_top", "session", "portal"):
                props.pop(key, None)
        elif name == "batch":
            tool["description"] = "Run ordered steps. Use paste for text. No final image unless requested."
            props["screenshot"] = {"type": "boolean", "default": False}
        elif name in ("type_text", "type_window"):
            tool["description"] += " Uses private Ctrl+V for spaces, non-ASCII, multiline or long text."
        yield tool


def needs_paste(text):
    return isinstance(text, str) and (len(text) > 80 or " " in text or not text.isascii()
                                      or not text.isprintable() or text.startswith("-"))


def adapt_call(params):
    name = params["name"]
    args = params.setdefault("arguments", {})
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


def compact(data, name):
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
    if "workspaces" in data:
        data["workspaces"] = [fields(ws, "id running purpose display") for ws in data["workspaces"]]
    if name == "workspace_ui_set_value":
        element = data.get("result", {}).get("element", {})
        if "text" in element:
            # AT-SPI devuelve hasta 4000 caracteres; no repetir el contenido escrito.
            element["reported_chars"] = len(element.pop("text"))
    if name == "workspace_observe" and data.get("active_window") in data.get("windows", []):
        data["active_window"] = fields(data["active_window"], "id title")
    return data


def forward(child):
    for raw in child.stdout:
        message = json.loads(raw)
        result = message.get("result")
        if isinstance(result, dict):
            if "serverInfo" in result:
                result["instructions"] = GUIDE
            elif "tools" in result:
                result["tools"] = list(catalog(result["tools"]))
            elif result.get("structuredContent") is not None and not result.get("isError"):
                data = compact(result["structuredContent"], pending.get(message.get("id")))
                result["isError"] = data.get("ok") is False
                result["content"] = [{"type": "text", "text": json.dumps(data, ensure_ascii=False,
                                      separators=(",", ":"))}] + [
                    c for c in result.get("content", []) if c["type"] != "text"]
        if "method" not in message:
            pending.pop(message.get("id"), None)
        print(json.dumps(message, ensure_ascii=False, separators=(",", ":")), flush=True)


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
                    pending[message["id"]] = params["name"]
                    adapt_call(params)
                print(json.dumps(message, ensure_ascii=False), file=child.stdin, flush=True)
        finally:
            child.stdin.close()
            reader.join()


if __name__ == "__main__":
    main()
