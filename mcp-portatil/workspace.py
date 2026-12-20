#!/usr/bin/python3
"""Adaptador stdio por sesión para agent-workspace-linux y agent-workspace-windows."""
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
from threading import Lock, Thread

WINDOWS = sys.platform == "win32"
PREFIX = "wv-" if WINDOWS else "lv-"
GUIDE = """Session-private Windows desktop. Omit id unless naming one.
workspace_start once (purpose, acknowledge_hidden_workspace=true); stop when done.
launch_app: command string, args array, wait_window_ms. Use separate profiles.
Prefer ui_find/read/invoke/set_value, batch, type_window for Unicode.
Verify edits. Clipboard is private. Request screenshot_window only when needed.
Use windows-real only for explicit visible desktop requests.""" if WINDOWS else """Session-private desktop. Omit id throughout unless naming one.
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
            tool["description"] = "Start this session's hidden desktop. Optional id is a local alias."
            for key in ("open_viewer", "viewer_always_on_top", "session", "portal"):
                props.pop(key, None)
        elif name == "list":
            tool["description"] = "List only this session's desktops."
        elif name == "batch":
            tool["description"] = "Run ordered steps. No final image unless requested."
            props["screenshot"] = {"type": "boolean", "default": False}
        elif not WINDOWS and name in ("type_text", "type_window"):
            tool["description"] += " Uses private Ctrl+V for spaces, non-ASCII, multiline or long text."
        elif WINDOWS and name == "observe":
            tool["description"] = "Window list and screenshot. Prefer list_windows for text only."
        yield tool


def needs_paste(text):
    return isinstance(text, str) and (len(text) > 80 or " " in text or not text.isascii()
                                      or not text.isprintable() or text.startswith("-"))


# Un mismo servidor stdio puede atender varias sesiones. La clave viene de
# OpenCode, no de los argumentos del modelo. Sobrevive a una reconexión.
connection_scope = PREFIX + secrets.token_hex(8)


def session_scope(params):
    session = (params.get("_meta") or {}).get("ai.opencode/sessionID")
    if not isinstance(session, str) or not session:
        return connection_scope
    return PREFIX + hashlib.blake2s(session.encode(), digest_size=8).hexdigest()


def owns(scope, workspace):
    return workspace == scope or workspace.startswith(scope + "-")


def scoped_id(scope, alias):
    if alias is None:
        return scope
    if not isinstance(alias, str) or not re.fullmatch(r"[a-zA-Z0-9_-]+", alias):
        raise ValueError("Invalid workspace id")
    if owns(scope, alias):
        return alias
    if re.match(r"(?:lv|wv)-[0-9a-f]{16}(?:-|$)", alias):
        raise ValueError("Workspace belongs to another session")
    return scope + "-" + alias


def virtual_audio():
    """Use a shared null sink without changing the user's default device."""
    import fcntl

    def pactl(*args):
        return subprocess.check_output(["pactl", *args], stderr=subprocess.DEVNULL,
                                       text=True, timeout=3)

    def sinks():
        return {s["name"]: s for s in json.loads(pactl("-f", "json", "list", "sinks"))}

    name = "linux_virtual"
    try:
        # Multiple MCP connections can start at once.
        with (Path(os.environ["XDG_RUNTIME_DIR"]) / "mcp-virtual-audio.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            devices = sinks()
            if name not in devices and set(devices) - {"auto_null"}:
                pactl("load-module", "module-null-sink", f"sink_name={name}",
                      "sink_properties=device.description=Linux-Virtual priority.session=1")
                devices = sinks()
            device = devices.get(name, {})
            if (device.get("properties", {}).get("factory.name") == "support.null-audio-sink"
                    or device.get("driver") == "module-null-sink.c"):
                return {"PULSE_SINK": name,
                        "PIPEWIRE_PROPS": f"{{ target.object = {name} node.dont-fallback = true }}"}
    except (KeyError, OSError, ValueError, subprocess.SubprocessError):
        pass
    # Without a verified sink, leave GUI apps usable but deny normal audio connections.
    return {"PULSE_SERVER": "unix:/dev/null", "PIPEWIRE_REMOTE": "/dev/null",
            "PULSE_SINK": "linux_virtual_unavailable"}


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
        if not WINDOWS:
            args["session"] = {"backend": "x11"}
            args.pop("portal", None)
    elif not WINDOWS and name == "workspace_launch_app" and not args.get("dry_run"):
        audio = virtual_audio()
        env = args.get("env") or []
        if not isinstance(env, list) or not all(isinstance(v, dict) for v in env):
            raise ValueError("Expected an array of environment variables")
        args["env"] = [v for v in env if v.get("name") not in
                       ("PULSE_SERVER", "PULSE_SINK", "PIPEWIRE_REMOTE", "PIPEWIRE_PROPS")]
        args["env"].extend(dict(name=k, value=v) for k, v in audio.items())
    elif name == "workspace_batch":
        args.setdefault("screenshot", False)
        if WINDOWS:
            return
        audio = None
        for step in args.get("steps") or []:
            if isinstance(step, dict) and step.get("action") in ("launch", "launch_app"):
                audio = audio or virtual_audio()
                command = step.get("command")
                if isinstance(command, str):
                    command = [command]
                if not isinstance(command, list) or not command:
                    raise ValueError("Expected a launch command")
                step["command"] = ["/usr/bin/env", *(f"{k}={v}" for k, v in audio.items()), *command]
            if (isinstance(step, dict) and step.get("action") in ("type", "type_text")
                    and needs_paste(step.get("text"))):
                step["action"] = "paste"
    elif not WINDOWS and name in ("workspace_type_text", "workspace_type_window") and needs_paste(args.get("text")):
        params["name"] = name.replace("_type_", "_paste_")
    elif WINDOWS and name == "workspace_ui_tree":
        args.setdefault("interactive_only", True)


def fields(obj, keys):
    return {k: obj[k] for k in keys.split() if k in obj}


def compact(data, name, scope):
    if data.get("ok") is False:
        return data
    if name == "workspace_list":
        return {"workspaces": [fields(ws, "id running live stopped purpose display")
                               for ws in data.get("workspaces", []) if owns(scope, ws["id"])]}
    if WINDOWS:
        if name == "workspace_start":
            return fields(data, "id reused desktop size daemon")
        if name == "workspace_launch_app" and "app" in data:
            data["app"] = fields(data["app"], "app_id name pid kind")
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


def compact_reply(result, call):
    # Windows 0.3 reports JSON in a text block, alongside optional image blocks.
    data = result.get("structuredContent")
    content = result.get("content", [])
    if data is None and WINDOWS:
        try:
            data = json.loads(next(c["text"] for c in content if c["type"] == "text"))
        except (StopIteration, json.JSONDecodeError):
            if call[0] == "workspace_list":
                result.update(isError=True, content=[{"type": "text", "text": "Invalid workspace list"}])
            return
    if not isinstance(data, dict):
        return
    data = compact(data, *call)
    result["structuredContent"] = data
    result["isError"] = data.get("ok") is False
    result["content"] = [{"type": "text", "text": json.dumps(data, ensure_ascii=False,
                          separators=(",", ":"))}] + [c for c in content if c["type"] != "text"]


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
            elif call and not result.get("isError"):
                compact_reply(result, call)
        send(message)


pending = {}


def backend():
    if WINDOWS:
        binary = Path.home() / ".local/bin/agent-workspace-windows.exe"
        return [os.getenv("MCP_WORKSPACE_BIN") or (str(binary) if binary.is_file() else binary.name), "mcp"]
    if sys.platform != "linux":
        raise SystemExit("Solo se admiten escritorios virtuales en Windows y Linux.")
    helpers = Path(__file__).resolve().parents[1] / "computer-use-linux"
    if (helpers / "x11.py").is_file():
        sys.path.insert(0, str(helpers))
        from x11 import prepare
        prepare()
    binary = Path.home() / ".local/bin/agent-workspace-linux"
    # El daemon comprueba ventanas, procesos adoptados y terminales incluso
    # tras desconectar el MCP. No deducir que un escritorio está vacío por
    # falta de llamadas: puede tener trabajos en segundo plano.
    os.environ.setdefault("AGENT_WORKSPACE_EMPTY_TIMEOUT_SECONDS", "600")
    # El servidor no necesita el display físico ni el bus de la sesión anfitriona.
    for key in ("DISPLAY", "WAYLAND_DISPLAY", "WAYLAND_SOCKET", "XAUTHORITY",
                "DBUS_SESSION_BUS_ADDRESS", "AT_SPI_BUS_ADDRESS", "HYPRLAND_INSTANCE_SIGNATURE"):
        os.environ.pop(key, None)
    return [os.getenv("MCP_WORKSPACE_BIN") or (str(binary) if binary.is_file() else binary.name), "mcp", "--headless"]


def main():
    with subprocess.Popen(backend(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          encoding="utf-8") as child:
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
