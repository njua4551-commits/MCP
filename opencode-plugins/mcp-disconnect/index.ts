import type { Plugin } from "@opencode/plugin"
import { guard, wanted } from "./selection.mjs"

export default {
  id: "local.mcp-disconnect",
  async setup(ctx) {
    const directory = ctx.location.directory
    const managed = new Set<string>()
    await ctx.permission.hook("evaluate", event => {
      guard(event, managed, directory)
    })
    await ctx.mcp.transform((servers) => {
      for (const [name, config] of servers.list()) {
        if (name === "percepcion") continue
        managed.add(name)
        const enabled = wanted(directory, name)
        if (Boolean(config.disabled) === enabled) {
          servers.update(name, (entry) => {
            entry.disabled = !enabled
          })
        }
      }
    })
  },
} satisfies Parameters<typeof Plugin.define>[0]
