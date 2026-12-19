import type { Plugin } from "@opencode/plugin"

export default {
  id: "local.mcp-disconnect",
  async setup(ctx) {
    await ctx.mcp.transform((servers) => {
      for (const [name, config] of servers.list()) {
        if (name !== "percepcion" && !config.disabled) {
          servers.update(name, (entry) => {
            entry.disabled = true
          })
        }
      }
    })
  },
} satisfies Parameters<typeof Plugin.define>[0]
