import test from "node:test"
import assert from "node:assert/strict"
import { mkdtempSync, rmSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"

test("Compartir transporte sin heredar permisos", async t => {
  const old = process.env.XDG_STATE_HOME
  const tmp = mkdtempSync(join(tmpdir(), "oc-selection-"))
  process.env.XDG_STATE_HOME = tmp
  t.after(() => {
    if (old) process.env.XDG_STATE_HOME = old
    else delete process.env.XDG_STATE_HOME
    rmSync(tmp, { recursive: true, force: true })
  })
  const { guard, remember, selected, wanted } = await import("./selection.mjs")
  const servers = new Set(["test-mcp"])
  function permission(sessionID, action = "test-mcp_call", effect = "allow") {
    const event = { sessionID, action, resources: ["test-mcp:test"], effect }
    guard(event, servers, "/a")
    return event.effect
  }
  remember("ses_one", "/a", ["test-mcp", "percepcion"])
  assert.deepEqual(selected("ses_one", "/a"), ["test-mcp"])
  assert.equal(wanted("/b","test-mcp"), false)
  assert.equal(permission("ses_child"), "deny")
  assert.equal(permission(undefined), "deny")
  assert.equal(permission("ses_one"), "allow")
  assert.equal(permission("ses_one", "test-mcp_call", "ask"), "ask")
  assert.equal(permission("ses_one", "test-mcp_call", "deny"), "deny")
  assert.equal(permission("ses_two","opencode_read_mcp_resource"), "deny")
  assert.equal(permission("ses_two","read"), "allow")
  remember("ses_two", "/a", ["test-mcp"])
  remember("ses_one", "/a", [])
  assert.equal(wanted("/a","test-mcp"),true)
  assert.equal(permission("ses_one"),"deny")
  assert.equal(permission("ses_two"),"allow")
  remember("ses_two", "/a", [])
  assert.equal(wanted("/a","test-mcp"),false)
  const { checkSession } = await import("./selection.mjs")
  const dir = join(tmp, "project")
  const { writeFileSync } = await import("node:fs")
  const config = join(tmp, "opencode", "public-playwright.json")
  const sessions = {
    ses_child: { parentID: "ses_one", location: { directory: dir } },
    ses_one: { location: { directory: dir } },
    ses_two: { location: { directory: dir } }
  }
  const check = async (id = "ses_child", action = "playwright_obscura_leer", effect = "allow") => {
    const event = { sessionID: id, action, resources: ["playwright:test"], effect }
    await checkSession(event, new Set(["playwright", "github"]), dir, async key => sessions[key])
    return event.effect
  }
  remember("ses_one", dir, ["playwright", "github"])
  assert.equal(await check(), "deny")
  writeFileSync(config, JSON.stringify([dir]))
  assert.equal(await check(), "allow")
  assert.equal(await check("ses_child", "playwright_browser_turn", "ask"), "ask")
  assert.equal(await check("ses_child", "playwright_browser_turn", "deny"), "deny")
  assert.equal(await check("ses_child", "github_search"), "deny")
  assert.equal(await check("ses_child", "opencode_read_mcp_resource"), "deny")
  assert.equal(await check("ses_two"), "deny")
  assert.equal(await check("ses_missing"), "deny")
  sessions.ses_child.location.directory = "/b"
  assert.equal(await check(), "deny")
  sessions.ses_child.location.directory = dir
  remember("ses_one", dir, ["github"])
  assert.equal(await check(), "deny")
})
