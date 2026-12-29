import { mkdirSync, readFileSync, readdirSync, renameSync, rmSync, writeFileSync } from "node:fs"
import { homedir } from "node:os"
import { join } from "node:path"
import { randomUUID } from "node:crypto"

const folder = join(process.env.XDG_STATE_HOME || join(homedir(), ".local/state"), "opencode", "mcp-selection")
const valid = id => /^ses_[a-zA-Z0-9]+$/.test(id)
const file = id => join(folder, id + ".json")
export function read(id) {
  if (!valid(id)) return
  try {
    const row = JSON.parse(readFileSync(file(id), "utf8"))
    if (typeof row.directory === "string" && Array.isArray(row.names) &&
        row.names.every(name => typeof name === "string" && name !== "percepcion")) return row
  } catch { /* Missing or invalid state grants nothing. */ }
}
export function selected(id, directory) {
  const row = read(id)
  return row?.directory === directory ? row.names : []
}
export function entries() {
  let files
  try { files = readdirSync(folder) } catch (e) { if (e.code === "ENOENT") return []; throw e }
  return files.filter(f => f.endsWith(".json")).flatMap(f => {
    const id = f.slice(0,-5)
    const row = read(id)
    return row ? [{ id, ...row }] : []
  })
}
export function wanted(directory, server) {
  return entries().some(row => row.directory === directory && row.names.includes(server))
}
export function remember(id, directory, names) {
  if (!valid(id) || !directory) throw new Error("Sesión o ubicación no válida")
  const list = [...new Set(names)].filter(name => name !== "percepcion")
  if (!list.length) return rmSync(file(id), { force: true })
  mkdirSync(folder, { recursive: true, mode: 0o700 })
  const tmp = join(folder, randomUUID())
  writeFileSync(tmp, JSON.stringify({ directory, names: list }), { mode: 0o600, flag: "wx" })
  renameSync(tmp, file(id))
}

export async function checkSession(event, servers, directory, getSession) {
  const id = event.sessionID
  if (servers.has("playwright") && valid(id) && event.effect !== "deny" &&
      /^(playwright_browser_\w+|playwright_obscura_leer)$/.test(event.action) &&
      !selected(id, directory).includes("playwright")) {
    try {
      const dirs = JSON.parse(readFileSync(join(folder, "..", "public-playwright.json"), "utf8"))
      if (Array.isArray(dirs) && dirs.includes(directory)) {
        const child = await getSession(id)
        const parent = child.parentID
        if (valid(parent) && parent !== id && child.location.directory === directory &&
            selected(parent, directory).includes("playwright")) {
          const root = await getSession(parent)
          // Keep the original caller ID: Firefox is checked separately by the broker.
          if (!root.parentID && root.location.directory === directory &&
              selected(parent, directory).includes("playwright")) return
        }
      }
    } catch { /* Missing policy or session: apply normal per-session checks. */ }
  }
  guard(event, servers, directory)
}

export function guard(event, servers, directory) {
  const resource = ["opencode_list_mcp_events", "opencode_read_mcp_resource", "opencode_list_mcp_resources"].includes(event.action)
  const targets = [...servers].filter(name => resource
    ? event.resources.some(r => r === name || r.startsWith(name + ":") || r === "*")
    : event.action.startsWith(name.replace(/[^a-zA-Z0-9_-]/g, "_") + "_"))
  if (targets.length && !targets.every(name => selected(event.sessionID, directory).includes(name))) {
    event.effect = "deny"
    event.message = "MCP apagado para esta sesión. Usá /mcps para activarlo."
  }
}
