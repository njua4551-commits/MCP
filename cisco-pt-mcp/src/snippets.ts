// Código JS que se ejecuta DENTRO del script host de Packet Tracer (objeto global `ipc`).
// Cada snippet es el CUERPO de una función: usa `return` para devolver datos y `throw` para fallar.
// Los argumentos se inyectan con JSON.stringify (quoting seguro).

const j = (v: unknown) => JSON.stringify(v === undefined ? null : v);

// Constantes verificadas en PTBuilder (devices.js / links.js). Amplía la tabla si necesitas más modelos.
const TABLES = `
var DEVICE_TYPES = {"Router-PT":0,"1841":0,"1941":0,"2811":0,"2901":0,"2911":0,"ISR4321":0,"ISR4331":0,
"Switch-PT":1,"2950-24":1,"2950T-24":1,"2960-24TT":1,"Cloud-PT":2,"Bridge-PT":3,"Hub-PT":4,"Repeater-PT":5,
"AccessPoint-PT":7,"AccessPoint-PT-A":7,"AccessPoint-PT-AC":7,"AccessPoint-PT-N":7,"PC-PT":8,"Server-PT":9,
"Printer-PT":10,"Linksys-WRT300N":11,"DSL-Modem-PT":13,"Cable-Modem-PT":14,"3560-24PS":16,"3650-24PS":16,
"Laptop-PT":18,"TabletPC-PT":19,"SMARTPHONE-PT":20};
var LINK_TYPES = {"straight":8100,"cross":8101,"roll":8102,"fiber":8103,"phone":8104,"cable":8105,
"serial":8106,"auto":8107,"console":8108,"wireless":8109,"coaxial":8110};
`;

export const addDevice = (name: string, model: string, x: number, y: number) => `${TABLES}
var t = DEVICE_TYPES[${j(model)}];
if (t === undefined) throw new Error("Modelo desconocido: " + ${j(model)} + ". Disponibles: " + Object.keys(DEVICE_TYPES).join(", "));
var auto = ipc.appWindow().getActiveWorkspace().getLogicalWorkspace().addDevice(t, ${j(model)}, ${j(x)}, ${j(y)});
if (!auto) throw new Error("addDevice devolvió vacío");
var d = ipc.network().getDevice(auto);
d.setName(${j(name)});
if (t <= 1 || t == 16) d.skipBoot();
return { name: ${j(name)}, model: ${j(model)} };`;

export const addLink = (d1: string, i1: string, d2: string, i2: string, type: string) => `${TABLES}
var lt = LINK_TYPES[${j(type)}];
if (lt === undefined) throw new Error("Tipo de cable desconocido: " + ${j(type)} + ". Disponibles: " + Object.keys(LINK_TYPES).join(", "));
var ok = ipc.appWindow().getActiveWorkspace().getLogicalWorkspace().createLink(${j(d1)}, ${j(i1)}, ${j(d2)}, ${j(i2)}, lt);
if (ok !== true) throw new Error("createLink falló: revisa nombres de dispositivo/interfaz y tipo de cable");
return { linked: [${j(d1)} + ":" + ${j(i1)}, ${j(d2)} + ":" + ${j(i2)}] };`;

export const configurePc = (
  name: string, ip?: string, mask?: string, gw?: string, dns?: string, dhcp?: boolean,
) => `
var d = ipc.network().getDevice(${j(name)});
if (!d) throw new Error("Dispositivo no encontrado: " + ${j(name)});
var p = d.getPort("FastEthernet0");
if (!p) throw new Error("FastEthernet0 no existe en " + ${j(name)});
if (${j(dhcp)} !== null) d.setDhcpFlag(${j(dhcp)});
if (${j(ip)} && ${j(mask)}) p.setIpSubnetMask(${j(ip)}, ${j(mask)});
if (${j(gw)}) p.setDefaultGateway(${j(gw)});
if (${j(dns)}) p.setDnsServerIp(${j(dns)});
return { configured: ${j(name)} };`;

