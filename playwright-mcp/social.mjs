import { DatabaseSync } from "node:sqlite";
import { homedir } from "node:os";
import { join } from "node:path";
import { readFileSync } from "node:fs";

const networks = new Map([
  ["x", ["https://x.com/search?f=live&q=", /^https:\/\/x\.com\/[\w]+\/status\/\d+$/]],
  ["threads", ["https://www.threads.com/search?q=", /^https:\/\/(?:www\.)?threads\.com\/@[\w.]+\/post\/[\w-]+\/?$/]],
  ["instagram", ["https://www.instagram.com/explore/search/keyword/?q=", /^https:\/\/(?:www\.)?instagram\.com\/(?:p|reel)\/[\w-]+\/?$/]],
]);
export const socialTool = {
  name:"browser_buscar_social",
  description:"Solo ventas autorizadas. Coordinador: abrir antes de delegar y cerrar al terminar. Investigador: buscar en X, Threads o Instagram. Gestiona su turno Firefox internamente; solo devuelve enlaces. No mantener otro turno.",
  inputSchema:{type:"object",additionalProperties:false,required:["accion"],properties:{
    accion:{enum:["abrir","buscar","cerrar"],type:"string"},
    red:{enum:[...networks.keys()],type:"string"},consulta:{type:"string",maxLength:100}
  }}
};
function requireAccess(ok) {
  if (!ok) throw Error("Búsqueda social no autorizada o vencida.");
}
function active(db,id,directory) {
  const row=db.prepare(`SELECT parent_id,agent,time_busy FROM session_v2 WHERE id=?
    AND directory=? AND time_archived IS NULL AND time_busy>coalesce(time_idle,0)`).get(id,directory);
  requireAccess(row);
  return row;
}
export class Social {
  open(db,p,id,now) {
    requireAccess(id===p.parent);
    const root=active(db,id,p.directory);
    requireAccess(!root.parent_id);
    this.grant={...p,task:root.time_busy,start:now,children:new Map()};
  }
  close(id) {
    requireAccess(this.grant?.parent===id);
    this.grant=null;
  }
  check(db,p,id,now) {
    const g=this.grant;
    requireAccess(g && p.parent===g.parent && p.directory===g.directory &&
      now>=g.start && now-g.start<900000);
    const row=active(db,id,p.directory);
    const root=active(db,p.parent,p.directory);
    requireAccess(row.agent==="investigacion" && row.parent_id===p.parent &&
      row.time_busy>=g.start && !root.parent_id && root.time_busy===g.task);
    if (!g.children.has(id) && g.children.size<3) g.children.set(id,row.time_busy);
    requireAccess(g.children.get(id)===row.time_busy);
    return g;
  }
}
export function destination(red,q) {
  if (!networks.has(red) || typeof q!=="string" || !/^[\p{L}\p{M}\p{N} "'#_-]{2,100}$/u.test(q) || !q.trim())
    throw Error("Usá palabras clave públicas sin datos privados ni enlaces.");
  return networks.get(red)[0]+encodeURIComponent(q);
}
export function extract(result,red) {
  const raw=result.content?.[0]?.text?.match(/^### Result\r?\n(\[[^\n]*\])/);
  if (result.isError || !raw) throw Error("Sin resultado verificable.");
  const links=JSON.parse(raw[1]);
  if (links.length>5 || !links.every(x=>typeof x==="string" && x.length<=240 && networks.get(red)[1].test(x)))
    throw Error("Respuesta no admitida.");
  return links;
}

// Fixed internal operation. No caller-provided code, URL, selectors or tab IDs.
export async function searchPage(page, target, pattern) {
  const tab=await page.context().newPage();
  try {
    const response=await tab.goto(target,{waitUntil:"domcontentloaded",timeout:20000});
    if (!response?.ok()) return null;
    await tab.waitForFunction(pattern=>Array.from(document.links).some(a=>new RegExp(pattern).test(a.href.split(/[?#]/)[0])),
      pattern,{timeout:8000}).catch(()=>{});
    if (tab.url().split("?")[0]!==target.split("?")[0]) return null;
    return await tab.evaluate(pattern=>{
      const re=new RegExp(pattern);
      return [...new Set(Array.from(document.links,a=>a.href.split(/[?#]/)[0]).filter(x=>re.test(x)))].slice(0,5);
    },pattern);
  } finally { await tab.close(); }
}
export async function lookup(client,red,url) {
  const code=`page=>(${searchPage.toString()})(page,${JSON.stringify(url)},${JSON.stringify(networks.get(red)[1].source)})`;
  const result=await client.callTool({name:"browser_run_code_unsafe",arguments:{code}},undefined,{timeout:60000});
  return extract(result,red);
}

const social=new Social();
export async function handleSocial(id,args,turns,allowed,getFirefox,signal) {
  const p=JSON.parse(readFileSync(join(homedir(),".config/opencode/ventas-firefox.json"),"utf8"));
  requireAccess(typeof p.parent==="string" && typeof p.directory==="string" &&
    Boolean(process.env.PLAYWRIGHT_SESSION_FILE) && await allowed(p.parent));
  if (args.accion==="cerrar") { social.close(id); return "Cerrado"; }
  function verify(open=false) {
    const db=new DatabaseSync(join(homedir(),".local/share/opencode/opencode.db"),{readOnly:true});
    try { return open ? social.open(db,p,id,Date.now()) : social.check(db,p,id,Date.now()); }
    finally { db.close(); }
  }
  if (args.accion==="abrir") { verify(true); return "15 minutos · hasta tres investigadores directos nuevos"; }
  requireAccess(args.accion==="buscar" && Object.keys(args).length===3);
  const url=destination(args.red,args.consulta);
  const grant=verify();
  const token=Symbol();
  try {
    await turns.acquire(token,"firefox",45000,signal);
    return await turns.use(token,async()=>{
      requireAccess(await allowed(p.parent) && verify()===grant);
      signal.throwIfAborted();
      const links=await lookup(await getFirefox(),args.red,url);
      requireAccess(verify()===grant);
      return links.length ? links : "Sin resultados verificables. No reintentar automáticamente.";
    });
  } finally { await turns.release(token); }
}
