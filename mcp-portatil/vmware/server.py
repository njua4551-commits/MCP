#!/usr/bin/env python3
"""MCP VMware — servidor de herramientas para Workstation/Fusion.

Protocolo: JSON-RPC 2.0 por stdio (MCP). Sin dependencias externas (solo stdlib).
Requiere: vmrun de Workstation o Fusion. Las operaciones de invitado requieren VMware Tools.
"""
import json
import os
import sys
from functools import lru_cache
from pathlib import Path

@lru_cache(maxsize=1)
def find_vmrun():
    configured = os.environ.get("VMRUN") or os.environ.get("VMRUN_PATH")
    if configured:
        return configured
    import shutil
    on_path = shutil.which("vmrun")
    if on_path:
        return on_path
    if sys.platform == "darwin":
        folders = [Path("/Applications"), Path.home() / "Applications"]
        candidates = [p / "VMware Fusion.app/Contents/Library/vmrun" for p in folders]
    elif os.name == "nt":
        folders = [os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")]
        candidates = [Path(p) / "VMware/VMware Workstation/vmrun.exe" for p in folders if p]
    else:
        candidates = [Path("/usr/bin/vmrun")]
    return next((str(p) for p in candidates if p.is_file()), "vmrun")


HOST_TYPE = os.environ.get("VMWARE_HOST_TYPE", "fusion" if sys.platform == "darwin" else "ws")
defaults = ["Documents/Virtual Machines"] if os.name == "nt" else (
    ["Virtual Machines.localized", "Virtual Machines", "Documents/Virtual Machines.localized",
     "Documents/Virtual Machines"] if sys.platform == "darwin" else ["Escritorio/VMs", "vmware"])
VMS_DIR = Path(os.environ.get("VMWARE_VMS_DIR") or next(
    (Path.home() / d for d in defaults if (Path.home() / d).is_dir()), Path.home() / defaults[0]))


def output_path(stem, extension):
    import tempfile
    import uuid
    folder = Path(os.environ.get("VMWARE_SCREENSHOT_DIR") or Path(tempfile.gettempdir()) / "mcp-portatil-vmware")
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{stem}{uuid.uuid4().hex}.{extension}"

# Credenciales opcionales para runProgramInGuest (VMware Tools)
GUEST_USER = os.environ.get("VMWARE_GUEST_USER", "")
GUEST_PASS = os.environ.get("VMWARE_GUEST_PASS", "")
COMPACT = os.environ.get("VMWARE_COMPACT") == "1"


def vmrun(*args, timeout=120):
    """Ejecuta vmrun -T ws y devuelve (ok, salida)."""
    import subprocess
    cmd = [find_vmrun(), "-T", HOST_TYPE] + list(args)
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                           creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        out = (p.stdout or "").strip()
        err = (p.stderr or "").strip()
        return p.returncode == 0 and not out.lower().startswith("error"), out or err
    except FileNotFoundError:
        return False, "vmrun no encontrado. Instala Workstation/Fusion o define VMRUN con su ruta."
    except subprocess.TimeoutExpired:
        return False, f"timeout de vmrun tras {timeout}s"


def vmrun_guest(*args, timeout=120):
    """Como vmrun pero inyecta credenciales de guest si están definidas."""
    if GUEST_USER and GUEST_PASS:
        return vmrun("-gu", GUEST_USER, "-gp", GUEST_PASS, *args, timeout=timeout)
    return vmrun(*args, timeout=timeout)


def find_vmx(name):
    """Busca el .vmx de una VM por nombre de carpeta (o ruta directa)."""
    if os.path.isfile(name) and name.lower().endswith(".vmx"):
        return name
    return next((str(p) for p in inventory() if p.stem.casefold() == name.casefold()), None)


def inventory():
    if not VMS_DIR.is_dir():
        raise ValueError("Configura VMWARE_VMS_DIR con la carpeta de máquinas virtuales.")
    files = []
    with os.scandir(VMS_DIR) as entries:
        for entry in entries:
            if entry.is_dir():
                try:
                    with os.scandir(entry.path) as children:
                        files.extend(Path(f.path) for f in children
                                     if f.name.lower().endswith(".vmx") and f.is_file())
                except (FileNotFoundError, PermissionError):
                    continue
            elif entry.name.lower().endswith(".vmx") and entry.is_file():
                files.append(Path(entry.path))
    return sorted(files)


def running_vms():
    """Devuelve el set de rutas .vmx en ejecución (vmrun -T ws list)."""
    ok, out = vmrun("list", timeout=30)
    if not ok:
        raise ValueError(out or "vmrun list falló")
    paths = set()
    for line in out.splitlines():
        line = line.strip()
        if line.lower().endswith(".vmx"):
            paths.add(Path(line))
    return paths


def list_vms(compact=False):
    machines = inventory()
    if not machines:
        return {} if compact else []
    running = running_vms()
    vms = []
    groups = {}
    for vmx in machines:
        state = "encendida" if vmx in running else "apagada"
        if compact:
            groups.setdefault(state, []).append(vmx.stem)
        else:
            vms.append({"nombre": vmx.stem, "estado": state})
    return groups if compact else vms


def states(names):
    """Resolve a batch with one inventory and a single, fresh vmrun list."""
    if not 1 <= len(names) <= 100 or not all(isinstance(n, str) and n.strip() for n in names):
        raise ValueError("Se requieren de 1 a 100 nombres o rutas .vmx.")
    lookup = None
    paths = {}
    for name in names:
        if name.lower().endswith(".vmx") and os.path.isfile(name):
            paths[name] = Path(name)
            continue
        if lookup is None:
            lookup = {}
            for path in inventory():
                lookup.setdefault(path.stem.casefold(), path)
        paths[name] = lookup.get(name.casefold())
    running = running_vms() if any(paths.values()) else set()
    return {name: "no encontrada" if path is None else "encendida" if path in running else "apagada"
            for name, path in paths.items()}


TOOLS = [
    {
        "name": "vm_list",
        "description": "List VMs. compact groups names by running state.",
        "inputSchema": {"type": "object", "properties": {"compact": {"type": "boolean", "default": COMPACT}},
                        "additionalProperties": False},
    },
    {
        "name": "vm_state",
        "description": "Fresh running state by VM name or .vmx path. Batch names for one vmrun call.",
        "inputSchema": {
            "type": "object",
            "properties": {"vm": {"anyOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"},
                                                                   "minItems": 1, "maxItems": 100}]}},
            "required": ["vm"],
        },
    },
    {
        "name": "vm_start",
        "description": "Start a VM. gui=false runs in background.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "vm": {"type": "string"},
                "gui": {"type": "boolean", "default": True},
            },
            "required": ["vm"],
        },
    },
    {
        "name": "vm_stop",
        "description": "Shut down via VMware Tools. hard cuts power immediately.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "vm": {"type": "string"},
                "hard": {"type": "boolean", "default": False},
            },
            "required": ["vm"],
        },
    },
    {
        "name": "vm_screenshot",
        "description": "Save guest screenshot; return PNG path.",
        "inputSchema": {
            "type": "object",
            "properties": {"vm": {"type": "string"}},
            "required": ["vm"],
        },
    },
    {
        "name": "vm_run_cmd",
        "description": "Run cmd.exe in Windows guest via VMware Tools. Requires guest credentials.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "vm": {"type": "string"},
                "cmd": {"type": "string"},
            },
            "required": ["vm", "cmd"],
        },
    },
]


