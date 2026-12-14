#!/usr/bin/env node
/**
 * Puente stdio entre el túnel de ChatGPT (Dot) y `@playwright/mcp`.
 *
 * - Lanza Playwright MCP sobre Firefox (canal BiDi) con el perfil persistente
 *   compartido, de modo que Dot y OpenCode usan la misma sesión de navegador.
 * - Oculta herramientas peligrosas (`browser_run_code_unsafe` por defecto).
 * - Elimina el parámetro `filename` de las herramientas que lo aceptan: Dot no
 *   puede adjuntar archivos por ruta y así recibe capturas y snapshots inline.
 *
 * Uso: node dot-stdio.mjs   (habla MCP por stdin/stdout)
 */
import { spawn } from "node:child_process";

const CLI =
  process.env.PLAYWRIGHT_MCP_CLI ??
  "/home/enoc/.local/share/opencode/mcp-portatil/node_modules/@playwright/mcp/cli.js";
const PROFILE =
  process.env.PLAYWRIGHT_USER_DATA_DIR ??
  "/home/enoc/.local/share/opencode/playwright-firefox";
const FIREFOX = process.env.PLAYWRIGHT_FIREFOX ?? "/usr/bin/firefox";
const EXCLUDED = new Set(
  (process.env.PLAYWRIGHT_EXCLUDED_TOOLS ?? "browser_run_code_unsafe")
    .split(",")
    .map((name) => name.trim())
    .filter(Boolean),
);
const STRIP_FILENAME = new Set([
  "browser_find",
  "browser_snapshot",
  "browser_take_screenshot",
]);

const child = spawn(
  process.execPath,
  [
    "--import",
    new URL("./reuse-firefox.mjs", import.meta.url).href,
    CLI,
    "--browser",
    "moz-firefox",
    "--executable-path",
    FIREFOX,
    "--user-data-dir",
    PROFILE,
    "--shared-browser-context",
  ],
  { stdio: ["pipe", "pipe", "inherit"] },
);

child.on("error", (error) => {
  process.stderr.write(`dot-stdio: no se pudo iniciar Playwright MCP: ${error.message}\n`);
  process.exit(1);
});
child.on("exit", (code, signal) => {
  process.exit(code ?? (signal ? 1 : 0));
});

/** Envía un mensaje JSON-RPC al cliente (Dot). */
function toClient(message) {
  process.stdout.write(`${JSON.stringify(message)}\n`);
}

function stripFilename(args) {
  if (!args || typeof args !== "object" || Array.isArray(args)) return args;
  if (!("filename" in args)) return args;
  const { filename: _ignored, ...rest } = args;
  return rest;
}

/** Envía al hijo una línea JSON ya serializada. */
function toChild(line) {
  child.stdin.write(`${line}\n`);
}

const pendingLists = new Set();

function forwardToChild(line) {
  let message;
  try {
    message = JSON.parse(line);
  } catch {
    toChild(line);
    return;
  }
  if (message?.method === "tools/list") {
    pendingLists.add(message.id);
  } else if (message?.method === "tools/call") {
    const params = message.params ?? {};
    if (EXCLUDED.has(params.name)) {
      toClient({
        jsonrpc: "2.0",
        id: message.id,
        error: {
          code: -32601,
          message: `La herramienta ${params.name} no está disponible en este servidor.`,
        },
      });
      return;
    }
    if (STRIP_FILENAME.has(params.name)) {
      message.params = { ...params, arguments: stripFilename(params.arguments) };
    }
  }
  toChild(JSON.stringify(message));
}

function forwardToClient(line) {
  let message;
  try {
    message = JSON.parse(line);
  } catch {
    process.stdout.write(`${line}\n`);
    return;
  }
  if (pendingLists.has(message?.id)) {
    pendingLists.delete(message.id);
    const tools = message?.result?.tools;
    if (Array.isArray(tools)) {
      message.result.tools = tools
        .filter((tool) => !EXCLUDED.has(tool?.name))
        .map((tool) => {
          if (!STRIP_FILENAME.has(tool?.name)) return tool;
          const schema = tool.inputSchema;
          if (!schema || typeof schema !== "object") return tool;
          const properties = schema.properties ?? {};
          if (!("filename" in properties)) return tool;
          const { filename: _ignored, ...rest } = properties;
          const required = Array.isArray(schema.required)
            ? schema.required.filter((name) => name !== "filename")
            : schema.required;
          return { ...tool, inputSchema: { ...schema, properties: rest, required } };
        });
    }
  }
  toClient(message);
}

/** Divide un flujo en líneas JSON-RPC. */
function splitter(handle) {
  let buffer = "";
  return (chunk) => {
    buffer += chunk.toString("utf8");
    let index;
    while ((index = buffer.indexOf("\n")) >= 0) {
      const line = buffer.slice(0, index).replace(/\r$/, "");
      buffer = buffer.slice(index + 1);
      if (line.trim()) handle(line);
    }
  };
}

process.stdin.on("data", splitter(forwardToChild));
process.stdin.on("end", () => {
  // Si el cliente cierra la sesión, no dejes el servidor de Playwright huérfano.
  child.stdin.end();
  setTimeout(() => {
    child.kill("SIGKILL");
    process.exit(0);
  }, 5000).unref();
});
child.stdout.on("data", splitter(forwardToClient));

for (const signal of ["SIGINT", "SIGTERM", "SIGHUP"]) {
  process.on(signal, () => {
    child.kill(signal);
  });
}
