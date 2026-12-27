import type { Plugin } from "@opencode/plugin/tui"
import { createEffect, createRoot } from "solid-js"
import { entries, read, remember, wanted } from "./selection.mjs"

export default {
  id: "local.mcp-disconnect",
  setup({ client, data, ui, renderer }) {
    let stopped = false
    let busy = false
    async function restore() {
      if (busy || stopped) return
      busy = true
      try {
        const directories = new Set<string>()
        for (const row of entries()) {
          if (stopped || directories.has(row.directory)) continue
          try {
            const response = await client.session.get({ sessionID: row.id })
            const session = "data" in response ? response.data : response
            if (!session?.location) continue
            if (session.location.directory !== row.directory || session.location.workspaceID) continue
            const location = session.location
            const { data: servers } = await client.mcp.list({ location })
            directories.add(row.directory)
            for (const {name, status} of servers) {
              if (!stopped && status.status === "disabled" && wanted(row.directory, name)) {
                await client.experimental.mcp.connect({ location, server: name })
                data.location.mcp.server.invalidate(location)
              }
            }
          } catch {
            if (!stopped) ui.toast.show({ message: "No se pudo restaurar una selección MCP.", variant: "error" })
          }
        }
      } finally { busy = false }
    }
    const dispose = createRoot(end => {
      createEffect(() => {
        const route = ui.router.current()
        if (route.type === "plugin") return
        void restore()
      })
      return end
    })
    const off = data.on("session.deleted", ({data}) => {
      const row = read(data.sessionID)
      if (row) remember(data.sessionID, row.directory, [])
    })
    const focus = () => void restore()
    renderer.on("focus", focus)
    return () => {
      stopped = true
      dispose()
      off()
      renderer.off("focus", focus)
    }
  },
} satisfies Parameters<typeof Plugin.define>[0]
