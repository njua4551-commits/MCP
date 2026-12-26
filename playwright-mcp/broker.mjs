import { createRequire } from "node:module";
import { createServer } from "node:net";
import { fileURLToPath } from "node:url";
import { homedir } from "node:os";
import { dirname, join } from "node:path";
import { mkdtemp, rm, readFile } from "node:fs/promises";
import { Turns } from "./turns.mjs";

process.umask(0o077);
const path = process.argv[2];
const cli = process.env.PLAYWRIGHT_MCP_CLI ??
  join(homedir(), ".local/share/opencode/mcp-portatil/node_modules/@playwright/mcp/cli.js");
const require = createRequire(cli);
const sdk = module => require(`@modelcontextprotocol/sdk/${module}.js`);
const { Server } = sdk("server/index");
const { Client } = sdk("client/index");
const { InMemoryTransport } = sdk("inMemory");
const { StdioServerTransport } = sdk("server/stdio");
const { StdioClientTransport } = sdk("client/stdio");
const { CallToolRequestSchema, ListToolsRequestSchema } = sdk("types");
const { createConnection } = require("@playwright/mcp");
const { chromium } = require("playwright");
const info = { name: "playwright-turns", version: "1.0.0" };
const config = { browser: { isolated: false, browserName: "chromium" },
  snapshot: { mode: "none" }, codegen: "none", console: { level: "error" } };
const turns = new Turns();
const policy = process.env.PLAYWRIGHT_SESSION_FILE ||
  join(homedir(), ".config/opencode/firefox-sessions.json");
let restricted = Boolean(process.env.PLAYWRIGHT_SESSION_FILE);
async function firefoxAllowed(id) {
  try {
    const raw = await readFile(policy, "utf8");
    restricted = true;
    const ids = JSON.parse(raw);
    return Array.isArray(ids) && ids.every(x => typeof x === "string") && ids.includes(id);
  } catch (error) {
    if (!restricted && error.code === "ENOENT") return true;
    return false;
  }
}
const text = (value, isError = false) => ({ isError, content: [
  { type: "text", text: typeof value === "string" ? value : JSON.stringify(value) }] });

async function inMemory(options, getter) {
  const client = new Client(info);
  const [a, b] = InMemoryTransport.createLinkedPair();
  const backend = await createConnection(options, getter);
  await backend.connect(a);
  await client.connect(b);
  return client;
}
const catalog = await inMemory(config, async () => { throw Error("Solo catálogo"); });
const { tools } = await catalog.listTools();
await catalog.close();
// A Node callback can reach other contexts through page.context().browser().
const blocked = new Set(["browser_run_code_unsafe", "browser_close", "browser_install"]);
const available = tools.filter(t => !blocked.has(t.name));
const actions = ["status", "chromium", "firefox", "hold", "resume", "release"];
const turn = {
  name: "browser_turn",
  description: "Required before browser calls. chromium: public/tests; firefox: authorized logins. Release after use. hold/resume only during manual Firefox verification.",
  inputSchema: { type: "object", additionalProperties: false, required: ["action"], properties: {
    action: { type: "string", enum: actions },
    wait_ms: { type: "integer", minimum: 0, maximum: 60000, default: 15000 },
  } },
};

let firefox, browser, idleBrowser;
async function getFirefox() {
  if (firefox) return firefox;
  const client = new Client(info);
  const transport = new StdioClientTransport({ command: process.execPath,
    args: [fileURLToPath(new URL("./firefox-mcp.mjs", import.meta.url))], env: process.env });
  client.onclose = () => { if (firefox === client) firefox = undefined; };
  try {
    await client.connect(transport);
    firefox = client;
    return client;
  } catch (e) {
    await client.close().catch(() => {});
    throw e;
  }
}

async function publicClient(slot) {
  if (slot.client) return slot.client;
  clearTimeout(idleBrowser);
  if (!browser) {
    const launch = chromium.launch({ headless: true, args: ["--mute-audio"] });
    browser = launch;
    const reset = () => { if (browser === launch) browser = undefined; };
    launch.then(b => b.once("disconnected", reset), reset);
  }
  const instance = await browser;
  const dir = await mkdtemp(join(dirname(path), "public-"));
  let context;
  slot.close = async () => {
    try {
      await slot.client?.close().catch(() => {});
      await context?.close();
    } finally {
      await rm(dir, { recursive: true, force: true });
      clearTimeout(idleBrowser);
      idleBrowser = setTimeout(async () => {
        if (turns.stats().chromium || !browser) return;
        const last = browser;
        browser = undefined;
        await last.then(b => b.close()).catch(() => {});
      }, 30000).unref();
    }
  };
  try {
    context = await instance.newContext();
    slot.client = await inMemory({ ...config, outputDir: dir }, async () => context);
    return slot.client;
  } catch (e) {
    await slot.close();
    slot.close = undefined;
    throw e;
  }
}

