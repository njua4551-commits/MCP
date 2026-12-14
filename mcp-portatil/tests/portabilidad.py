"""Pruebas del kit desde fuera de su carpeta. Python 3.11+, Node 22+ y npm ci."""
import importlib.util
import json
import os
from pathlib import Path
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import Mock
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


KIT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
WINDOWS = "windows-sistema" if sys.platform == "win32" else "windows-vm"
DEFAULTS = {"playwright", "cisco-packet-tracer", "vmware", WINDOWS}


def cli(*args, env=None, script=KIT / "mcp.mjs", check=True):
    result = subprocess.run([NODE, script, *args], cwd=tempfile.gettempdir(), encoding="utf-8",
                            env={**os.environ, **(env or {})}, capture_output=True, timeout=90)
    if check and result.returncode:
        raise AssertionError(result.stderr[-1500:])
    return result


class Guest(BaseHTTPRequestHandler):
    """Invitado MCP de prueba en loopback; no accede a ninguna VM."""
    def log_message(self, *_):
        pass

    def do_POST(self):
        if self.headers.get("Authorization") != "Bearer " + self.server.token:
            self.send_error(401)
            return
        msg = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if "id" not in msg:
            self.send_response(202)
            self.end_headers()
            return
        if msg["method"] == "initialize":
            result = {"protocolVersion": msg["params"]["protocolVersion"], "capabilities": {"tools": {}},
                      "serverInfo": {"name": "invitado-de-prueba", "version": "1"}}
        elif msg["method"] == "tools/list":
            result = {"tools": [{"name": "list_dir", "inputSchema": {
                "type": "object", "properties": {"path": {"type": "string"}}}}]}
        elif msg["method"] == "tools/call" and msg["params"]["name"] == "list_dir":
            if msg["params"]["arguments"] != {"path": "demo"}:
                self.send_error(400)
                return
            text = json.dumps([{"name": "a", "type": "file", "size": 42}, {"name": "b", "error": "denied"}])
            result = {"content": [{"type": "text", "text": text}], "structuredContent": {"result": text}}
        elif msg["method"] == "tools/call" and msg["params"]["name"] == "echo":
            result = {"content": [{"type": "text", "text": msg["params"]["arguments"]["text"]}]}
        else:
            self.send_error(400)
            return
        body = json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class Portabilidad(unittest.TestCase):
    def test_configuraciones_y_rutas_con_espacios(self):
        with tempfile.TemporaryDirectory(prefix="kit MCP ") as directory:
            for name in ["mcp.mjs", "native.mjs"]:
                shutil.copy(KIT / name, directory)
            script = (Path(directory) / "mcp.mjs").resolve()
            cfg = lambda *args: cli("config", *args, script=script).stdout
            self.assertEqual(set(json.loads(cfg())["mcp"]["servers"]), DEFAULTS)
            platform = {"linux": "linux", "win32": "windows"}.get(sys.platform)
            desktops = {f"{platform}-real", f"{platform}-virtual"} if platform else {"desktop"}
            suite = json.loads(cfg("opencode", "all"))["mcp"]["servers"]
            self.assertEqual(set(suite), DEFAULTS | {"github"} | desktops)
            self.assertTrue(all(s["disabled"] and s["codemode"] for s in suite.values()))
            ids = ["desktop", "vmware-visual-mcp", "windows-vm", "github"]
            opencode = json.loads(cfg("opencode", *ids))["mcp"]["servers"]
            generic = json.loads(cfg("json", *ids))["mcpServers"]
            vscode = json.loads(cfg("vscode", *ids))["servers"]
            codex = tomllib.loads(cfg("codex", *ids))["mcp_servers"]
            for id in ids:
                expected = [str(script), "serve", id]
                node = opencode[id]["command"][0]
                self.assertTrue(Path(node).is_absolute())
                self.assertEqual(opencode[id]["command"][1:], expected)
                for settings in [generic, vscode, codex]:
                    self.assertEqual([settings[id]["command"], *settings[id]["args"]], [node, *expected])
            self.assertIn("MCP_GUEST_TOKEN_FILE", codex["windows-vm"]["env_vars"])
            self.assertIn("MCP_GITHUB_TOKEN_FILE", codex["github"]["env_vars"])
            aliases = cfg("json", "guest-vmware-mcp", "windows-control-mcp", "cisco-pt-mcp", "cisco-packet-tracer")
            self.assertEqual(set(json.loads(aliases)["mcpServers"]), {WINDOWS, "cisco-packet-tracer"})

    def test_catalogo_vmware_y_versiones_mcp(self):
        for version in ["2024-11-05", "2025-11-25"]:
            msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": version}},
                    {"jsonrpc": "2.0", "method": "notifications/initialized"},
                    {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}]
            result = subprocess.run([NODE, KIT / "mcp.mjs", "serve", "vmware"],
                                    env={**os.environ, "MCP_PYTHON": sys.executable}, text=True,
                                    input="".join(json.dumps(m) + "\n" for m in msgs),
                                    capture_output=True, timeout=30, check=True)
            init, tools = [json.loads(line)["result"] for line in result.stdout.splitlines()]
            self.assertEqual(init["protocolVersion"], version)
            self.assertIn("vm_list", {t["name"] for t in tools["tools"]})

    def test_vmware_consulta_unica_y_estado_fresco(self):
        spec = importlib.util.spec_from_file_location("vmware", KIT / "vmware/server.py")
        vm = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(vm)
        with tempfile.TemporaryDirectory(prefix="VMs MCP ") as directory:
            vm.VMS_DIR = Path(directory)
            a = vm.VMS_DIR / "Uno" / "A.vmx"
            a.parent.mkdir()
            a.touch()
            (vm.VMS_DIR / "B.vmx").touch()
            vm.vmrun = Mock(side_effect=[(True, str(a)), (True, ""), (True, str(a))])
            result, error = vm.call_tool("vm_state", {"vm": ["a", "B", "C"]})
            self.assertFalse(error)
            self.assertEqual(json.loads(result), {"a": "encendida", "B": "apagada", "C": "no encontrada"})
            vm.vmrun.assert_called_once_with("list", timeout=30)
            self.assertEqual(vm.call_tool("vm_state", {"vm": str(a)}), ("apagada", False))
            grouped, _ = vm.call_tool("vm_list", {"compact": True})
            self.assertEqual(json.loads(grouped), {"encendida": ["A"], "apagada": ["B"]})

    def test_campos_github_sin_red(self):
        subprocess.run([NODE, KIT / "tests/remote.mjs"], check=True, timeout=15)

    def test_estado_del_puente_cisco_sin_packet_tracer(self):
        result = cli("call", "cisco-packet-tracer", "pt_status", env={"PT_MCP_PORT": "0"})
        status = json.loads(json.loads(result.stdout)["content"][0]["text"])
        self.assertTrue(status["listening"])
        self.assertFalse(status["packetTracerConnected"])

    def test_invitado_http_a_stdio(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Guest)
        server.token = secrets.token_urlsafe(32)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            env = {"MCP_GUEST_URL": f"http://127.0.0.1:{server.server_port}/mcp", "MCP_GUEST_TOKEN": server.token}
            result = cli("call", "windows-vm", "echo", '{"text":"prueba"}', env=env)
            self.assertEqual(json.loads(result.stdout)["content"][0]["text"], "prueba")
            for options in [{"path": "demo"}, {"path": "demo", "compact": False}]:
                response = cli("call", "windows-vm", "list_dir", json.dumps(options), env=env)
                data = json.loads(response.stdout)
                text = data["content"][0]["text"]
                self.assertEqual(data["structuredContent"]["result"], text)
                first, second = json.loads(text)
                self.assertEqual("size" in first, "compact" in options)
                self.assertEqual(second, {"name": "b", "error": "denied"})
            env = {"GUEST_MCP_URL": env["MCP_GUEST_URL"], "GUEST_MCP_TOKEN": server.token,
                   "MCP_GUEST_URL": "", "MCP_GUEST_TOKEN": "", "MCP_GUEST_TOKEN_FILE": "", "MCP_GUEST_DIR": ""}
            self.assertIn("anterior", cli("call", "windows-control-mcp", "echo", '{"text":"anterior"}', env=env).stdout)
            env["MCP_GUEST_URL"] = env["GUEST_MCP_URL"]
            rejected = cli("serve", "windows-vm", env=env, check=False)
            self.assertNotEqual(rejected.returncode, 0, "No reutilizar el token de otro perfil")
        finally:
            server.shutdown()
            server.server_close()

    @unittest.skipUnless(os.getenv("MCP_TEST_NATIVE"), "requiere el controlador de escritorio de este sistema")
    def test_catalogo_escritorio_nativo(self):
        names = [n.lower() for n in json.loads(cli("list-names", "desktop").stdout)]
        expected = {"linux": "get_app_state", "win32": "snapshot", "darwin": "see"}[sys.platform]
        self.assertIn(expected, names)

    def test_vmware_visual(self):
        if sys.platform != "win32":
            result = cli("serve", "vmware-visual-mcp", check=False)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Windows", result.stderr)
        elif os.getenv("MCP_TEST_NATIVE"):
            env = {"MCP_PYTHON": sys.executable}
            self.assertIn("list_windows", json.loads(cli("list-names", "vmware-visual-mcp", env=env).stdout))
        else:
            self.skipTest("requiere las dependencias visuales de Windows")

    @unittest.skipUnless(os.getenv("MCP_TEST_BROWSER"), "requiere Chromium de Playwright")
    def test_navegador_real(self):
        result = cli("call", "playwright", "browser_navigate", '{"url":"about:blank"}', check=False)
        self.assertEqual(result.returncode, 0, (result.stderr or result.stdout)[:2500])
        reply = json.loads(result.stdout)
        self.assertFalse(reply.get("isError"))
        self.assertIn("about:blank", str(reply["content"]))

    def test_http_requiere_token(self):
        result = cli("http", "vmware", env={"MCP_PROXY_AUTH_TOKEN": ""}, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("MCP_PROXY_AUTH_TOKEN", result.stderr)

    @unittest.skipUnless(sys.platform == "win32" and os.getenv("MCP_TEST_NATIVE"), "requiere el servicio Windows")
    def test_servicio_real_windows(self):
        # Sin red ni token, el mismo código ofrece MCP local en la sesión del usuario.
        with tempfile.TemporaryDirectory(prefix="control stdio ") as local:
            env = {"WINDOWS_CONTROL_HOME": local, "MCP_WINDOWS_PYTHON": sys.executable,
                   "USERPROFILE": local, "MCP_GUEST_URL": "", "GUEST_MCP_URL": ""}
            reply = json.loads(cli("call", "windows-sistema", "get_system_info", '{"quick":true}', env=env).stdout)
            self.assertIn("session_id", json.loads(reply["content"][0]["text"]))
            self.assertFalse((Path(local) / "token.txt").exists())
        with tempfile.TemporaryDirectory(prefix="invitado MCP ") as directory, socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
            sock.close()
            token = secrets.token_urlsafe(32)
            (Path(directory) / "token.txt").write_text(token, encoding="utf-8")
            env = {**os.environ, "WINDOWS_CONTROL_HOME": directory, "WINDOWS_CONTROL_HOST": "127.0.0.1",
                   "WINDOWS_CONTROL_PORT": str(port), "WINDOWS_CONTROL_SHARED_EVIDENCE": directory}
            proc = subprocess.Popen([sys.executable, KIT.parent / "windows-control-mcp/server.py"], env=env)
            try:
                base = f"http://127.0.0.1:{port}"
                deadline = time.monotonic() + 40
                while time.monotonic() < deadline and proc.poll() is None:
                    try:
                        with urlopen(base + "/health", timeout=2) as response:
                            self.assertEqual(json.load(response)["status"], "ok")
                        break
                    except URLError:
                        time.sleep(0.2)
                else:
                    self.fail("No arrancó el servicio en Windows")
                guest = {"MCP_GUEST_URL": base + "/mcp", "MCP_GUEST_TOKEN": token}
                names = cli("list-names", "windows-vm", env=guest)
                self.assertIn("get_system_info", json.loads(names.stdout))
                for index in range(61):
                    (Path(directory) / f"test-{index:02d}.txt").touch()
                def files(**options):
                    args = {"path": directory, "name_filter": "TEST-", **options}
                    output = cli("call", "windows-vm", "list_dir", json.dumps(args), env=guest)
                    return json.loads(json.loads(output.stdout)["content"][0]["text"])
                page = files()
                self.assertEqual((page["total"], len(page["items"]), page["next_offset"]), (61, 60, 60))
                last = files(offset=page["next_offset"])
                self.assertIsNone(last["next_offset"])
                self.assertEqual(last["items"], [{"name": "test-60.txt", "type": "file"}])
                full = files(compact=False)
                self.assertEqual(len(full), 61)
                self.assertIn("size", full[0])
            finally:
                proc.terminate()
                proc.wait(timeout=10)

    @unittest.skipUnless(os.getenv("MCP_TEST_HTTP"), "requiere uvx y mcp-proxy")
    def test_http_exige_bearer_y_publica_catalogo(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        token = secrets.token_urlsafe(32)
        env = {**os.environ, "MCP_PROXY_AUTH_TOKEN": token, "MCP_PYTHON": sys.executable}
        base = f"http://127.0.0.1:{port}"
        with tempfile.TemporaryFile() as log:
            proc = subprocess.Popen([NODE, KIT / "mcp.mjs", "http", "vmware", str(port)],
                                    env=env, stdout=log, stderr=log, start_new_session=os.name != "nt")
            try:
                deadline = time.monotonic() + 120
                while time.monotonic() < deadline:
                    if proc.poll() is not None:
                        log.seek(0)
                        self.fail(log.read().decode(errors="replace")[-1200:])
                    try:
                        with urlopen(base + "/healthz", timeout=2):
                            self.fail("El servicio aceptó una petición sin token")
                    except HTTPError as error:
                        with error:
                            self.assertEqual(error.code, 401)
                        break
                    except URLError:
                        time.sleep(0.15)
                else:
                    self.fail("El servicio HTTP no arrancó")
                bad = Request(base + "/mcp", data=b"{}", headers={"Authorization": "Bearer incorrecto"})
                with self.assertRaises(HTTPError) as denied:
                    urlopen(bad, timeout=3)
                with denied.exception as response:
                    self.assertEqual(response.code, 401)
                headers = {"Authorization": "Bearer " + token, "Accept": "application/json, text/event-stream",
                           "Content-Type": "application/json"}

                def post(message):
                    req = Request(base + "/mcp", data=json.dumps({"jsonrpc": "2.0", **message}).encode(), headers=headers)
                    with urlopen(req, timeout=25) as response:
                        if session := response.headers.get("Mcp-Session-Id"):
                            headers["Mcp-Session-Id"] = session
                        if response.status == 202:
                            return
                        if "text/event-stream" in response.headers.get("Content-Type", ""):
                            return json.loads(next(line[5:] for line in response if line.startswith(b"data:")))["result"]
                        return json.load(response)["result"]

                init = post({"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25",
                             "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}}})
                headers["MCP-Protocol-Version"] = init["protocolVersion"]
                post({"method": "notifications/initialized"})
                tools = post({"id": 2, "method": "tools/list"})
                self.assertIn("vm_list", {t["name"] for t in tools["tools"]})
            finally:
                if proc.poll() is None:
                    if os.name == "nt":
                        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
                    else:
                        os.killpg(proc.pid, signal.SIGTERM)
                    proc.wait(timeout=15)


if __name__ == "__main__":
    unittest.main(verbosity=2)
