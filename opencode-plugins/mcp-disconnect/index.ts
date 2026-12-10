import type { Plugin } from "@opencode/plugin"

export default {
  id: "local.mcp-disconnect",
  async setup(ctx) {
    await ctx.mcp.transform((servers) => {
      // Sin entrada en el servidor, /mcps y la API tampoco pueden conectarlo.
      servers.remove("playwright")
      for (const [name, config] of servers.list()) {
        if (!config.disabled) {
          servers.update(name, (entry) => {
            entry.disabled = true
          })
        }
      }
    })
  },
} satisfies Parameters<typeof Plugin.define>[0]
