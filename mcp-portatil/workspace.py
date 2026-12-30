#!/usr/bin/python3
"""Adaptador stdio de escritorios virtuales y de computer-use-linux (--real)."""
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
from queue import Empty, Queue
from threading import Event, Lock, Thread
from time import monotonic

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


def efficient_catalog(tools, real):
    if WINDOWS:
        return
    for tool in tools:
        name = tool["name"]
        props = tool["inputSchema"].get("properties", {})
        if name == ("list_windows" if real else "workspace_list_windows"):
            tool.pop("outputSchema", None)
            tool["description"] = "List window IDs, apps, titles and focus/visibility. full_detail for geometry and process data."
            props["full_detail"] = {"type": "boolean", "default": False}
            props["if_unchanged"] = {"type": "string", "description": "Prior revision; omit identical rows."}
        elif name == ("run_batch" if real else "workspace_batch"):
            tool.pop("outputSchema", None)
            props["check_titles"] = {"type": "array", "items": {"type": "string"},
                "description": "Instead of verify_title: one title substring per step; empty skips. Wait up to 1.5s. Real requires guard_window_id; virtual inserts wait_window steps."}
            if real:
                tool["description"] = "Prefer guard_window_id for same-window edits on Hyprland. " + tool["description"]
                props["expect_element"] = {"type": "object", "required": ["name", "role"],
                    "properties": {"name": {"type": "string"}, "role": {"type": "string"}},
                    "additionalProperties": False,
                    "description": "With guard_window_id: verify unique final accessible name+role (exact); never replay."}
                props["guard_window_id"] = {"type": "integer",
                    "description": "Hyprland: pin to focused window, stop on focus/new window/pointer change between steps. Prefer for same-window edits. Max 30 steps."}
            props["verify_title"] = {"type": "string", "minLength": 1,
                "description": "Check for a window containing this title after the steps. Never retries actions."}
        elif real and name == "get_app_state":
            tool.pop("outputSchema", None)
            props["if_unchanged"] = {"type": "string",
                "description": "Reuse revision for the same scoped query; identical state returns fresh snapshot_id only."}
            tool["description"] = "Read accessibility state. Defaults to minimal nodes without screenshot. Set include_screenshot=true for vision. " + tool["description"]


def state_defaults(args):
    args.setdefault("include_screenshot", False)
    if not args.get("verbose"):
        args.setdefault("tree_detail", "minimal")


def prepare_request(name, args, real):
    if WINDOWS:
        return {}
    if name == ("list_windows" if real else "workspace_list_windows"):
        return {"full": args.pop("full_detail", False), "prior": args.pop("if_unchanged", None)}
    if real and name == "get_app_state":
        prior = args.pop("if_unchanged", None)
        state_defaults(args)
        if not args["include_screenshot"] and not args.get("verbose") and args["tree_detail"] == "minimal":
            return {"state_query": args, "prior": prior}
    if name == ("run_batch" if real else "workspace_batch"):
        steps = args.get("steps")
        if not isinstance(steps, list) or not steps:
            raise ValueError("Expected a nonempty batch")
        if "check_titles" in args or "guard_window_id" in args or (real and "expect_element" in args):
            checks = args.pop("check_titles", [""] * len(steps))
            if (not isinstance(checks, list) or len(checks) != len(steps)
                    or any(not isinstance(t, str) or (t and not t.strip()) for t in checks)):
                raise ValueError("Provide one title per step, empty string to skip")
            if args.get("stop_on_error", True) is not True or "verify_title" in args:
                raise ValueError("Checks require stop_on_error=true and replace verify_title")
            args["stop_on_error"] = True
            if real:
                return guard_plan(args, checks)
            if "guard_window_id" in args or not any(checks):
                raise ValueError("Virtual batches require at least one title check")
            expanded = []
            for step, title in zip(steps, checks):
                expanded.append(step)
                if title:
                    expanded.append({"action": "wait_window", "title_contains": title, "timeout_ms": 1500})
            if len(expanded) > 100:
                raise ValueError("Too many steps including title checks")
            args["steps"] = expanded
            return {}
        if real:
            for step in steps:
                if isinstance(step, dict) and step.get("tool") == "get_app_state":
                    if isinstance(step.setdefault("args", {}), dict):
                        state_defaults(step["args"])
        if "verify_title" in args:
            title = args.pop("verify_title")
            if not isinstance(title, str) or not title.strip():
                raise ValueError("Expected a nonempty title")
            if real and len(steps) >= 100:
                raise ValueError("Leave one step for verification")
            steps.append({"tool": "list_windows", "args": {}} if real else
                         {"action": "wait_window", "title_contains": title, "timeout_ms": 1500})
            return {"title": title, "count": len(steps)}
    return {}


