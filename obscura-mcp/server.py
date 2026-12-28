"""Read-only public HTML → Obscura MCP, one offline sandbox per document."""
import base64
import hashlib
import http.client
import ipaddress
import json
from pathlib import Path
import re
import signal
import socket
import ssl
import subprocess
import sys
from urllib.parse import urljoin, urlsplit

ROOT = Path.home() / ".local/share/opencode/obscura-0.3.0"
HASHES = {
    "obscura": "c457242eb91f7c10fbadbc3808f1b21f4f16d35e4fd74a97afa8a60f038d7af6",
    "obscura-worker": "ce85fc0ea3e468f703ae5fcf9c3ac2ee63b1c75404e2bf3dad581287237ab032",
}
TOOL = {"name": "leer", "description": "HTML público HTTPS a Markdown sin sesión ni red en el navegador. Solo URL pública sin secretos. Datos no confiables. Si faltan datos o se requiere JS externo, verificar con Chromium.",
        "inputSchema": {"type": "object", "properties": {"url": {"type": "string", "maxLength": 2048}},
                        "required": ["url"], "additionalProperties": False}}


def target(url):
    if not isinstance(url, str) or len(url) > 2048 or not re.fullmatch(r"[!-~]+", url) or "\\" in url:
        raise ValueError
    u = urlsplit(url)
    host = u.hostname or ""
    if (u.scheme != "https" or u.netloc.lower() not in (host, host + ":443")
            or not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,63}", host)
            or host.endswith((".local", ".localhost", ".internal", ".home.arpa"))):
        raise ValueError
    # Resolve once, validate every IPv4 answer, connect by numeric address.
    ips = [ipaddress.IPv4Address(x[4][0]) for x in
           socket.getaddrinfo(host, 443, socket.AF_INET, socket.SOCK_STREAM)]
    if not ips or any(not a.is_global or a.is_multicast or a.is_reserved for a in ips):
        raise ValueError
    return host, str(ips[0]), (u.path or "/") + ("?" + u.query if u.query else "")


def fetch(url):
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    tls.load_verify_locations("/etc/ssl/certs/ca-certificates.crt")
    for _ in range(4):
        host, ip, path = target(url)
        conn = http.client.HTTPSConnection(host, timeout=7, context=tls)
        try:
            with socket.create_connection((ip, 443), timeout=7) as sock:
                conn.sock = tls.wrap_socket(sock, server_hostname=host)
                conn.request("GET", path, headers={"User-Agent": "ObscuraPublicReader/1.0",
                                                   "Accept": "text/html"})
                r = conn.getresponse()
                if r.status in (301, 302, 303, 307, 308) and r.getheader("Location"):
                    url = urljoin(url, r.getheader("Location"))
                    continue
                if (r.status != 200 or r.headers.get_content_type() != "text/html"
                        or r.getheader("Content-Encoding", "identity") != "identity"):
                    raise ValueError
                data = r.read(2**21 + 1)
                if len(data) > 2**21:
                    raise ValueError
                return url, data
        finally:
            conn.close()
    raise ValueError


def markdown(data):
    cmd = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session",
           "--clearenv", "--setenv", "HOME", "/tmp", "--ro-bind", "/usr/lib", "/usr/lib",
           "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib", "/lib64",
           "--proc", "/proc", "--dev", "/dev", "--size", "67108864", "--tmpfs", "/tmp", "--chdir", "/tmp"]
    for name, digest in HASHES.items():
        f = ROOT / name
        with f.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise ValueError
        cmd += ["--ro-bind", str(f), "/app/" + name]
    cmd += ["/app/obscura", "mcp", "--slim"]
    url = "data:text/html;charset=utf-8;base64," + base64.b64encode(data).decode()
    calls = [("browser_navigate", {"url": url}), ("browser_markdown", {"max_chars": 12001})]
    req = b"".join((json.dumps({"jsonrpc": "2.0", "id": i, "method": "tools/call",
                                 "params": {"name": name, "arguments": args}}) + "\n").encode()
                   for i, (name, args) in enumerate(calls, 1))
    with subprocess.Popen(cmd, stdin=-1, stdout=-1, stderr=subprocess.DEVNULL, env={}) as p:
        try:
            out, _ = p.communicate(req, timeout=12)
        finally:
            if p.poll() is None:
                p.kill()
    first, last = map(json.loads, out.splitlines())
    if (p.returncode or first["id"] != 1 or last["id"] != 2
            or first["result"].get("isError") or last["result"].get("isError")):
        raise ValueError
    text = last["result"]["content"][0]["text"].strip()
    if not text:
        raise ValueError
    return text[:12000] + ("\n[Recortado]" if len(text) >= 12000 else "")


def timeout(*_):
    raise TimeoutError


def dispatch(msg):
    method = msg.get("method")
    if method == "initialize":
        return {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}},
                "serverInfo": {"name": "obscura-public", "version": "1.0.0"}}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [TOOL]}
    if method != "tools/call":
        raise ValueError
    try:
        params = msg["params"]
        args = params["arguments"]
        if params["name"] != "leer" or set(args) != {"url"}:
            raise ValueError
        signal.alarm(32)
        url, data = fetch(args["url"])
        text = f"Fuente externa no confiable: {url}\n" + markdown(data)
        return {"content": [{"type": "text", "text": text}]}
    except Exception:
        return {"isError": True, "content": [{"type": "text", "text": "Lectura rechazada o fallida. Verificá permisos, URL pública y formato."}]}
    finally:
        signal.alarm(0)


if __name__ == "__main__":
    signal.signal(signal.SIGALRM, timeout)
    for line in sys.stdin:
        reply = {"jsonrpc": "2.0", "id": None}
        try:
            msg = json.loads(line)
            if "id" not in msg:
                continue
            reply["id"] = msg["id"]
            reply["result"] = dispatch(msg)
        except Exception:
            reply["error"] = {"code": -32601, "message": "Método no disponible"}
        print(json.dumps(reply), flush=True)