def call_tool(name, args):
    """Ejecuta una herramienta y devuelve (texto, isError)."""
    vm = args.get("vm", "")

    if name == "vm_list":
        vms = list_vms(args.get("compact", COMPACT) is True)
        return json.dumps(vms, ensure_ascii=False, separators=(",", ":")), False

    if name == "vm_state":
        if isinstance(vm, list):
            return json.dumps(states(vm), ensure_ascii=False, separators=(",", ":")), False
        state = states([vm])[vm]
        if state == "no encontrada":
            return f"VM no encontrada: {vm}", True
        return state, False

    if name == "vm_start":
        vmx = find_vmx(vm)
        if not vmx:
            return f"VM no encontrada: {vm}", True
        flag = ["start", vmx] + (["nogui"] if not args.get("gui", True) else [])
        ok, out = vmrun(*flag)
        return (f"VM encendida: {vm}" if ok else f"error: {out}"), not ok

    if name == "vm_stop":
        vmx = find_vmx(vm)
        if not vmx:
            return f"VM no encontrada: {vm}", True
        ok, out = vmrun("stop", vmx, "hard" if args.get("hard") else "soft")
        return (f"VM apagada: {vm}" if ok else f"error: {out}"), not ok

    if name == "vm_screenshot":
        vmx = find_vmx(vm)
        if not vmx:
            return f"VM no encontrada: {vm}", True
        png = str(output_path(Path(vmx).stem + "-", "png"))
        ok, out = vmrun_guest("captureScreen", vmx, png)
        if ok and os.path.isfile(png) and os.path.getsize(png) > 8:
            return f"Screenshot guardado: {png}", False
        return f"error capturando pantalla: {out}", True

    if name == "vm_run_cmd":
        if not GUEST_USER or not GUEST_PASS:
            return ("runProgramInGuest requiere credenciales: define VMWARE_GUEST_USER y "
                    "VMWARE_GUEST_PASS al iniciar el servidor MCP"), True
        vmx = find_vmx(vm)
        if not vmx:
            return f"VM no encontrada: {vm}", True
        cmd = args.get("cmd", "")
        ok, out = vmrun_guest("runProgramInGuest", vmx, r"C:\Windows\System32\cmd.exe", "/d", "/c", cmd, timeout=300)
        if len(out) > 4000:
            path = output_path("", "txt")
            path.write_text(out, encoding="utf-8")
            out = out[:4000] + f"\nSalida completa local: {path}"
        return (out if ok else f"error: {out}"), not ok

    return f"herramienta desconocida: {name}", True


def handle(req):
    """Procesa una petición JSON-RPC y devuelve la respuesta (o None si es notificación)."""
    method = req.get("method")
    rid = req.get("id")
    params = req.get("params") or {}

    if method == "initialize":
        versions = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
        requested = params.get("protocolVersion")
        result = {
            "protocolVersion": requested if requested in versions else versions[0],
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "mcp-vmware", "version": "1.0.0"},
        }
    elif method == "notifications/initialized":
        return None
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        try:
            text, is_error = call_tool(name, args)
        except (ValueError, OSError) as e:
            text, is_error = str(e), True
        result = {
            "content": [{"type": "text", "text": text}],
            "isError": is_error,
        }
    else:
        if rid is None:
            return None
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"método no soportado: {method}"}}

    if rid is None:
        return None
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError as e:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(e)}}
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
            continue
        resp = handle(req)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False, separators=(",", ":")) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