async function handle(owner, params, signal) {
  const { name, arguments: args = {} } = params;
  if (name === turn.name) {
    const { action, wait_ms: wait = 15000 } = args;
    if (!actions.includes(action) || !Number.isInteger(wait) || wait < 0 || wait > 60000 ||
        Object.keys(args).some(k => !["action", "wait_ms"].includes(k))) throw Error("Turno inválido.");
    if (action === "release") await turns.release(owner);
    if (action === "chromium" || action === "firefox") await turns.acquire(owner, action, wait, signal);
    if (action === "hold" || action === "resume") {
      const slot = turns.active.get(owner);
      if (slot?.kind !== "firefox" || slot.closing) throw Error("Se necesita el turno Firefox.");
      slot.hold = action === "hold";
      turns.renew(owner, slot);
    }
    return text({ ...turns.stats(owner), hold: !!turns.active.get(owner)?.hold });
  }
  if (!available.some(t => t.name === name)) throw Error("Herramienta no disponible en modo compartido.");
  return turns.use(owner, async slot => {
    if (slot.kind === "firefox" && !slot.selected) {
      if (name !== "browser_tabs" || !(args.action === "list" ||
          (slot.listed && ["select", "new"].includes(args.action))))
        throw Error("Firefox: primero browser_tabs list, después select del índice verificado o new.");
    }
    const client = slot.kind === "firefox" ? await getFirefox() : await publicClient(slot);
    signal.throwIfAborted();
    const result = await client.callTool({ name, arguments: args }, undefined, { timeout: 145000, signal });
    if (slot.kind === "firefox" && name === "browser_tabs" && !result.isError) {
      if (args.action === "list") slot.listed = true;
      else if (args.action === "close") slot.listed = slot.selected = false;
      else slot.selected = true;
    }
    return result;
  });
}

let idle;
const clients = new Set();
const listener = createServer(socket => {
  clearTimeout(idle);
  clients.add(socket);
  const owners = new Map();
  const server = new Server(info, { capabilities: { tools: {} },
    instructions: "Call browser_turn first: chromium for public pages/tests, firefox only for authorized accounts (including social logins). One turn per session. Firefox requires browser_tabs list then select or new. Preserve other tabs. Hold during manual verification. Release when finished, including on failure." });
  server.setRequestHandler(ListToolsRequestSchema, () => ({ tools: [turn, ...available] }));
  server.setRequestHandler(CallToolRequestSchema, async ({ params }, { signal }) => {
    const id = params._meta?.["ai.opencode/sessionID"];
    if (typeof id !== "string" || !id || id.length > 160) return text("Falta ID de sesión OpenCode.", true);
    if (!owners.has(id)) owners.set(id, Symbol());
    const owner = owners.get(id);
    try {
      const action = params.name === turn.name ? params.arguments?.action : undefined;
      if (action !== "release" && action !== "status" &&
          (action === "firefox" || turns.active.get(owner)?.kind === "firefox") &&
          !await firefoxAllowed(id)) {
        await turns.release(owner);
        return text("Firefox no autorizado para esta sesión. Usá Chromium para consultas públicas.", true);
      }
      return await handle(owner, params, signal);
    }
    catch (e) { return text(e.message, true); }
  });
  socket.on("error", () => socket.destroy());
  socket.once("close", async () => {
    await server.close().catch(() => {});
    await Promise.allSettled([...owners.values()].map(owner => turns.release(owner)));
    clients.delete(socket);
    if (!clients.size) idle = setTimeout(stop, 15000);
  });
  server.connect(new StdioServerTransport(socket, socket)).catch(() => socket.destroy());
});
let stopping = false;
async function stop() {
  if (stopping) return;
  stopping = true;
  listener.close();
  for (const socket of clients) socket.destroy();
  for (const waiter of [...turns.pending.values()]) waiter.cancel();
  await Promise.allSettled([...turns.active.keys()].map(owner => turns.release(owner)));
  await Promise.allSettled([firefox?.close(), browser?.then(b => b.close())]);
  process.exit(0);
}
process.once("SIGTERM", stop);
process.once("SIGINT", stop);
await rm(path, { force: true });
listener.listen(path);
idle = setTimeout(stop, 15000);
