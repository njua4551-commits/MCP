import assert from "node:assert/strict";
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir, homedir } from "node:os";
import { createRequire } from "node:module";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { createServer } from "node:http";
import { once } from "node:events";
import { Turns, capacity } from "./turns.mjs";

for (const [gib, chromium, readers] of [[1,1,1], [2,2,2], [4,4,6]]) {
  assert.equal(capacity(4, gib * 1048576), chromium);
  assert.equal(capacity(6, gib * 1048576), readers);
}

const require = createRequire(process.env.PLAYWRIGHT_MCP_CLI ??
  join(homedir(), ".local/share/opencode/mcp-portatil/node_modules/@playwright/mcp/cli.js"));
const { Client } = require("@modelcontextprotocol/sdk/client/index.js");
const { StdioClientTransport } = require("@modelcontextprotocol/sdk/client/stdio.js");
const dir = await mkdtemp(join(tmpdir(), "pw-turns-"));
const policy = join(dir, "sessions.json");
const clients = [];
async function start() {
  const client = new Client({ name: "test", version: "1" });
  clients.push(client);
  await client.connect(new StdioClientTransport({ command: process.execPath,
    args: [fileURLToPath(new URL("./shared.mjs", import.meta.url))],
    env: { ...process.env, XDG_RUNTIME_DIR: dir, PLAYWRIGHT_SESSION_FILE: policy,
      PLAYWRIGHT_USER_DATA_DIR: join(dir, "fake-profile") } }));
  return client;
}
const http = createServer((req, res) => {
  res.setHeader("Content-Type", "text/html");
  res.end("<title>fixture</title><button>Prueba</button>");
});
http.listen(0, "127.0.0.1");
await once(http, "listening");
const url = `http://127.0.0.1:${http.address().port}/`;
const call = (client, id, name, args = {}) => client.callTool({
  name, arguments: args, _meta: { "ai.opencode/sessionID": id },
});
const turn = (client, id, action, wait_ms = 2000) =>
  call(client, id, "browser_turn", { action, wait_ms });
