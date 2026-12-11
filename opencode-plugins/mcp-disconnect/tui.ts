import type { Plugin } from "@opencode/plugin/tui"

export default {
  id: "local.mcp-disconnect",
  async setup(context) {
    const initial = context.location ?? context.data.location.default()
    const [run, updateRun] = context.storage.memory("playwright", {
      initial: { locations: {} as Record<string, typeof initial> },
    })

    function remember(location: typeof initial) {
      const key = JSON.stringify([location.directory, location.workspaceID])
      updateRun((state) => { state.locations[key] = location })
    }

    async function disconnect(location: typeof initial) {
      const { data } = await context.client.mcp.list({ location })
      const browser = data.find((server) => server.name === "playwright")
      if (browser && browser.status.status !== "disabled") {
        await context.client.experimental.mcp.disconnect({ server: browser.name, location })
      }
    }

    // El servicio puede sobrevivir a un cierre abrupto. Una recarga del plugin
    // dentro de la misma terminal, en cambio, debe respetar el encendido manual.
    if (Object.keys(run.locations).length === 0) {
      await disconnect(initial)
      remember(initial)
    }

    const stop = context.data.on("mcp.status.changed", (event) => {
      if (event.data.server !== "playwright" || !event.location) return
      const current = context.location ?? context.data.location.default()
      if (current.directory === event.location.directory && current.workspaceID === event.location.workspaceID) {
        remember(current)
      }
    })
    return async () => {
      stop()
      if (context.renderer.isDestroyed) {
        await Promise.all(Object.values(run.locations).map(disconnect))
      }
    }
  },
} satisfies Parameters<typeof Plugin.define>[0]