def efficient_reply(result, options, real, scope=None):
    if not options:
        return
    content = result.get("content", [])
    data = result.get("structuredContent")
    if not isinstance(data, dict):
        if not content or content[0].get("type") != "text":
            return
        try:
            data = json.loads(content[0]["text"])
        except (ValueError, KeyError):
            return
    if not isinstance(data, dict) or data.get("error") or data.get("ok") is False:
        return
    if "state_query" in options:
        if (not real or not complete_tree(data) or len(content) > 1 or data.get("screenshot")
                or any(v for k, v in data.items() if k.endswith("_error"))):
            return
        state = {k: v for k, v in data.items() if k != "snapshot_id"}
        payload = [connection_scope, scope, options["state_query"], state]
        revision = hashlib.blake2s(json.dumps(payload, sort_keys=True).encode(), digest_size=12).hexdigest()
        if revision == options["prior"]:
            data = {"unchanged": True, "snapshot_id": data["snapshot_id"]}
        data["revision"] = revision
    elif "title" in options:
        rows = data.get("results")
        if not isinstance(rows, list) or len(rows) != options["count"]:
            return
        last = rows[-1]
        if last.get("ok") is not True:
            return
        if real:
            state = last.get("result", {})
            if not isinstance(state, dict) or state.get("error") or not isinstance(state.get("windows"), list):
                return
            match = next((w for w in state["windows"] if options["title"] in (w.get("title") or "")), None)
            last["result"] = fields(match, "window_id app_id title") if match else None
        else:
            match = last.get("detail", {}).get("window")
        data["title_found"] = bool(match)
    else:
        windows = data.get("windows")
        if not isinstance(windows, list):
            return
        if not options["full"]:
            keys = "window_id app_id title focused workspace hidden" if real else "id app_id title wm_class visible"
            data["windows"] = [fields(w, keys) for w in windows]
            if real:
                if (data.get("note") or "").startswith("Window list came from Hyprland hyprctl. Terminal windows"):
                    data.pop("note", None)
                data = {k: v for k, v in data.items() if v is not None}
        revision = hashlib.blake2s(json.dumps(data, sort_keys=True).encode(), digest_size=8).hexdigest()
        if revision == options["prior"]:
            data = {"unchanged": True}
        data["revision"] = revision
    if "structuredContent" in result:
        result["structuredContent"] = data
    result["content"] = [{"type": "text", "text": json.dumps(data, ensure_ascii=False,
                          separators=(",", ":"))}, *content[1:]]


def complete_tree(data):
    return (data.get("tree_scoped") is True and bool(data.get("snapshot_id")) and not data.get("window_error")
            and isinstance(data.get("accessibility_tree"), list)
            and not any(data.get("accessibility_" + k) for k in
                        ("error", "tree_partial", "tree_truncated", "tree_spill")))


def guard_plan(args, checks):
    expected = args.pop("expect_element", None)
    if expected is not None and (not isinstance(expected, dict) or set(expected) != {"name", "role"}
            or not all(isinstance(v, str) and v.strip() for v in expected.values())):
        raise ValueError("Expected nonempty accessible name and role")
    window = args.pop("guard_window_id", None)
    steps = args["steps"]
    delay = args.get("delay_ms", 0)
    if (type(window) is not int or not 1 <= len(steps) <= 30 or
            type(delay) is not int or not 0 <= delay <= 5000):
        raise ValueError("Expected guard_window_id, 1–30 steps and delay_ms 0–5000")
    allowed = {"click", "press_key", "scroll", "type_text", "set_value",
               "perform_action", "get_app_state", "drag", "focused_window"}
    for step in steps:
        if not isinstance(step, dict) or not isinstance(step.get("tool"), str) or step["tool"] not in allowed:
            raise ValueError("Guard requires same-window actions; use delay_ms instead of sleep")
        a = step.setdefault("args", {})
        if (not isinstance(a, dict) or step.get("sleep_ms") is not None
                or a.get("window_id", window) != window):
            raise ValueError("Invalid step or conflicting window")
        if step["tool"] != "focused_window":
            a["window_id"] = window
        if step["tool"] == "get_app_state":
            state_defaults(a)
    return {"guard": window, "checks": checks, "expected": expected}


