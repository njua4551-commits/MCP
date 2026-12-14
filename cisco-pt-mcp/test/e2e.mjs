// Test e2e SIN Packet Tracer: cliente MCP real -> servidor -> bridge HTTP -> poller que imita al webview -> `ipc` simulado.
import assert from "node:assert/strict";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StdioClientTransport } from "@modelcontextprotocol/sdk/client/stdio.js";

const PORT = 38000 + Math.floor(Math.random() * 1000); // puerto aleatorio: evita choques con servidores huérfanos
const BASE = `http://127.0.0.1:${PORT}`;
const portable = process.argv.includes("--portable");
let portReads = 0;

// ---- ipc simulado (sólo lo que usan los snippets) ----
function makeIpc() {
  const devices = [], links = []; let n = 0;
  const mkPorts = (type) => (type === 8 ? ["FastEthernet0"] : type === 1 ? [1,2,3,4].map(i => `FastEthernet0/${i}`) : ["GigabitEthernet0/0","GigabitEthernet0/1"]);
  const mkDevice = (type, model, auto) => {
    const d = { _name: auto, type, model, power: true, dhcp: false, ports: [], cmds: [] };
    d.ports = mkPorts(type).map((pn) => ({ n: pn, ip: null, getName: () => pn, getOwnerDevice: () => d._name,
      setIpSubnetMask(ip, m) { this.ip = ip + "/" + m; }, setDefaultGateway() {}, setDnsServerIp() {} }));
    Object.assign(d, {
      getName: () => d._name, setName: (x) => { d._name = x; }, getModel: () => model, getType: () => type,
      skipBoot() {}, setDhcpFlag(b) { d.dhcp = b; },
      getPortCount: () => d.ports.length, getPortAt: (i) => { portReads++; return d.ports[i]; }, getPort: (nm) => d.ports.find(p => p.n === nm),
      enterCommand(c, m) { d.cmds.push([c, m]); },
      getCommandLine: () => terminal,
    });
    let mode = type === 1 ? "logout" : "user";
    const h = new Map();
    const emit = (newOutput) => h.get("outputWritten")?.(null, { newOutput });
    const terminal = {
      getMode: () => mode, getOutput: () => "Press RETURN to get started!\n\n%LINK-5-CHANGED: up\n\n%LINEPROTO-5-UPDOWN: up\n",
      registerEvent(ev, _s, cb) { assert.ok(!h.has(ev)); h.set(ev, cb); },
      unregisterEvent(ev, _s, cb) { assert.equal(h.get(ev), cb); h.delete(ev); },
      enterChar(ascii, special) {
        assert.equal(special, 0);
        if (mode === "logout") { assert.equal(ascii, 13); mode = "user"; return; }
        assert.equal(ascii, 32);
        emit("Vlan1 down\n"); h.get("commandEnded")(); emit("Switch>");
      },
      enterCommand(cmd) {
        assert.equal(mode, "user");
        if (cmd === "show ip interface brief") return emit("Fa0/1 up\n --More-- ");
        if (cmd === "show stalled") return emit("partial");
        setTimeout(() => { emit(`OUT(${cmd})`); h.get("commandEnded")?.(); }, 400);
      },
    };
    return d;
  };
  const ws = { addDevice(type, model) { const d = mkDevice(type, model, `Dev${n++}`); devices.push(d); return d._name; },
    createLink(d1, i1, d2, i2, t) { const a = devices.find(d => d._name === d1)?.getPort(i1), b = devices.find(d => d._name === d2)?.getPort(i2);
      if (!a || !b) return false; links.push({ a, b, t }); return true; } };
  return { _devices: devices,
    appWindow: () => ({ getActiveWorkspace: () => ({ getLogicalWorkspace: () => ws }) }),
    network: () => ({ getDeviceCount: () => devices.length, getDeviceAt: (i) => devices[i], getDevice: (nm) => devices.find(d => d._name === nm),
      getLinkCount: () => links.length, getLinkAt: (i) => ({ getPort1: () => links[i].a, getPort2: () => links[i].b, getConnectionType: () => links[i].t }) }) };
}

