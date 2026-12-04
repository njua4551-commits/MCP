#!/usr/bin/env node
import { createHash } from "node:crypto";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

function savedCapture(data) {
  const dir = mkdtempSync(join(tmpdir(), "pt-evidence-"));
  const path = join(dir, "topology.png");
  writeFileSync(path, Buffer.from(data, "base64"), { mode: 0o600 });
  return text({ saved: path, format: "png" });
}
import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import { z } from "zod";
import { PtBridge } from "./bridge.js";
import { captureWindow } from "./capture.js";
import * as snip from "./snippets.js";
const bridge = new PtBridge();
await bridge.start();
const server = new McpServer({ name: "pt-mcp", version: "1.0.0" });
const text = (v, isError = false) => ({
    content: [{ type: "text", text: typeof v === "string" ? v : JSON.stringify(v) }],
    isError,
});
const reply = (r) => (r.ok ? text(r.result ?? { ok: true }) : text({ error: r.error }, true));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
// ---------- Tools -------------------------------------------------------------------------------
server.registerTool("pt_status", {
    title: "Estado del bridge",
    description: "Indica si el bridge HTTP está activo y si Packet Tracer está conectado. Llámala primero si algo falla.",
    annotations: { readOnlyHint: true },
}, async () => text(await bridge.liveStatus()));
server.registerTool("pt_docs", {
    title: "Documentación de la API de PT",
    description: "Devuelve la cheat-sheet de la API de scripting de Packet Tracer y la técnica para descubrir métodos. LEER antes de usar pt_execute_js.",
    annotations: { readOnlyHint: true },
}, async () => text(snip.DOCS));
server.registerTool("pt_execute_js", {
    title: "Ejecutar JS en Packet Tracer",
    description: "Ejecuta código JavaScript en el script host de Packet Tracer (objeto global `ipc`). El código es el CUERPO de una función: " +
        "usa `return` para devolver datos (JSON-serializables). Es la herramienta más potente: permite todo lo que expone la API IPC. " +
        "Si un método no existe, enumera los miembros con `for (var k in obj)`. Consulta pt_docs.",
    inputSchema: {
        code: z.string().describe("Cuerpo de función JS (ES5 preferido). Debe usar return."),
        timeout_ms: z.number().int().min(1000).max(120000).optional(),
    },
}, async ({ code, timeout_ms }) => reply(await bridge.run(code, timeout_ms)));
server.registerTool("pt_get_network", {
    title: "Snapshot de la red",
    description: "Lista todos los dispositivos (nombre, modelo, puertos) y los cables (extremos y tipo).",
    annotations: { readOnlyHint: true },
}, async () => reply(await bridge.run(snip.getNetwork())));
server.registerTool("pt_add_device", {
    title: "Añadir dispositivo",
    description: "Coloca un dispositivo en el lienzo. Ej.: PC-PT, 2911, 2960-24TT, Printer-PT, Laptop-PT (wifi:true instala Wireless0), AccessPoint-PT, HomeRouter-PT-AC, Light, Fan, Door.",
    inputSchema: {
        name: z.string(),
        model: z.string(),
        x: z.number().default(100),
        y: z.number().default(100),
        wifi: z.boolean().optional(),
    },
}, async ({ name, model, x, y, wifi }) => reply(await bridge.run(snip.addDevice(name, model, x, y, wifi))));
server.registerTool("pt_add_link", {
    title: "Conectar dispositivos",
    description: "Crea un cable. cable: straight | cross | roll | fiber | serial | console | wireless | auto. " +
        "Interfaces típicas: FastEthernet0 (PC), FastEthernet0/1 (switch 2960), GigabitEthernet0/0 (router).",
    inputSchema: {
        device1: z.string(), interface1: z.string(),
        device2: z.string(), interface2: z.string(),
        cable: z.string().default("auto"),
    },
}, async (a) => reply(await bridge.run(snip.addLink(a.device1, a.interface1, a.device2, a.interface2, a.cable))));
server.registerTool("pt_configure_pc", {
    title: "Configurar IP de un PC/Laptop/Printer",
    description: "Aplica IP estática o DHCP. interface: FastEthernet0 por defecto, Wireless0 para un portátil Wi-Fi.",
    inputSchema: {
        device: z.string(),
        interface: z.string().optional(),
        ip: z.string().optional(), mask: z.string().optional(),
        gateway: z.string().optional(), dns: z.string().optional(),
        dhcp: z.boolean().optional(),
    },
}, async (a) => reply(await bridge.run(snip.configurePc(a.device, a.ip, a.mask, a.gateway, a.dns, a.dhcp, a.interface))));
server.registerTool("pt_configure_ios", {
    title: "Configurar router/switch (IOS)",
    description: "Envía una lista de comandos de configuración global (sin 'configure terminal') y hace 'write memory'.",
    inputSchema: { device: z.string(), commands: z.array(z.string()).min(1) },
}, async ({ device, commands }) => reply(await bridge.run(snip.configureIos(device, commands))));
async function runCli(device, command, waitMs) {
    const start = await bridge.run(snip.cliStart(device, command), 15_000);
    if (!start.ok)
        return start;
    const id = start.result?.id;
    if (!id)
        return { ok: false, error: "cliStart no devolvió id" };
    const deadline = Date.now() + waitMs;
    let last = { out: "", done: false };
    while (Date.now() < deadline) {
        await sleep(250);
        const r = await bridge.run(snip.cliRead(id), 15_000);
        if (!r.ok)
            return r;
        last = r.result;
        if (last.done)
            break;
    }
    return { ok: true, result: { output: last.out, finished: last.done } };
}
server.registerTool("pt_run_show", {
    title: "Ejecutar comando y leer salida (EXPERIMENTAL)",
    description: "Ejecuta UN comando en la CLI de un dispositivo (p. ej. 'show ip interface brief', en modo privilegiado) y devuelve la salida. " +
        "Usa eventos asíncronos de PT; si la salida sale vacía consulta pt_docs.",
    inputSchema: {
        device: z.string(), command: z.string(),
        wait_ms: z.number().int().min(500).max(60000).default(5000),
    },
}, async ({ device, command, wait_ms }) => reply(await runCli(device, command, wait_ms)));
server.registerTool("pt_ping", {
    title: "Ping desde un dispositivo (EXPERIMENTAL)",
    description: "Hace ping desde un PC/router a una IP y devuelve la salida (espera hasta 15 s por defecto).",
    inputSchema: {
        source: z.string(), target: z.string(),
        wait_ms: z.number().int().min(1000).max(60000).default(15000),
    },
}, async ({ source, target, wait_ms }) => reply(await runCli(source, `ping ${target}`, wait_ms)));
server.registerTool("pt_capture", {
    title: "Captura de pantalla de Packet Tracer",
    inputSchema: { save_only: z.boolean().default(false) },
    description: "Devuelve un PNG del lienzo lógico directamente desde Packet Tracer. En Windows puede recurrir a capturar la ventana.",
    annotations: { readOnlyHint: true },
}, async ({ save_only }) => {
    const canvas = await bridge.run(snip.captureCanvas());
    if (canvas.ok && typeof canvas.result === "string" && canvas.result.startsWith("iVBORw0KGgo"))
        return save_only ? savedCapture(canvas.result) : { content: [{ type: "image", data: canvas.result, mimeType: "image/png" }] };
    if (process.platform !== "win32") return text({ error: canvas.error || "El lienzo de Packet Tracer no devolvió un PNG." }, true);
    const c = await captureWindow();
    if (!c.ok)
        return text({ error: c.error }, true);
    if (save_only) return savedCapture(c.data);
    return { content: [{ type: "image", data: c.data, mimeType: "image/png" }] };
});

