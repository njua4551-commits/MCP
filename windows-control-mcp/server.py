"""MCP bridge que corre DENTRO de la VM Windows Server 2019.

Da al agente del host control nativo del guest: PowerShell, archivos,
servicios, portapapeles, capturas y ratón/teclado en la sesión interactiva.

Se ejecuta como tarea programada interactiva del usuario Administrador
(sesión 1), por eso pyautogui y las capturas ven el escritorio real.
"""

import ctypes
import hmac
import json
import logging
import os
import platform
import re
import socket
import subprocess
import sys
import tempfile
import io
import threading
import uuid
import time
from datetime import datetime
from pathlib import Path

import psutil
import pyautogui
import pyperclip
import uvicorn
from mcp.server.fastmcp import FastMCP, Image
from PIL import ImageGrab
from starlette.responses import JSONResponse

STDIO = "--stdio" in sys.argv
DEFAULT_HOME = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "windows-control-mcp" if STDIO else Path(r"C:\opencode-agent")
BASE = Path(os.environ.get("WINDOWS_CONTROL_HOME") or DEFAULT_HOME)
LOCAL_EVIDENCE = BASE / "evidence"
SHARED_EVIDENCE = Path(os.environ.get("WINDOWS_CONTROL_SHARED_EVIDENCE") or (
    LOCAL_EVIDENCE if STDIO else r"\\vmware-host\Shared Folders\iss2"))
TMP = BASE / "tmp"
LOG = BASE / "server.log"
TOKEN_FILE = BASE / "token.txt"

for folder in (BASE, LOCAL_EVIDENCE, TMP):
    folder.mkdir(parents=True, exist_ok=True)

PYTHON = Path(sys.executable)
POWERSHELL = Path(r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe")
PORT = int(os.environ.get("WINDOWS_CONTROL_PORT") or 8765)
HOST = os.environ.get("WINDOWS_CONTROL_HOST") or "0.0.0.0"

pyautogui.FAILSAFE = True
pyautogui.PAUSE = 0.15

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


user32.GetForegroundWindow.restype = ctypes.c_void_p
user32.RealChildWindowFromPoint.restype = ctypes.c_void_p
user32.RealChildWindowFromPoint.argtypes = [ctypes.c_void_p, POINT]
user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
user32.SetFocus.argtypes = [ctypes.c_void_p]
user32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
user32.BringWindowToTop.argtypes = [ctypes.c_void_p]
user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
user32.IsIconic.argtypes = [ctypes.c_void_p]
user32.GetClientRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(RECT)]
kernel32.GetCurrentThreadId.restype = ctypes.c_ulong