export const configureIos = (device: string, commands: string[]) => `
var d = ipc.network().getDevice(${j(device)});
if (!d) throw new Error("Dispositivo no encontrado: " + ${j(device)});
d.skipBoot();
var cmds = ${j(commands)}, sent = 0;
d.enterCommand("!", "global");
for (var i = 0; i < cmds.length; i++) {
  if (String(cmds[i]).replace(/\\s/g, "")) { d.enterCommand(cmds[i], ""); sent++; }
}
d.enterCommand("write memory", "enable");
return { device: ${j(device)}, commandsSent: sent };`;

export const getNetwork = (view = "full", device?: string) => `
var net = ipc.network();
var view = ${j(view)}, selected = ${j(device)};
function ownerOf(port) {
  try {
    if (typeof port.getOwnerDevice === "function") {
      var o = port.getOwnerDevice();
      return (typeof o === "string") ? o : (o && o.getName ? o.getName() : null);
    }
  } catch (e) {}
  return null;
}
var devices = [], connections = [], portOwner = {}, count = net.getDeviceCount();
var indexed = view === "full" && selected === null;
function scan(d, name, ports) {
  for (var k = 0, size = d.getPortCount(); k < size; k++) {
    var p = d.getPortAt(k); if (!p) continue;
    var key = p.getName();
    if (Object.prototype.hasOwnProperty.call(portOwner, key) && portOwner[key] !== name) portOwner[key] = null;
    else portOwner[key] = name;
    if (ports) ports.push(key);
  }
}
function fallback(key) {
  if (!indexed) {
    for (var i = 0; i < count; i++) {
      var d = net.getDeviceAt(i);
      scan(d, d.getName(), null);
    }
    indexed = true;
  }
  return Object.prototype.hasOwnProperty.call(portOwner, key) ? portOwner[key] : null;
}
for (var i = 0; i < count; i++) {
  var d = net.getDeviceAt(i), name = d.getName();
  if (selected !== null && selected !== name) continue;
  var entry = { name: name, model: d.getModel(), type: d.getType() };
  if (view === "full") scan(d, name, entry.ports = []);
  devices.push(entry);
}
if (view === "devices") return { deviceCount: devices.length, devices: devices };
for (var l = 0, links = net.getLinkCount(); l < links; l++) {
  var lk = net.getLinkAt(l), a = lk.getPort1(), b = lk.getPort2();
  var pa = a.getName(), pb = b.getName();
  var from = ownerOf(a) || fallback(pa), to = ownerOf(b) || fallback(pb);
  if (selected === null || from === selected || to === selected)
    connections.push({from: from, fromPort: pa, to: to, toPort: pb, cable: lk.getConnectionType()});
}
return { deviceCount: devices.length, devices: devices, connectionCount: connections.length, connections: connections };`;