const batchBody = "\nfunction device(n,name){for(var i=0;i<n.devices.length;i++)if(n.devices[i].name===name)return n.devices[i];return null;}\nfunction link(n,s){for(var i=0;i<n.connections.length;i++){var c=n.connections[i];if((c.from===s.device1&&c.fromPort===s.interface1&&c.to===s.device2&&c.toPort===s.interface2)||(c.to===s.device1&&c.toPort===s.interface1&&c.from===s.device2&&c.fromPort===s.interface2))return c;}return null;}\nvar n=snapshot(),results=[],completed=0,skipped=0;\nfor(var i=0;i<plan.length;i++){\n var s=plan[i],existing;\n try {\n  if(s.kind===\"device\"){\n   existing=device(n,s.name);\n   if(existing){if(existing.model!==s.model||(s.wifi===true&&existing.ports.indexOf(\"Wireless0\")<0))throw new Error(\"Dispositivo existente incompatible: \"+s.name);skipped++;results.push({index:i,status:\"existing\"});continue;}\n  }\n  if(s.kind===\"link\"){\n   existing=link(n,s);\n   if(existing){if(s.cable!==\"auto\"&&existing.cable!==cables[s.cable])throw new Error(\"Extremos existentes; tipo de cable distinto o no verificable\");skipped++;results.push({index:i,status:\"existing\"});continue;}\n  }\n  ops[i]();\n  if(s.kind!==\"pc\"){\n   n=snapshot();\n   if(s.kind===\"device\"){existing=device(n,s.name);if(!existing||existing.model!==s.model||(s.wifi===true&&existing.ports.indexOf(\"Wireless0\")<0))throw new Error(\"Dispositivo no confirmado\");}\n   else {existing=link(n,s);if(!existing)throw new Error(\"Extremos no confirmados\");if(s.cable!==\"auto\"&&existing.cable!==cables[s.cable])throw new Error(\"Tipo de cable no confirmado\");}\n  }\n  completed++;results.push({index:i,status:s.kind===\"pc\"?\"sent_unverified\":\"verified_topology\"});\n }catch(e){return {ok:false,completed:completed,skipped:skipped,failed_index:i,error:String(e),results:results,state:\"partial_or_unknown\"};}\n}\nreturn {ok:true,completed:completed,skipped:skipped,deviceCount:n.deviceCount,connectionCount:n.connectionCount,results:results};\n";
const cableTypes = {straight:8100,cross:8101,roll:8102,fiber:8103,phone:8104,cable:8105,serial:8106,auto:8107,console:8108,wireless:8109,coaxial:8110};
const deviceStep = z.object({ kind:z.literal("device"), name:z.string().min(1), model:z.string().min(1), x:z.number().default(100), y:z.number().default(100), wifi:z.boolean().optional() });
const linkStep = z.object({ kind:z.literal("link"), device1:z.string().min(1), interface1:z.string().min(1), device2:z.string().min(1), interface2:z.string().min(1), cable:z.enum(["straight","cross","roll","fiber","phone","cable","serial","auto","console","wireless","coaxial"]).default("auto") });
const pcStep = z.object({ kind:z.literal("pc"), device:z.string().min(1), ip:z.string().optional(), mask:z.string().optional(), gateway:z.string().optional(), dns:z.string().optional(), dhcp:z.boolean().optional(), interface:z.string().optional() });
server.registerTool("pt_apply_batch", {
 description:"Ejecuta hasta 40 pasos ordenados de dispositivos, cables e IP en un solo script PT. Verifica topología, omite existentes compatibles y detiene al primer fallo. IP enviada no equivale a IP verificada. dry_run solo lee inventario.",
 inputSchema:{steps:z.array(z.discriminatedUnion("kind",[deviceStep,linkStep,pcStep])).min(1).max(40),dry_run:z.boolean().default(false)},
}, async ({steps,dry_run})=>{
 for(const s of steps) if(s.kind==="pc"&&(Boolean(s.ip)!==Boolean(s.mask)||(s.dhcp===true&&Boolean(s.ip)))) return text({ok:false,error:"IP y máscara juntas; no combinar IP estática con DHCP activo."},true);
 if(dry_run){const r=await bridge.run(snip.getNetwork());return r.ok?text({ok:true,dry_run:true,steps:steps.length,inventory:r.result,note:"Sin cambios; no simula ejecución."}):reply(r);}
 const ops=steps.map(s=>{
  switch(s.kind){
   case "device":return snip.addDevice(s.name,s.model,s.x,s.y,s.wifi);
   case "link":return snip.addLink(s.device1,s.interface1,s.device2,s.interface2,s.cable);
   case "pc":return snip.configurePc(s.device,s.ip,s.mask,s.gateway,s.dns,s.dhcp,s.interface);
  }
 });
 const code="var plan="+JSON.stringify(steps)+";var cables="+JSON.stringify(cableTypes)+";var ops=["+ops.map(s=>"function(){"+s+"}").join(",")+"];var snapshot=function(){"+snip.getNetwork()+"};"+batchBody;
 const r=await bridge.run(code);
 if(!r.ok)return text({ok:false,state:"unknown",error:r.error,next:"Inspecciona el estado antes de reintentar."},true);
 const result=r.result;
 return text(result,result?.ok!==true);
});

server.registerTool("pt_topology_summary",{
 description:"Inventario fresco compacto: cantidades y revisión SHA-256 de dispositivos/puertos/cables visibles. known_revision indica cambios. No representa IP, IOS ni enlaces no expuestos.",
 inputSchema:{known_revision:z.string().optional()},annotations:{readOnlyHint:true}
},async({known_revision})=>{
 const r=await bridge.run(snip.getNetwork());if(!r.ok)return reply(r);
 const n=r.result;
 const ds=n.devices.map(d=>JSON.stringify([d.name,d.model,d.type,[...d.ports].sort()])).sort();
 const ls=n.connections.map(c=>JSON.stringify([[JSON.stringify([c.from,c.fromPort]),JSON.stringify([c.to,c.toPort])].sort(),c.cable])).sort();
 const revision=createHash("sha256").update(JSON.stringify([ds,ls])).digest("hex");
 return text({deviceCount:n.deviceCount,connectionCount:n.connectionCount,revision,changed:known_revision===undefined?null:known_revision!==revision});
});

await server.connect(new StdioServerTransport());
console.error("[pt-mcp] servidor MCP listo (stdio)");
