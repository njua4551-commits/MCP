import { registerHooks } from "node:module";
import { fileURLToPath } from "node:url";

// El timeout nativo cierra incluso páginas con trabajo y cuenta desde el
// inicio de la llamada. Envolver solo tools/call del stdio de @playwright/mcp
// 0.0.83 permite esperar al último agente sin sondear ni cambiar el protocolo.
export function enableIdleCleanup() {
  const delay = Number(process.env.PLAYWRIGHT_FIREFOX_IDLE_MS ?? 600_000);
  if (!Number.isInteger(delay) || delay <= 0 || delay > 2_147_483_647) return;
  const handler = "server.setRequestHandler(CallToolRequestSchema,";
  const path = JSON.stringify(fileURLToPath(import.meta.url));
  registerHooks({
    load(url, context, nextLoad) {
      const result = nextLoad(url, context);
      if (!url.endsWith("/playwright-core/lib/coreBundle.js")) return result;
      const source = result.source.toString();
      const start = source.indexOf("function createServer(name, version3, factory, transportInitialized, runHeartbeat)");
      const end = source.indexOf("\n}", start);
      const server = source.slice(start, end);
      if (start < 0 || server.split(handler).length !== 2 || !server.includes("let backendPromise;") ||
          !server.includes('backend2.once("disconnected"') || !server.includes("const backend = await backendPromise;")) {
        console.error("Playwright cambió: se omite la limpieza en reposo.");
        return result;
      }
      const wrap = `require(${path}).install(server, CallToolRequestSchema, () => backendPromise, ${delay},`;
      return { ...result, source: source.replace(server, () => server.replace(handler, () => wrap)) };
    },
  });
}

export function install(server, schema, getBackend, delay, handle) {
  let timer, closing;
  let active = 0;
  let generation = 0;
  // Solo son desechables ventanas sin actividad aparte de listar pestañas
  // o consultar la instantánea inicial. Volver a about:blank no borra el historial.
  let pristine = true;

  async function release(ticket) {
    const backend = await getBackend();
    const context = backend?._browserContext;
    if (!context || active || generation !== ticket || backend._disposed || backend._disconnected) return;
    const pages = context.pages();
    if (pristine && pages.length === 1 && pages[0].url() === "about:blank") {
      // El evento disconnected de Playwright invalida backendPromise y permite
      // reabrir el perfil en la próxima llamada, una vez liberado el bloqueo.
      closing = backend.dispose();
      try {
        await closing;
      } finally {
        closing = undefined;
      }
      return;
    }
    for (const page of pages) {
      if (active || generation !== ticket) break;
      if (!page.isClosed() && /^https?:/.test(page.url()))
        await page.requestGC().catch(() => {});
    }
  }

  server.setRequestHandler(schema, async (request, extra) => {
    clearTimeout(timer);
    active++;
    generation++;
    try {
      if (closing) await closing;
      const { name, arguments: args } = request.params;
      if (!getBackend() && active === 1) pristine = true;
      if (name !== "browser_snapshot" && !(name === "browser_tabs" && args?.action === "list"))
        pristine = false;
      return await handle(request, extra);
    } finally {
      if (--active === 0) {
        const ticket = generation;
        timer = setTimeout(() => release(ticket).catch(() => {}), delay);
        timer.unref();
      }
    }
  });
}
