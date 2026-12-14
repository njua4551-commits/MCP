"""Prueba real y opcional con dos sesiones, dos conexiones y escritorios X11 o Win32."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
from pathlib import Path
import secrets
import subprocess
import sys

WINDOWS = sys.platform == "win32"
PREFIX = "wv-" if WINDOWS else "lv-"


@contextmanager
def client():
    command = [sys.executable, "-X", "utf8", str(Path(__file__).with_name("workspace-mcp.py"))]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf-8") as child:
        seq = 0

        def request(method, params):
            nonlocal seq
            seq += 1
            print(json.dumps(dict(jsonrpc="2.0", id=seq, method=method, params=params)),
                  file=child.stdin, flush=True)
            for line in child.stdout:
                reply = json.loads(line)
                if reply.get("id") == seq:
                    if "error" in reply:
                        raise ValueError(reply["error"]["message"])
                    return reply["result"]
            raise RuntimeError("MCP closed")

        def call(session, tool, **args):
            reply = request("tools/call", {"name": "workspace_" + tool, "arguments": args,
                                           "_meta": {"ai.opencode/sessionID": session}})
            assert not reply.get("isError"), reply["content"][0]["text"]
            data = reply["structuredContent"]
            assert json.loads(reply["content"][0]["text"]) == data
            return data

        request("initialize", dict(protocolVersion="2025-06-18", capabilities={},
                                   clientInfo=dict(name="isolation", version="1")))
        print('{"jsonrpc":"2.0","method":"notifications/initialized"}', file=child.stdin, flush=True)
        yield call


def check(**args):
    a, b = ("ses_" + secrets.token_hex(16) for _ in range(2))
    with client() as left, client() as right, ThreadPoolExecutor(2) as pool:
        pairs = [(left, a), (right, b)]
        starts = [pool.submit(call, session, "start", purpose="Isolation test",
                              acknowledge_hidden_workspace=True, **args) for call, session in pairs]
        try:
            x, y = [job.result() if WINDOWS else job.result()["status"] for job in starts]
            assert x["id"].startswith(PREFIX) and y["id"].startswith(PREFIX)
            surface = "desktop" if WINDOWS else "display"
            assert x[surface] != y[surface] and x["id"] != y["id"]
            # Dos sesiones por el mismo MCP, luego reconexión desde el otro.
            for session, status, pos in [(a, x, 120), (b, y, 260)]:
                assert [w["id"] for w in left(session, "list")["workspaces"]] == [status["id"]]
                if WINDOWS:
                    left(session, "set_clipboard", text=f"Prueba {pos}", **args)
                else:
                    left(session, "move_pointer", x=pos, y=pos, **args)
            if WINDOWS:
                assert right(a, "get_clipboard", **args)["text"] == "Prueba 120"
                assert right(b, "get_clipboard", **args)["text"] == "Prueba 260"
            else:
                assert right(a, "pointer", **args)["pointer"]["x"] == 120
                assert right(b, "pointer", **args)["pointer"]["x"] == 260
            try:
                left(a, "stop", id=y["id"])
            except ValueError as exc:
                assert "another session" in str(exc)
            else:
                raise AssertionError("Cross-session stop accepted")
            right(a, "stop", id=x["id"])
            assert left(b, "list")["workspaces"][0]["live"] if WINDOWS else left(b, "status", **args)["status"]["ready"]
        finally:
            for job, (call, session) in zip(starts, pairs):
                if job.exception() is None:
                    own = (job.result() if WINDOWS else job.result()["status"])["id"]
                    if own.startswith(PREFIX) and any(ws["id"] == own and ws["live" if WINDOWS else "running"]
                                                      for ws in call(session, "list")["workspaces"]):
                        call(session, "stop", id=own)


if __name__ == "__main__":
    check()
    check(id="trabajo")
    print("OK: default and named desktops")