// IOS puede terminar durante enterCommand; ping suele emitir eventos más tarde.
export const cliStart = (device: string, command: string, waitMs: number) => `
__ptmcp = (typeof __ptmcp === "undefined") ? { jobs: {}, seq: 0 } : __ptmcp;
var d = ipc.network().getDevice(${j(device)});
if (!d) throw new Error("Dispositivo no encontrado: " + ${j(device)});
var cl = d.getCommandLine();
if (!cl) throw new Error("El dispositivo no tiene CommandLine");
var jobs = __ptmcp.jobs;
for (var k in jobs) {
  var prev = jobs[k];
  if (prev.expires <= Date.now()) prev.close();
  else if (prev.device === ${j(device)}) throw new Error("CLI ocupada en " + prev.device);
}
if (cl.getMode && cl.getMode() === "logout") {
  // Los avisos de enlace pueden aparecer después de la invitación de IOS.
  var lines = String(cl.getOutput()).split(/\\r?\\n/);
  while (lines.length && /^\\s*(?:%[A-Z0-9_]+-\\d-[-A-Z0-9_]+:.*)?$/i.test(lines[lines.length - 1])) lines.pop();
  if (!/Press RETURN to get started!\\s*$/i.test(lines.pop())) throw new Error("CLI sin sesión");
  cl.enterChar(13, 0);
  if (cl.getMode() === "logout") throw new Error("CLI sin sesión");
}
var id = "job" + (++__ptmcp.seq);
var job = { device: ${j(device)}, expires: Date.now() + ${waitMs}, out: "", done: false };
function onOutput(src, args) {
  var t = args && (args.newOutput || args.output || args.text);
  if (t) job.out += t;
}
function onEnd() { job.done = true; }
job.close = function () {
  delete jobs[id];
  cl.unregisterEvent("outputWritten", null, onOutput);
  cl.unregisterEvent("commandEnded", null, onEnd);
};
job.read = function () {
  // Solo avanzar el paginador de este comando. No cambiar la configuración IOS.
  var pager = / --More--\\s*$/;
  var pages = 0;
  while (!job.done && pager.test(job.out) && Date.now() < job.expires && ++pages <= 32) {
    job.out = job.out.replace(pager, "");
    cl.enterChar(32, 0);
  }
  if (!job.done && Date.now() < job.expires) return { id: id };
  job.close();
  return { output: job.out, finished: job.done };
};
jobs[id] = job;
cl.registerEvent("outputWritten", null, onOutput);
cl.registerEvent("commandEnded", null, onEnd);
try {
  cl.enterCommand(${j(command)});
  return job.read();
} catch (e) { if (jobs[id]) job.close(); throw e; }`;

export const cliRead = (id: string) => `
var job = (typeof __ptmcp !== "undefined") && __ptmcp.jobs[${j(id)}];
if (!job) throw new Error("job desconocido: " + ${j(id)});
try { return job.read(); } catch (e) { job.close(); throw e; }`;

export const DOCS = `# Cheat-sheet de la API de scripting de Packet Tracer (script host)
El código de pt_execute_js es el CUERPO de una función: usa "return" para devolver datos y "throw" para error.
Debe devolver algo serializable a JSON. Motor JS antiguo: prefiere var/function (ES5).

Objetos raíz: ipc.network(), ipc.appWindow(), ipc.commandLog(), ipc.simulation()
- ipc.network(): getDeviceCount(), getDeviceAt(i), getDevice(nombre), getLinkCount(), getLinkAt(i)
- Workspace: ipc.appWindow().getActiveWorkspace().getLogicalWorkspace()
    .addDevice(tipoNumerico, modelo, x, y) -> nombre autogenerado ; .createLink(d1, if1, d2, if2, tipoCable)
- Device: getName(), setName(n), getModel(), getType(), getPower(), setPower(b), skipBoot(), getPortCount(), getPortAt(i),
    getPort(nombre), addModule(slot, tipo, modelo), enterCommand(cmd, modo) // modo: "" | "enable" | "global"
- Port: getName(), setIpSubnetMask(ip, mascara), setDefaultGateway(ip), setDnsServerIp(ip)
- PC: device.setDhcpFlag(bool)
- Link: getPort1(), getPort2(), getConnectionType()
- ipc.commandLog(): getEntryCount(), getEntryAt(i) -> getDeviceName(), getCommand(), getPrompt()
Tipos de dispositivo: router 0, switch 1, cloud 2, hub 4, AP 7, PC 8, server 9, printer 10, wireless router 11, L3 switch 16, laptop 18.
Cables: straight 8100, cross 8101, roll 8102, fiber 8103, serial 8106, console 8108, wireless 8109.

## Descubrimiento de API (si un método no existe)
Enumera los miembros reales de cualquier objeto:
  var o = ipc.network().getDevice("R1"); var m = []; for (var k in o) m.push(k); return m;
Prueba el nombre en un try/catch y devuelve el error. No adivines: enumera primero.

## Salida de CLI (EXPERIMENTAL)
pt_run_show y pt_ping usan device.getCommandLine() + eventos outputWritten/commandEnded. Si devuelven salida vacía,
enumera con el snippet de arriba sobre getCommandLine() y ajusta los nombres de evento.
La CLI avanza --More-- automáticamente. Verifica la salida además de finished.
`;