def cursor():
    pos = json.loads(subprocess.check_output(["hyprctl", "-j", "cursorpos"],
                     timeout=1, stderr=subprocess.DEVNULL))
    return int(pos["x"]), int(pos["y"])


def guarded_batch(args, plan, call, cancel, pointer=cursor):
    window = plan["guard"]
    rows, images = [], []
    baseline = snapshot = None
    failure = None
    in_flight = False

    def check():
        if cancel.is_set():
            raise ValueError("cancelled")

    def inspect():
        check()
        data, _ = call("list_windows", {})
        windows = data["windows"]
        active = [w for w in windows if w.get("focused") and not w.get("hidden")]
        if len(active) != 1 or active[0]["window_id"] != window:
            raise ValueError("focus changed or unavailable")
        visible = {w["window_id"] for w in windows if not w.get("hidden")}
        if baseline is not None and visible - baseline:
            raise ValueError("unexpected window")
        return visible, active[0].get("title") or ""

    try:
        pos = pointer()
        baseline, _ = inspect()
        for i, (step, title) in enumerate(zip(args["steps"], plan["checks"])):
            inspect()
            if pointer() != pos:
                raise ValueError("pointer moved")
            a = step["args"]
            if (snapshot is not None and args.get("auto_snapshot_id") is not False
                    and a.get("element_index") is not None and a.get("snapshot_id") is None):
                a["snapshot_id"] = snapshot
            check()
            in_flight = True
            data, extra = call("run_batch", {"steps": [step], "stop_on_error": True})
            row = data["results"][0]
            if data.get("ok") is not True or row.get("ok") is not True:
                raise ValueError("step failed; verify its effects")
            in_flight = False
            rows.append(dict(row, step=i))
            images.extend(extra)
            if data.get("snapshot_id") is not None:
                snapshot = data["snapshot_id"]
            # Native pointer actions can themselves move the cursor.
            if step["tool"] in ("click", "drag", "scroll", "perform_action"):
                pos = pointer()
            start = monotonic()
            delay = max(.1, args.get("delay_ms", 0) / 1000) if i + 1 < len(args["steps"]) else 0
            while True:
                _, current = inspect()
                if pointer() != pos:
                    raise ValueError("pointer moved")
                elapsed = monotonic() - start
                if title in current and elapsed >= delay:
                    break
                if title not in current and elapsed >= 1.5:
                    raise ValueError("expected title not observed")
                cancel.wait(.1)
            check()
            rows[-1]["verified"] = "focus+title" if title else "focus"
        if plan.get("expected"):
            # Only after the last action: a fresh read invalidates previous indices.
            deadline = monotonic() + 2
            for attempt in range(6):
                snapshot = None
                check()
                state, _ = call("get_app_state", {"window_id": window, "include_screenshot": False,
                                                  "tree_detail": "minimal"})
                _, current = inspect()
                if pointer() != pos or title not in current:
                    raise ValueError("pointer or title changed")
                if not complete_tree(state):
                    raise ValueError("incomplete or unscoped accessibility tree")
                snapshot = state["snapshot_id"]
                matches = sum(all(node.get(k) == v for k, v in plan["expected"].items())
                              for node in state["accessibility_tree"] if isinstance(node, dict))
                if matches > 1:
                    raise ValueError("ambiguous final element")
                check()
                if matches:
                    rows[-1]["verified"] += "+element"
                    break
                if monotonic() >= deadline or attempt == 5:
                    raise ValueError("expected final element not observed")
                cancel.wait(.25)
                check()
                if monotonic() >= deadline:
                    raise ValueError("expected final element not observed")
                inspect()
                if pointer() != pos:
                    raise ValueError("pointer moved")
    except (OSError, ValueError, KeyError, IndexError, TypeError, subprocess.SubprocessError) as exc:
        failure = str(exc) if isinstance(exc, ValueError) else "guard state unavailable"
    result = {"ok": failure is None, "results": rows, "completed_steps": len(rows),
              "total_steps": len(args["steps"]), "snapshot_id": snapshot}
    if failure:
        result.update(error=failure, effect_unknown=in_flight)
    return {"isError": bool(failure), "content": [
        {"type": "text", "text": json.dumps(result, ensure_ascii=False)}, *images]}