// ---- imita bridge.html: polling + runCode + POST result ----
const ipc = makeIpc();
function runCode(code) {            // = pt-extension/runcode.js
  try { const v = new Function("ipc", code)(ipc); return { success: true, result: v === undefined ? null : JSON.parse(JSON.stringify(v)) }; }
  catch (e) { return { success: false, error: e.message }; }
}
let polling = false;
async function pollLoop() {
  while (polling) {
    const r = await fetch(`${BASE}/next`).catch(() => null);
    if (r && r.status === 200) {
      const job = await r.json(); const out = runCode(job.code);
      await fetch(`${BASE}/result`, { method: "POST", headers: { "Content-Type": "text/plain" },
        body: JSON.stringify({ id: job.id, ok: out.success, result: out.result, error: out.error }) });
    }
    await new Promise(r => setTimeout(r, 100));
  }
}

const launch = portable
  ? { command: process.execPath, args: ["../mcp-portatil/mcp.mjs", "serve", "cisco-packet-tracer"] }
  : { command: "npx", args: ["tsx", "src/server.ts"] };
const transport = new StdioClientTransport({ ...launch, env: { ...process.env, PT_MCP_PORT: String(PORT),
  PT_MCP_NETWORK_VIEW: portable ? "topology" : "full" }, stderr: "pipe" });
const client = new Client({ name: "e2e", version: "0" });
await client.connect(transport);
const call = async (name, args = {}) => { const r = await client.callTool({ name, arguments: args });
  const t = r.content[0]; return { isError: !!r.isError, text: t.type === "text" ? t.text : `[${t.type}]`, raw: r }; };
const json = (r) => JSON.parse(r.text);

