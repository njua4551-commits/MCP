// Firefox abre una ventana antes de que Playwright cree el contexto persistente.
// En @playwright/mcp 0.0.83 se pierde ese primer evento contextCreated.
import { registerHooks } from "node:module";

const original = "const page = await browser._defaultContext.doCreateNewPage();";
const reuse = `const { contexts } = await browser._browserSession.send(
            "browsingContext.getTree", { maxDepth: 0 });
          const initial = contexts.find(c => c.userContext === "default" && c.url === "about:blank");
          if (initial && !browser._bidiPages.has(initial.context))
            browser._onBrowsingContextCreated(initial);
          // La recarga entrega los eventos de script y carga anteriores a la suscripción.
          if (initial)
            await browser._browserSession.send("browsingContext.reload", { context: initial.context, wait: "complete" });
          const page = browser._bidiPages.get(initial?.context)?._page ??
            await browser._defaultContext.doCreateNewPage();`;

registerHooks({
  load(url, context, nextLoad) {
    const result = nextLoad(url, context);
    if (!url.endsWith("/playwright-core/lib/coreBundle.js")) return result;
    const source = result.source.toString();
    if (source.split(original).length !== 2) {
      console.error("Playwright cambió: revisar reuse-firefox.mjs. Se usa el inicio original.");
      return result;
    }
    return { ...result, source: source.replace(original, reuse) };
  },
});