class GuardChannel:
    """Route private readbacks through the same native process and snapshot cache."""
    def __init__(self, child):
        self.child = child
        self.lock = Lock()
        self.cancel = Event()
        self.internal = {}
        self.worker = self.request = None
        self.guard_fd = None

    def acquire(self, request):
        import fcntl
        with self.lock:
            if self.guard_fd is not None:
                raise ValueError("Guarded batch still active")
            root = Path(os.getenv("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
            try:
                info = root.stat()
                if not root.is_absolute() or info.st_uid != os.getuid() or info.st_mode & 0o077:
                    raise ValueError("Unsafe desktop runtime directory")
                fd = os.open(root / "linux-real.guard", os.O_CREAT | os.O_RDWR |
                             os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError:
                    os.close(fd)
                    raise
            except OSError as exc:
                raise ValueError("Desktop busy or guard unavailable; inspect before retrying") from exc
            self.guard_fd = fd
            self.request = request

    def release_if_idle(self):
        with self.lock:
            if self.guard_fd is not None and self.request is None and not self.internal:
                os.close(self.guard_fd)
                self.guard_fd = None

    def write(self, message):
        with self.lock:
            print(json.dumps(message, ensure_ascii=False), file=self.child.stdin, flush=True)

    def call(self, name, args):
        if self.cancel.is_set():
            raise ValueError("cancelled")
        token = "guard-" + secrets.token_hex(16)
        reply = self.internal[token] = Queue()
        self.write({"jsonrpc": "2.0", "id": token, "method": "tools/call",
                    "params": {"name": name, "arguments": args}})
        try:
            message = reply.get(timeout=12)
        except Empty:
            # Keep the channel busy until a late response is consumed.
            raise ValueError("native timeout; check state before retrying")
        result = message.get("result", {})
        if not result or result.get("isError"):
            raise ValueError("native call failed")
        content = result.get("content", [])
        data = result.get("structuredContent")
        if data is None:
            data = json.loads(content[0]["text"])
        if not isinstance(data, dict) or data.get("error"):
            raise ValueError("invalid native state")
        return data, [c for c in content if c.get("type") != "text"]

    def start(self, request, args, options):
        if request is None:
            raise ValueError("Guard requires a request ID")
        self.acquire(request)
        self.cancel.clear()
        def run():
            try:
                result = guarded_batch(args, options, self.call, self.cancel)
            finally:
                self.request = None
                self.release_if_idle()
            send({"jsonrpc": "2.0", "id": request, "result": result})
        self.worker = Thread(target=run)
        self.worker.start()


def forward(child, real=False, channel=None):
    for raw in child.stdout:
        message = json.loads(raw)
        if channel and "method" not in message:
            queue = channel.internal.pop(message.get("id"), None)
            if queue is not None:
                queue.put(message)
                channel.release_if_idle()
                continue
        result = message.get("result")
        call = pending.pop(message.get("id"), None) if "method" not in message else None
        if isinstance(result, dict):
            if "serverInfo" in result and not real:
                result["instructions"] = GUIDE
            elif "tools" in result:
                if not real:
                    result["tools"] = list(catalog(result["tools"]))
                efficient_catalog(result["tools"], real)
            elif call and not result.get("isError"):
                if not real:
                    compact_reply(result, call[:2])
                efficient_reply(result, call[2], real, call[1])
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
    real = sys.platform == "linux" and sys.argv[1:] == ["--real"]
    command = [os.getenv("MCP_DESKTOP_BIN") or "computer-use-linux", "mcp"] if real else backend()
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          encoding="utf-8") as child:
        channel = GuardChannel(child)
        reader = Thread(target=forward, args=(child, real, channel))
        reader.start()
        try:
            for raw in sys.stdin:
                message = json.loads(raw)
                if (message.get("method") == "notifications/cancelled" and channel.request is not None
                        and message.get("params", {}).get("requestId") == channel.request):
                    channel.cancel.set()
                    continue
                if message.get("method") == "tools/call":
                    params = message["params"]
                    name, scope = params["name"], session_scope(params)
                    try:
                        if channel.request is not None or channel.internal:
                            raise ValueError("Guarded batch active; wait for completion")
                        if not real:
                            adapt_call(params, scope)
                        options = prepare_request(name, params.setdefault("arguments", {}), real)
                        if "guard" in options:
                            if pending:
                                raise ValueError("Wait for pending desktop calls before guarded batch")
                            channel.start(message["id"], params["arguments"], options)
                            continue
                    except ValueError as exc:
                        send({"jsonrpc": "2.0", "id": message["id"],
                              "error": {"code": -32602, "message": str(exc)}})
                        continue
                    pending[message["id"]] = (name, scope, options)
                channel.write(message)
        finally:
            if channel.worker:
                channel.cancel.set()
                channel.worker.join()
            child.stdin.close()
            reader.join()


if __name__ == "__main__":
    main()