def _activate(hwnd) -> bool:
    """Trae la ventana al frente y enfoca el control hijo del centro (sin hacer clic)."""
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE

    current = kernel32.GetCurrentThreadId()
    foreground = user32.GetForegroundWindow()
    foreground_thread = user32.GetWindowThreadProcessId(foreground, None) if foreground else 0
    target_thread = user32.GetWindowThreadProcessId(hwnd, None)

    attached = []
    for thread in {foreground_thread, target_thread}:
        if thread and thread != current and user32.AttachThreadInput(current, thread, True):
            attached.append(thread)

    try:
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)

        target = hwnd
        for _ in range(6):
            rect = RECT()
            if not user32.GetClientRect(target, ctypes.byref(rect)):
                break
            point = POINT((rect.right - rect.left) // 2, (rect.bottom - rect.top) // 2)
            child = user32.RealChildWindowFromPoint(target, point)
            if not child or child == target:
                break
            target = child
        if target != hwnd:
            user32.SetFocus(target)
    finally:
        for thread in attached:
            user32.AttachThreadInput(current, thread, False)

    time.sleep(0.2)
    return user32.GetForegroundWindow() == hwnd


def _redirect_output():
    """pythonw no tiene consola: manda stdout/stderr al log con rotación simple."""
    if STDIO or "--console" in sys.argv:
        return
    try:
        if LOG.exists() and LOG.stat().st_size > 5 * 1024 * 1024:
            rotated = LOG.with_suffix(".1.log")
            if rotated.exists():
                rotated.unlink()
            LOG.rename(rotated)
    except Exception:
        pass
    stream = open(LOG, "a", encoding="utf-8", buffering=1)
    sys.stdout = stream
    sys.stderr = stream


_redirect_output()


def _token() -> str:
    token = TOKEN_FILE.read_text(encoding="utf-8").strip()
    if len(token) < 24:
        raise SystemExit("token.txt ausente o demasiado corto; no se inicia el servidor.")
    return token


def _session_id() -> int:
    sid = ctypes.c_ulong()
    kernel32.ProcessIdToSessionId(os.getpid(), ctypes.byref(sid))
    return sid.value


def _truncate(text: str, limit: int = 30000) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n...[truncado, {len(text)} caracteres en total]"


def _usable(directory: Path) -> bool:
    """Comprueba que se puede crear y borrar un archivo en la carpeta."""
    try:
        directory.mkdir(parents=True, exist_ok=True)
        probe = directory / (".write-test-" + uuid.uuid4().hex)
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


def _evidence_dir() -> Path:
    """Carpeta compartida del host si está montada; si no, evidencia local."""
    return SHARED_EVIDENCE if _usable(SHARED_EVIDENCE) else LOCAL_EVIDENCE


def _run_process(args, timeout: int, cwd: str | None = None, max_chars: int = 4000) -> str:
    max_chars = max(256, min(int(max_chars), 30000))
    def summarize(output):
        if len(output) <= max_chars:
            return output
        folder = BASE / "command-results"
        folder.mkdir(exist_ok=True)
        path = folder / (uuid.uuid4().hex + ".txt")
        path.write_text(output, encoding="utf-8")
        return _truncate(output, max_chars) + f"\nSalida completa local: {path}"
    try:
        result = subprocess.run(
            args,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            cwd=cwd,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except subprocess.TimeoutExpired as exc:
        parts = [exc.stdout, exc.stderr]
        partial = "\n".join(x.decode("utf-8", "replace") if isinstance(x, bytes) else (x or "") for x in parts)
        return f"TIMEOUT tras {timeout}s; estado no confirmado.\n{summarize(partial)}"
    except Exception as exc:  # noqa: BLE001
        return f"ERROR al ejecutar: {exc}"

    output = (result.stdout or "") + (result.stderr or "")
    output = output.strip()
    if result.returncode != 0:
        return f"exit={result.returncode}\n{summarize(output)}"
    return summarize(output) or "(sin salida)"


mcp = FastMCP(
    "windows-sistema" if STDIO else "windows-vm",
    instructions=(
        "Control de la sesión de Windows donde se ejecuta este servidor. Coordenadas de ratón en "
        "píxeles absolutos del escritorio del guest; usa screenshot para verlas."
    ),
    stateless_http=True,
    host=HOST,
    port=PORT,
)


@mcp.tool()
def run_powershell(script: str, timeout: int = 120, max_chars: int = 4000) -> str:
    """Ejecuta PowerShell dentro del guest y devuelve stdout+stderr.
    El script se guarda como .ps1 UTF-8 con BOM para respetar acentos y ñ."""
    prelude = (
        "$ProgressPreference='SilentlyContinue';"
        "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;"
        "$ErrorActionPreference='Continue';"
    )
    fd, path = tempfile.mkstemp(suffix=".ps1", dir=str(TMP))
    os.close(fd)
    try:
        Path(path).write_text("\ufeff" + prelude + script, encoding="utf-8")
        return _run_process(
            [
                str(POWERSHELL),
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                path,
            ],
            timeout=timeout,
            cwd=str(Path.home()),
            max_chars=max_chars,
        )
    finally:
        try:
            Path(path).unlink()
        except OSError:
            pass


@mcp.tool()
def run_command(command: str, timeout: int = 120, max_chars: int = 4000) -> str:
    """Ejecuta un comando de cmd.exe en el guest (útil para herramientas nativas)."""
    return _run_process(
        [r"C:\Windows\System32\cmd.exe", "/c", command],
        timeout=timeout,
        cwd=str(Path.home()),
            max_chars=max_chars,
    )


@mcp.tool()
def read_file(path: str, max_bytes: int = 12000) -> str:
    """Lee un archivo de texto del guest (UTF-8 con fallback a latin-1)."""
    file = Path(path)
    if not file.exists():
        return f"No existe: {file}"
    if file.is_dir():
        return f"Es un directorio: {file}"
    max_bytes = max(1, min(int(max_bytes), 200000))
    with file.open("rb") as handle:
        data = handle.read(max_bytes)
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = data.decode("latin-1", "replace")
    suffix = "" if file.stat().st_size <= max_bytes else f"\n...[leídos {max_bytes} de {file.stat().st_size} bytes]"
    return text + suffix


@mcp.tool()
def write_file(path: str, content: str, append: bool = False) -> str:
    """Crea o sobrescribe un archivo de texto en el guest (UTF-8, crea carpetas)."""
    file = Path(path)
    file.parent.mkdir(parents=True, exist_ok=True)
    mode = "a" if append else "w"
    with file.open(mode, encoding="utf-8", newline="") as handle:
        handle.write(content)
    return f"{'Añadidos' if append else 'Escritos'} {len(content)} caracteres en {file}"


@mcp.tool()
def list_dir(path: str = "C:\\", name_filter: str = "", compact: bool = STDIO,
             offset: int = 0, limit: int | None = None) -> str:
    """Filter names before paging. compact: name/type, 60 per page. Partial results: items, total, next_offset. limit=0: all."""
    folder = Path(path)
    if not folder.exists():
        return f"No existe: {folder}"
    if not folder.is_dir():
        return f"No es un directorio: {folder}"

    entries = []
    try:
        needle = name_filter.casefold()
        with os.scandir(folder) as scan:
            items = [item for item in scan if needle in item.name.casefold()]
        items.sort(key=lambda item: (item.is_file(), item.name.casefold()))
        start = max(0, offset)
        if limit is None:
            limit = 60 if compact else 0
        stop = start + limit if limit > 0 else len(items)
        for item in items[start:stop]:
            try:
                is_dir = item.is_dir()
                row = {"name": item.name, "type": "dir" if is_dir else "file"}
                if not compact:
                    stat = item.stat()
                    row["size"] = None if is_dir else stat.st_size
                    row["modified"] = datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds")
                entries.append(row)
            except OSError as exc:
                entries.append({"name": item.name, "error": str(exc)})
    except PermissionError as exc:
        return f"Sin permiso para listar {folder}: {exc}"
    if start or stop < len(items):
        page = {"items": entries, "total": len(items), "next_offset": stop if stop < len(items) else None}
        return json.dumps(page, ensure_ascii=False, separators=(",", ":"))
    return json.dumps(entries, ensure_ascii=False, separators=(",", ":"))


@mcp.tool()
def get_system_info(quick: bool = False) -> str:
    """Guest identity and screen. quick skips CPU sampling, RAM, disks and network."""
    info = {
        "hostname": socket.gethostname(),
        "user": f"{os.environ.get('USERDOMAIN', '')}\\{os.environ.get('USERNAME', '')}",
        "os": platform.platform(),
        "python": sys.version.split()[0],
        "pid": os.getpid(),
        "session_id": _session_id(),
        "uptime_hours": round((time.time() - psutil.boot_time()) / 3600, 1),
        "screen": {
            "width": user32.GetSystemMetrics(0),
            "height": user32.GetSystemMetrics(1),
        },
    }
    if quick:
        return json.dumps(info, ensure_ascii=False, separators=(",", ":"))
    memory = psutil.virtual_memory()
    disks = []
    for part in psutil.disk_partitions(all=False):
        try:
            usage = psutil.disk_usage(part.mountpoint)
        except (PermissionError, OSError):
            continue
        disks.append(
            {
                "device": part.device,
                "total_gb": round(usage.total / 1073741824, 1),
                "free_gb": round(usage.free / 1073741824, 1),
            }
        )
    info.update({
        "cpu": {
            "cores": psutil.cpu_count(logical=True),
            "percent": psutil.cpu_percent(interval=0.3),
        },
        "memory": {
            "total_mb": round(memory.total / 1048576),
            "used_mb": round(memory.used / 1048576),
            "percent": memory.percent,
        },
        "disks": disks,
        "ipv4": [
            addr.address
            for name, addrs in psutil.net_if_addrs().items()
            for addr in addrs
            if addr.family == socket.AF_INET and not addr.address.startswith("127.")
        ],
    })
    return json.dumps(info, ensure_ascii=False, separators=(",", ":"))


@mcp.tool()
def list_services(name_filter: str = "", compact: bool = STDIO) -> str:
    """Filter by service or display name. compact returns name and status."""
    services = []
    needle = name_filter.casefold()
    for service in psutil.win_service_iter():
        try:
            name = service.name()
            display = service.display_name()
            if needle and needle not in f"{name} {display}".casefold():
                continue
            row = {"name": name, "status": service.status()}
            if not compact:
                row.update(display_name=display, start_type=service.start_type())
            services.append(row)
        except (psutil.AccessDenied, psutil.NoSuchProcess):
            continue
    return json.dumps(services, ensure_ascii=False, separators=(",", ":"))


@mcp.tool()
def screenshot(max_width: int = 0) -> Image:
    """Captura del guest. Por defecto conserva coordenadas reales; max_width reduce píxeles para inspección, no para calcular clics."""
    image = ImageGrab.grab(all_screens=True)
    if max_width > 0 and image.width > max_width:
        image.thumbnail((max_width, max(1, round(image.height * max_width / image.width))))
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return Image(data=buffer.getvalue(), format="png")



# Evidence helpers are self-contained so deploy.py still copies only server.py.
_EVIDENCE_LOCK = threading.Lock()

def _session_folder(root, session):
    if not session:
        return root
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", session):
        raise ValueError("session debe contener 1-64 letras, números, guiones o subrayados.")
    folder = root / session
    folder.mkdir(parents=True, exist_ok=True)
    return folder

def _save_capture(root, name, description, capture, session=""):
    safe = re.sub(r"[^a-zA-Z0-9_-]", "-", name)[:50]
    if not safe:
        raise ValueError("Nombre no válido.")
    folder = _session_folder(root, session)
    with _EVIDENCE_LOCK:
        nums = [int(p.name.split("-", 1)[0]) for p in folder.glob("*.png")
                if re.match(r"^\d+-", p.name)]
        index = max(nums, default=0) + 1
        path = folder / f"{index:04d}-{safe}-{uuid.uuid4().hex[:8]}.png"
        image = capture()
        image.save(path, "PNG")
        record = {"number": index, "name": safe, "description": description[:500],
                  "timestamp": datetime.now().isoformat(timespec="seconds"),
                  "image": path.name}
        with (folder / "evidence.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
    return str(path)

def _build_manual(root, session, title):
    folder = _session_folder(root, session)
    manifest = folder / "evidence.jsonl"
    if not manifest.is_file():
        return json.dumps({"ok": False, "error": "Sin evidencias registradas", "folder": str(folder)}, ensure_ascii=False)
    def clean(value):
        return " ".join(str(value).split()).replace("<", "&lt;").replace(">", "&gt;").replace("[", "\\[").replace("]", "\\]")
    with _EVIDENCE_LOCK:
        records, skipped = [], 0
        for line in manifest.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
                image = r["image"]
                if not isinstance(image, str) or not re.fullmatch(r"[a-zA-Z0-9_-]+\.png", image) or not (folder / image).is_file():
                    skipped += 1
                    continue
                records.append(r)
            except (ValueError, KeyError, TypeError):
                skipped += 1
        if not records:
            return json.dumps({"ok": False, "error": "No hay capturas válidas", "skipped": skipped})
        lines = ["# " + clean(title or "Manual de evidencias"), "",
                 "Registro de capturas reales. Las descripciones son las proporcionadas al guardar cada evidencia; no certifican por sí solas que la configuración funcione.", ""]
        for i, r in enumerate(records, 1):
            lines += [f"## Paso {i}: {clean(r.get('name', 'Captura'))}", "",
                      clean(r.get("description", "")), "", "Fecha: " + clean(r.get("timestamp", "")), "",
                      f"![Evidencia {i}]({r['image']})", ""]
        if skipped:
            lines += [f"Evidencias omitidas por registro inválido o archivo ausente: {skipped}.", ""]
        path = folder / "MANUAL.md"
        tmp = folder / ("manual-" + uuid.uuid4().hex + ".tmp")
        tmp.write_text("\n".join(lines), encoding="utf-8")
        os.replace(tmp, path)
    return json.dumps({"ok": True, "manual": str(path), "captures": len(records), "skipped": skipped}, ensure_ascii=False, separators=(",", ":"))

@mcp.tool()
def save_evidence(name: str, description: str, session: str = "") -> str:
    """Guarda PNG original localmente sin enviarlo al modelo. Usa la misma session para todo el manual."""
    return _save_capture(_evidence_dir(), name, description, lambda: ImageGrab.grab(all_screens=True), session)


@mcp.tool()
def generate_manual(session: str = "", title: str = "Manual de Windows Server") -> str:
    """Genera MANUAL.md desde las capturas de una sesión; devuelve ruta y cantidades."""
    # Include fallback location if the shared folder disappeared or was never mounted.
    roots = [_evidence_dir()]
    if LOCAL_EVIDENCE not in roots:
        roots.append(LOCAL_EVIDENCE)
    for root in roots:
        folder = _session_folder(root, session)
        if (folder / "evidence.jsonl").is_file():
            result = json.loads(_build_manual(root, session, title))
            if result.get("ok"):
                others = [str(_session_folder(r, session)) for r in roots if r != root and (_session_folder(r, session) / "evidence.jsonl").is_file()]
                if others:
                    result["other_evidence_folders"] = others
                return json.dumps(result, ensure_ascii=False, separators=(",", ":"))
    return json.dumps({"ok": False, "error": "Sin evidencias válidas en la sesión"})

@mcp.tool()
def click(x: int, y: int, button: str = "left", clicks: int = 1) -> str:
    """Haz clic en coordenadas absolutas del escritorio del guest."""
    pyautogui.click(x, y, clicks=clicks, button=button, interval=0.15)
    return f"Clic {button} x{clicks} en ({x}, {y})."


@mcp.tool()
def move_mouse(x: int, y: int) -> str:
    """Mueve el ratón a coordenadas absolutas (sin hacer clic)."""
    pyautogui.moveTo(x, y, duration=0.2)
    return f"Ratón en ({x}, {y})."


@mcp.tool()
def drag(x1: int, y1: int, x2: int, y2: int, duration: float = 0.5) -> str:
    """Arrastra con el botón izquierdo de (x1, y1) a (x2, y2)."""
    pyautogui.moveTo(x1, y1, duration=0.2)
    pyautogui.dragTo(x2, y2, duration=duration, button="left")
    return f"Arrastrado de ({x1}, {y1}) a ({x2}, {y2})."


@mcp.tool()
def scroll(clicks: int, x: int = -1, y: int = -1) -> str:
    """Rueda del ratón; positivo arriba, negativo abajo. Si x/y >= 0 mueve antes."""
    if x >= 0 and y >= 0:
        pyautogui.moveTo(x, y, duration=0.2)
    pyautogui.scroll(clicks)
    return f"Scroll {clicks} en ({x}, {y})" if x >= 0 else f"Scroll {clicks}."


@mcp.tool()
def type_text(text: str) -> str:
    """Escribe texto en la ventana activa. Usa el portapapeles si hay ñ, tildes, etc."""
    if all(char in pyautogui.KEYBOARD_KEYS for char in text):
        pyautogui.write(text, interval=0.02)
    else:
        pyperclip.copy(text)
        pyautogui.hotkey("ctrl", "v")
        time.sleep(0.25)
    return f"Texto escrito ({len(text)} caracteres)."


@mcp.tool()
def press_keys(keys: str) -> str:
    """Pulsa una tecla o combinación: 'enter', 'esc', 'tab', 'ctrl+g', 'win+r'."""
    parts = [part.strip().lower() for part in keys.split("+") if part.strip()]
    if not parts:
        raise RuntimeError("Indica al menos una tecla.")
    parts = ["win" if part in ("windows", "cmd") else part for part in parts]
    if len(parts) == 1:
        pyautogui.press(parts[0])
    else:
        pyautogui.hotkey(*parts)
    return f"Teclas pulsadas: {'+'.join(parts)}."


@mcp.tool()
def get_clipboard() -> str:
    """Devuelve el texto actual del portapapeles del guest."""
    return pyperclip.paste()


@mcp.tool()
def set_clipboard(text: str) -> str:
    """Copia texto al portapapeles del guest."""
    pyperclip.copy(text)
    return f"Portapapeles actualizado ({len(text)} caracteres)."


@mcp.tool()
def list_windows(title_filter: str = "", compact: bool = STDIO) -> str:
    """Visible windows by title substring. compact skips pixel rectangles."""
    windows = []
    needle = title_filter.casefold()

    class RECT(ctypes.Structure):
        _fields_ = [
            ("left", ctypes.c_long),
            ("top", ctypes.c_long),
            ("right", ctypes.c_long),
            ("bottom", ctypes.c_long),
        ]

    def callback(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length == 0:
            return True
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        if needle and needle not in buffer.value.casefold():
            return True
        pid = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        row = {"title": buffer.value, "pid": pid.value, "minimized": bool(user32.IsIconic(hwnd))}
        if not compact:
            rect = RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            row["rect"] = {"left": rect.left, "top": rect.top,
                           "width": rect.right - rect.left, "height": rect.bottom - rect.top}
        windows.append(row)
        return True

    user32.EnumWindows(ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)(callback), None)
    return json.dumps(windows, ensure_ascii=False, separators=(",", ":"))


@mcp.tool()
def focus_window(title: str) -> str:
    """Trae al frente la primera ventana visible cuyo título contenga 'title'
    y enfoca su control principal (sin hacer clic)."""
    matches = []

    def callback(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length == 0:
            return True
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        if title.lower() in buffer.value.lower():
            matches.append((hwnd, buffer.value))
        return True

    user32.EnumWindows(ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)(callback), None)
    if not matches:
        return f"No hay ventanas que contengan '{title}'. Usa list_windows."

    hwnd, real_title = matches[0]
    active = _activate(hwnd)
    state = "enfocada" if active else "traída al frente (foco no confirmado)"
    return f"Ventana {state}: '{real_title}'."


class AuthAndHealth:
    """Middleware ASGI puro: bearer token para /mcp y /health sin auth."""

    def __init__(self, app, token: str):
        self.app = app
        self.expected = f"Bearer {token}".encode("latin-1")

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            if scope.get("path") == "/health":
                response = JSONResponse(
                    {
                        "status": "ok",
                        "pid": os.getpid(),
                        "session_id": _session_id(),
                        "hostname": socket.gethostname(),
                    }
                )
                await response(scope, receive, send)
                return

            headers = dict(scope.get("headers") or [])
            provided = headers.get(b"authorization", b"")
            if not hmac.compare_digest(provided, self.expected):
                response = JSONResponse({"error": "unauthorized"}, status_code=401)
                await response(scope, receive, send)
                return

        await self.app(scope, receive, send)


def main() -> None:
    logging.basicConfig(
        stream=sys.stderr,
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    if STDIO:
        mcp.run(transport="stdio")
        return
    token = _token()
    app = AuthAndHealth(mcp.streamable_http_app(), token)
    print(f"[{datetime.now().isoformat(timespec='seconds')}] windows-vm MCP en {HOST}:{PORT} pid={os.getpid()} session={_session_id()}")
    uvicorn.run(app, host=HOST, port=PORT, log_config=None, access_log=False)


if __name__ == "__main__":
    main()