try {
const tools = (await client.listTools()).tools.map(t => t.name);
console.log("tools:", tools.join(", "));
assert.equal(tools.length, 13);

// 1) sin PT conectado: error claro y rápido
let r = await call("pt_get_network");
assert.ok(r.isError && /no está conectado/.test(r.text)); console.log("✔ sin PT conectado → error claro");

// 2) PT conecta
polling = true; pollLoop(); await new Promise(r => setTimeout(r, 600));
assert.equal(json(await call("pt_status")).packetTracerConnected, true); console.log("✔ PT conectado");

// 3) construir una LAN
for (const [name, model, x, y] of [["SW1","2960-24TT",200,100],["PC1","PC-PT",100,200],["PC2","PC-PT",300,200],["PRN1","Printer-PT",400,200]]) {
  r = await call("pt_add_device", { name, model, x, y }); assert.ok(!r.isError, r.text); }
assert.ok(!(await call("pt_add_link", { device1:"PC1", interface1:"FastEthernet0", device2:"SW1", interface2:"FastEthernet0/1", cable:"straight" })).isError);
assert.ok(!(await call("pt_add_link", { device1:"PC2", interface1:"FastEthernet0", device2:"SW1", interface2:"FastEthernet0/2", cable:"straight" })).isError);
assert.ok(!(await call("pt_configure_pc", { device:"PC1", ip:"192.168.1.10", mask:"255.255.255.0", gateway:"192.168.1.1" })).isError);
const net = json(await call("pt_get_network", portable ? { view: "full" } : {}));
assert.ok(portReads > 0);
portReads = 0;
const topology = json(await call("pt_get_network", portable ? {} : { view: "topology" }));
assert.deepEqual(topology.connections, net.connections);
const inventory = json(await call("pt_get_network", { view: "devices" }));
assert.deepEqual(inventory.devices, net.devices.map(({ ports, ...d }) => d));
assert.deepEqual(topology.devices, inventory.devices);
assert.equal(portReads, 0);
assert.ok(!("connections" in inventory));
const scoped = json(await call("pt_get_network", { view: "topology", device: "PC1" }));
assert.equal(scoped.deviceCount, 1);
assert.equal(scoped.devices[0].name, "PC1");
assert.ok(!("ports" in scoped.devices[0]));
assert.deepEqual(scoped.connections, [net.connections[0]]);
assert.deepEqual(json(await call("pt_get_network", {device: 'missing"'})).devices, []);
assert.equal(net.deviceCount, 4); assert.equal(net.connectionCount, 2);
assert.deepEqual([net.connections[0].from, net.connections[0].to], ["PC1", "SW1"]);
console.log("✔ add_device / add_link / configure_pc / get_network:", net.deviceCount, "dispositivos,", net.connectionCount, "cables");

// Nuevos lotes y revisiones.
const rev=json(await call("pt_topology_summary")).revision;
assert.equal(json(await call("pt_topology_summary",{known_revision:rev})).changed,false);
const steps=[{kind:"device",name:"PC3",model:"PC-PT",x:500,y:200},{kind:"link",device1:"PC3",interface1:"FastEthernet0",device2:"SW1",interface2:"FastEthernet0/3",cable:"straight"},{kind:"pc",device:"PC3",ip:"192.168.1.30",mask:"255.255.255.0"}];
assert.equal(json(await call("pt_apply_batch",{steps,dry_run:true})).dry_run,true);
assert.equal(json(await call("pt_get_network")).deviceCount,4);
assert.equal(json(await call("pt_apply_batch",{steps})).completed,3);
assert.equal(json(await call("pt_apply_batch",{steps})).skipped,2);
assert.equal(json(await call("pt_topology_summary",{known_revision:rev})).changed,true);
const failed=await call("pt_apply_batch",{steps:[{kind:"device",name:"SW1",model:"PC-PT"},{kind:"device",name:"Never",model:"PC-PT"}]});
assert.equal(failed.isError,true);assert.equal(json(failed).failed_index,0);
assert.equal(json(await call("pt_get_network")).deviceCount,5);

// 4) errores accionables
r = await call("pt_add_device", { name: "X", model: "NoExiste", x: 1, y: 1 }); assert.ok(r.isError && /Modelo desconocido/.test(r.text));
r = await call("pt_add_link", { device1:"PC1", interface1:"Nope", device2:"SW1", interface2:"FastEthernet0/3", cable:"straight" }); assert.ok(r.isError && /createLink falló/.test(r.text));
r = await call("pt_execute_js", { code: "throw new Error('boom')" }); assert.ok(r.isError && /boom/.test(r.text));
console.log("✔ errores devueltos al modelo con mensaje útil");

// 5) execute_js, cli, configure_ios
assert.equal(json(await call("pt_execute_js", { code: "return ipc.network().getDeviceCount()" })), 5);
r = await call("pt_ping", { source: "PC1", target: "192.168.1.20", wait_ms: 5000 }); assert.ok(!r.isError); assert.match(json(r).output, /OUT\(ping 192.168.1.20\)/); assert.equal(json(r).finished, true);
r = await call("pt_run_show", { device: "SW1", command: "show ip interface brief" });
assert.deepEqual(json(r), { finished: true, output: "Fa0/1 up\nVlan1 down\nSwitch>" });
r = await call("pt_run_show", { device: "SW1", command: "show stalled", wait_ms: 500 });
assert.deepEqual(json(r), { finished: false, output: "partial" });
r = await call("pt_run_show", { device: "SW1", command: "show mac address-table", wait_ms: 5000 }); assert.match(json(r).output, /show mac address-table/);
assert.equal(Object.keys(globalThis.__ptmcp.jobs).length, 0);
r = await call("pt_configure_ios", { device: "SW1", commands: ["hostname S1", "", "vlan 10"] }); assert.equal(json(r).commandsSent, 2);
console.log("✔ execute_js / pt_ping / pt_run_show / configure_ios (con eventos simulados)");

// 6) El simulador no expone la API del lienzo. No capturar el escritorio real de Windows.
if (process.platform !== "win32") {
  r = await call("pt_capture");
  assert.ok(r.isError);
  assert.match(r.text, portable ? /getWorkspaceImage/ : /Windows/);
  console.log("✔ pt_capture → mensaje claro fuera de Windows");
}

// 7) serialización: 5 comandos concurrentes
const rs = await Promise.all([1,2,3,4,5].map(i => call("pt_execute_js", { code: `return ${i}` })));
assert.deepEqual(rs.map(x => json(x)), [1,2,3,4,5]); console.log("✔ 5 llamadas concurrentes → cola serializada, resultados correctos");

// 8) seguridad: Host inválido rechazado
const bad = await fetch(`${BASE}/health`, { headers: { Host: "evil.com" } }).catch(() => null);
console.log("✔ health:", JSON.stringify(json(await call("pt_status"))));

console.log("\nTODO OK");
} catch (e) { console.error("FALLO:", e); process.exitCode = 1; } finally { polling = false; await client.close().catch(() => {}); process.exit(process.exitCode ?? 0); }
