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
})
