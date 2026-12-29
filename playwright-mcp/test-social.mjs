import assert from "node:assert/strict";
import { DatabaseSync } from "node:sqlite";
import { Social, destination, extract, lookup } from "./social.mjs";
import { createRequire } from "node:module";
import { homedir } from "node:os";
import { join } from "node:path";
const db = new DatabaseSync(":memory:");
db.exec(`CREATE TABLE session_v2(id PRIMARY KEY,parent_id,directory,agent,time_busy,time_idle,time_archived)`);
const now = Date.now();
const insert = db.prepare("INSERT INTO session_v2 VALUES (?,?,?,?,?,NULL,NULL)");
insert.run("parent",null,"/sales","build",now-100);
const s = new Social();
const policy = {parent:"parent",directory:"/sales"};
assert.throws(()=>s.open(db,policy,"other",now));
s.open(db,policy,"parent",now);
for (const [id,parent,dir,agent,start] of [
  ["old","parent","/sales","investigacion",now-1],
  ["grandchild","first","/sales","investigacion",now],
  ["elsewhere","parent","/other","investigacion",now],
  ["wrong","parent","/sales","pruebas",now]]) {
  insert.run(id,parent,dir,agent,start);
  assert.throws(()=>s.check(db,policy,id,now));
}
for (const id of ["first","second","third","fourth"]) {
  insert.run(id,"parent","/sales","investigacion",now+1);
  if (id==="fourth") assert.throws(()=>s.check(db,policy,id,now+2));
  else s.check(db,policy,id,now+2);
}
assert.throws(()=>s.check(db,policy,"first",now+901000));
db.exec("UPDATE session_v2 SET time_idle=time_busy+1 WHERE id='first'");
assert.throws(()=>s.check(db,policy,"first",now+5));
db.prepare("UPDATE session_v2 SET time_busy=? WHERE id='parent'").run(now+4);
assert.throws(()=>s.check(db,policy,"third",now+5));
db.prepare("UPDATE session_v2 SET time_busy=? WHERE id='parent'").run(now-100);
s.close("parent");
assert.throws(()=>s.check(db,policy,"second",now+5));
db.close();
assert.throws(()=>destination("unknown","design"));
assert.throws(()=>destination("x","https://example.org/"));
assert.equal(new URL(destination("threads","pago diseño")).hostname,"www.threads.com");
assert.deepEqual(extract({content:[{text:'### Result\n["https://x.com/abc/status/123"]\n### Page\nprivate'}]},"x"),["https://x.com/abc/status/123"]);
assert.throws(()=>extract({content:[{text:'### Result\n["https://x.com/messages/123"]'}]},"x"));
console.log("OK: ámbito, tres hijos, caducidad, revocación, destinos, salida");

const require=createRequire(process.env.PLAYWRIGHT_MCP_CLI ??
  join(homedir(),".local/share/opencode/mcp-portatil/node_modules/@playwright/mcp/cli.js"));
const { Client }=require("@modelcontextprotocol/sdk/client/index.js");
const { InMemoryTransport }=require("@modelcontextprotocol/sdk/inMemory.js");
const { createConnection }=require("@playwright/mcp");
const browser=await require("playwright").chromium.launch({headless:true});
const client=new Client({name:"social-test",version:"1"});
try {
  const ctx=await browser.newContext({serviceWorkers:"block"});
  await ctx.route("**/*",route=>route.fulfill({contentType:"text/html",body:
    '<a href="/messages/123">private</a><a href="/sample/status/123?s=5">result</a>'}));
  const server=await createConnection({snapshot:{mode:"none"},codegen:"none"},async()=>ctx);
  const [a,b]=InMemoryTransport.createLinkedPair();
  await server.connect(a);
  await client.connect(b);
  await client.callTool({name:"browser_tabs",arguments:{action:"list"}});
  const before=ctx.pages();
  assert.deepEqual(await lookup(client,"x",destination("x","web design")),["https://x.com/sample/status/123"]);
  assert.equal(ctx.pages().length,Math.max(1,before.length));
  assert(before.every(p=>!p.isClosed()));
  console.log("OK: Playwright MCP, fixture sin red y cierre de pestaña");
} finally {
  await client.close();
  await browser.close();
}
