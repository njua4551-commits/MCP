// Integración local en Linux: node --test playwright-mcp/test-idle.mjs
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { existsSync, mkdtempSync, rmSync } from "node:fs";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createInterface } from "node:readline";
import { test } from "node:test";
import { setTimeout as wait } from "node:timers/promises";
import { fileURLToPath } from "node:url";
import { install } from "./idle-firefox.mjs";

test("las llamadas solapadas aplazan la limpieza y una página utilizada no se cierra", async t => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  let call, finish, collections = 0, closes = 0;
  const page = { url: () => "https://example.invalid/", isClosed: () => false,
    requestGC: async () => { collections++; } };
  const backend = { _browserContext: { pages: () => [page] }, dispose: async () => { closes++; } };
  const server = { setRequestHandler: (_, handle) => { call = handle; } };
  install(server, {}, () => backend, 100, async request => request.work);
  const slow = call({ params: { name: "browser_navigate" },
    work: new Promise(resolve => { finish = resolve; }) });
  const list = { params: { name: "browser_tabs", arguments: { action: "list" } } };
  await call(list);
  t.mock.timers.tick(200);
  await Promise.resolve();
  assert.equal(collections, 0);
  finish();
  await slow;
  t.mock.timers.tick(200);
  await Promise.resolve();
  assert.equal(collections, 1);
  page.url = () => "about:blank";
  await call(list);
  t.mock.timers.tick(200);
  await Promise.resolve();
  assert.equal(closes, 0);
});

test("Firefox: reposo, reapertura, tareas largas y datos de formulario", { timeout: 60_000 }, async (t) => {
  const dir = mkdtempSync(join(tmpdir(), "mcp-idle-"));
  const display = join(dir, "mcp-firefox");
  const web = createServer((req, res) => {
    res.setHeader("Content-Type", "text/html");
    res.end(`<input value="inicio"><script>
      document.querySelector("input").value = "sin guardar";
      window.marca = Math.random();
    </script>`);
  });
  web.listen(0, "127.0.0.1");
  await once(web, "listening");
  const child = spawn(process.execPath, [fileURLToPath(new URL("firefox-mcp.mjs", import.meta.url))], {
    cwd: dir, stdio: ["pipe", "pipe", "inherit"],
    env: { ...Object.fromEntries(Object.entries(process.env).filter(([key]) =>
      !key.startsWith("PLAYWRIGHT_MCP_") || key === "PLAYWRIGHT_MCP_CLI")),
      XDG_RUNTIME_DIR: dir, PLAYWRIGHT_USER_DATA_DIR: join(dir, "perfil"), PLAYWRIGHT_FIREFOX_IDLE_MS: "800" },
  });
  t.after(async () => {
    web.close();
    child.stdin.end();
    if (child.exitCode === null && !child.signalCode) await once(child, "exit");
    rmSync(dir, { recursive: true, force: true });
  });
  const lines = createInterface({ input: child.stdout })[Symbol.asyncIterator]();
  let id = 0;
  async function rpc(method, params, notify = false) {
    const request = { jsonrpc: "2.0", method, params };
    if (!notify) request.id = ++id;
    child.stdin.write(JSON.stringify(request) + "\n");
    if (notify) return;
    while (true) {
      const { value, done } = await lines.next();
      assert.ok(!done, "El servidor terminó antes de responder");
      const { id: responseId, result, error } = JSON.parse(value);
      if (responseId !== request.id) continue;
      assert.ok(!error && !result.isError, JSON.stringify(error ?? result.content));
      return result;
    }
  }
  const call = async (name, args) => (await rpc("tools/call", { name, arguments: args })).content[0].text;
  await rpc("initialize", { protocolVersion: "2025-06-18", capabilities: {},
    clientInfo: { name: "test-idle", version: "1" } });
  await rpc("notifications/initialized", {}, true);
  assert.ok((await rpc("tools/list", {})).tools.some(tool => tool.name === "browser_tabs"));
  assert.ok(!existsSync(display));
  assert.match(await call("browser_tabs", { action: "list" }), /about:blank/);
  assert.ok(existsSync(display));
  for (let i = 0; i < 100 && existsSync(display); i++) await wait(100);
  assert.ok(!existsSync(display), "La instancia vacía no se liberó");

  await call("browser_navigate", { url: `http://127.0.0.1:${web.address().port}/` });
  const state = () => call("browser_evaluate", {
    function: `() => [window.marca, document.querySelector("input").value]`,
  });
  const before = await state();
  assert.match(before, /sin guardar/);
  await call("browser_wait_for", { time: 1.5 });
  await wait(1600);
  assert.ok(existsSync(display));
  assert.equal(await state(), before);
});