function ok(result) {
  assert(!result.isError, result.content[0]?.text);
  return result.content.map(t => t.text).join("");
}
try {
  const pool = new Turns(() => 1, 20);
  await pool.acquire(1, "chromium", 50);
  const ctrl = new AbortController();
  const canceled = pool.acquire(2, "chromium", 100, ctrl.signal);
  ctrl.abort();
  await assert.rejects(canceled, /cancelado/);
  await pool.acquire(3, "chromium", 300);
  assert.equal(pool.stats(1).current, null);
  await pool.release(3);

  const [a, b] = await Promise.all([start(), start()]);
  const { tools } = await a.listTools();
  console.log(tools.map(t => t.name).join(" "));
  assert(tools.some(t => t.name === "browser_turn"));
  assert(tools.some(t => t.name === "browser_buscar_social"));
  assert((await call(a,"no-sales","browser_buscar_social",{accion:"abrir"})).isError);
  assert.equal(tools.filter(t => t.name === "obscura_leer").length, 1);
  assert((await a.callTool({name:"obscura_leer", arguments:{url}})).isError);
  assert((await call(a, "a", "obscura_leer", {url:"https://127.0.0.1/"})).isError);
  assert((await call(a, "a", "obscura_leer", {url, cookies:"no"})).isError);
  // Even rejected URLs must reach the isolated reader, not lose the race
  // against another session or a parallel call in the same session.
  const batch = await Promise.all(Array.from({length: 10}, (_, i) =>
    call(i % 2 ? a : b, `reader-${i % 4}`, "obscura_leer", {url:"https://127.0.0.1/"})));
  assert.equal(batch.filter(r => r.isError && /Lectura rechazada/.test(r.content[0].text)).length, 10);
  assert.equal(JSON.parse(ok(await turn(a, "a", "status"))).current, null);
  assert(!tools.some(t => /unsafe|browser_close/.test(t.name)));
  assert((await a.callTool({ name: "browser_turn", arguments: { action: "status" } })).isError);
  assert((await turn(a, "a", "invalid")).isError);
  assert((await call(a, "a", "browser_snapshot")).isError);
  assert((await turn(a, "a", "firefox")).isError);
  await writeFile(policy, "{");
  assert((await turn(a, "a", "firefox")).isError);
  await writeFile(policy, JSON.stringify(["a", "b", "leaving", "next"]));
  assert((await turn(a, "other", "firefox")).isError);
  ok(await turn(a, "other", "chromium"));
  ok(await turn(a, "other", "release"));
  ok(await turn(a, "a", "firefox"));
  assert((await call(a, "a", "browser_navigate", { url })).isError);
  ok(await call(a, "a", "browser_tabs", { action: "list" }));
  ok(await call(a, "a", "browser_tabs", { action: "select", index: 0 }));
  ok(await call(a, "a", "browser_navigate", { url }));
  ok(await call(a, "a", "browser_evaluate", { function: `() => document.cookie="login=fixture"` }));
  ok(await turn(a, "a", "hold"));
  assert((await turn(b, "b", "firefox", 0)).isError);
  ok(await turn(a, "a", "resume"));
  const waiting = turn(b, "b", "firefox");
  ok(await turn(a, "a", "release"));
  ok(await waiting);
  assert((await call(b, "b", "browser_snapshot")).isError);
  ok(await call(b, "b", "browser_tabs", { action: "list" }));
  ok(await call(b, "b", "browser_tabs", { action: "select", index: 0 }));
  assert.match(ok(await call(b, "b", "browser_evaluate", { function: "() => document.cookie" })), /login=fixture/);
  ok(await turn(b, "b", "release"));
  const { limit, readerLimit } = JSON.parse(ok(await turn(a, "a", "chromium")));
  assert.equal(readerLimit, capacity(6));
  assert.equal(limit, capacity(4));
  const actors = [[a,"a"], [a,"b"], [b,"a"], [b,"b"]].slice(0, limit);
  for (const [client, id] of actors) ok(await turn(client, id, "chromium"));
  assert((await turn(b, "full", "chromium", 0)).isError);
  const reads = Promise.all(Array.from({length: readerLimit}, (_, i) =>
    call(a, `parallel-${i}`, "obscura_leer", {url:"https://127.0.0.1/"})));
  await Promise.all(actors.map(async ([client, id], i) => {
    ok(await call(client, id, "browser_navigate", { url }));
    const value = ok(await call(client, id, "browser_evaluate", {
      function: `() => {localStorage.test="slot${i}"; document.cookie="test=slot${i}"; return document.title}` }));
    assert.match(value, /fixture/);
  }));
  assert((await reads).every(r => r.isError && /Lectura rechazada/.test(r.content[0].text)));
  for (const [i, [client, id]] of actors.entries()) {
    const value = ok(await call(client, id, "browser_evaluate", {
      function: "() => localStorage.test + ' ' + document.cookie" }));
    assert.match(value, new RegExp(`slot${i} test=slot${i}`));
  }
  for (const [client, id] of actors) ok(await turn(client, id, "release"));
  ok(await turn(a, "a", "chromium"));
  ok(await call(a, "a", "browser_navigate", { url }));
  assert.match(ok(await call(a, "a", "browser_evaluate", {
    function: "() => [document.cookie,localStorage.length].join(':')" })), /:0/);
  ok(await turn(a, "a", "release"));
  ok(await turn(b, "leaving", "firefox"));
  await b.close();
  ok(await turn(a, "next", "firefox"));
  ok(await turn(a, "next", "release"));
  console.log(`OK: ${actors.length} isolated contexts, queue, cancellation, expiry, release`);
} finally {
  http.close();
  await Promise.allSettled(clients.map(client => client.close()));
  // Wait for the isolated coordinator's lock before deleting its runtime.
  const { execFileSync } = await import("node:child_process");
  execFileSync("flock", ["-w", "23", join(dir, "oc-playwright/lock"), "true"]);
  await rm(dir, { recursive: true, force: true });
}
