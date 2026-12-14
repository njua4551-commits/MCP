#!/usr/bin/env node
import { existsSync, readFileSync, mkdtempSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { isIP } from 'node:net';
import { homedir, tmpdir } from 'node:os';
import { dirname, isAbsolute, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { desktop, serveHttp, vmware, windowsControl, workspace } from './native.mjs';

const script = fileURLToPath(import.meta.url);
const require = createRequire(import.meta.url);
const env = process.env;
const guestEnv = ['MCP_GUEST_URL', 'MCP_GUEST_TOKEN_FILE', 'MCP_GUEST_DIR', 'MCP_GUEST_TOKEN',
  'GUEST_MCP_URL', 'GUEST_MCP_TOKEN'];
// Los perfiles anteriores elegían el invitado ante cualquier ajuste remoto.
const windows = process.platform === 'win32' && !guestEnv.some(k => env[k]) &&
  !existsSync(join(homedir(), '.mcp-portatil', 'last_ip.txt')) ? 'windows-sistema' : 'windows-vm';
const defaults = ['playwright', 'cisco-packet-tracer', windows, 'vmware'];
const osName = { win32: 'windows', linux: 'linux' }[process.platform];
const real = osName ? `${osName}-real` : 'desktop';
const virtual = osName && `${osName}-virtual`;
const all = [...defaults, 'github', real, ...(virtual ? [virtual] : [])];
const ids = [...new Set([...all, 'windows-vm', ...(process.platform === 'win32' ? ['windows-sistema'] : []),
  'desktop', 'vmware-visual-mcp'])];
const vmEnv = ['MCP_PYTHON', 'VMRUN', 'VMRUN_PATH', 'VMWARE_HOST_TYPE', 'VMWARE_VMS_DIR', 'VMWARE_COMPACT',
  'VMWARE_SCREENSHOT_DIR', 'VMWARE_GUEST_USER', 'VMWARE_GUEST_PASS'];
const serverEnv = {
  github: ['MCP_GITHUB_TOKEN_FILE', 'GITHUB_PERSONAL_ACCESS_TOKEN'],
  desktop: ['MCP_DESKTOP_BIN', 'DISPLAY', 'WAYLAND_DISPLAY', 'XAUTHORITY', 'DBUS_SESSION_BUS_ADDRESS',
    'AT_SPI_BUS_ADDRESS', 'HYPRLAND_INSTANCE_SIGNATURE', 'SWAYSOCK', 'XDG_RUNTIME_DIR',
    'XDG_SESSION_TYPE', 'XDG_CURRENT_DESKTOP', 'COMPUTER_USE_LINUX_INDICATOR', 'COMPUTER_USE_LINUX_INDICATOR_BIN'],
  vmware: vmEnv,
  'vmware-visual-mcp': ['MCP_PYTHON', 'VMRUN_PATH', 'VM_USER', 'VM_PASS', 'VMX_PATH'],
  'windows-sistema': ['MCP_PYTHON', 'MCP_WINDOWS_PYTHON', 'WINDOWS_CONTROL_HOME'],
  'windows-vm': guestEnv,
  playwright: ['PLAYWRIGHT_BROWSERS_PATH', 'PLAYWRIGHT_MCP_EXECUTABLE_PATH', 'PLAYWRIGHT_MCP_OUTPUT_DIR'],
  'cisco-packet-tracer': ['PT_MCP_PORT', 'PT_MCP_TOKEN', 'PT_MCP_TIMEOUT_MS', 'PT_MCP_NETWORK_VIEW'],
};
if (virtual) serverEnv[virtual] = ['MCP_PYTHON', 'MCP_WORKSPACE_BIN'];
const envPrefixes = { desktop: 'COMPUTER_USE_LINUX_', vmware: 'VMWARE_', playwright: 'PLAYWRIGHT_',
  'windows-vm': 'MCP_GUEST_', 'cisco-packet-tracer': 'PT_MCP_' };
function envNames(id) {
  if (id === real) id = 'desktop';
  const prefix = envPrefixes[id];
  const extra = Object.keys(env).filter(key => (prefix && key.startsWith(prefix)) ||
    (id === 'desktop' && (key.startsWith('WINDOWS_MCP_') || key.startsWith('PEEKABOO_'))));
  return [...new Set([...serverEnv[id], ...extra])];
}
function childEnv(id) {
  const names = new Set(envNames(id));
  return Object.fromEntries(Object.entries(env).filter(([key]) => names.has(key) ||
    /^(XDG_.*|LANG|LC_.*|LOCALAPPDATA|PROGRAMFILES(\(X86\))?|SYSTEMROOT|WINDIR|COMSPEC|PATHEXT|TMP(DIR)?|TEMP|HTTPS?_PROXY|NO_PROXY|NODE_EXTRA_CA_CERTS|SSL_CERT_FILE)$/i.test(key)));
}
const print = value => console.log(JSON.stringify(value, null, 2));
const help = `mcp-ia config [opencode|json|vscode|codex] [all | servidor ...]
mcp-ia serve <servidor>
mcp-ia http <servidor> [puerto]  (Streamable HTTP en 127.0.0.1; requiere uv y MCP_PROXY_AUTH_TOKEN)
mcp-ia list <servidor>
mcp-ia list-names <servidor>
mcp-ia call <servidor> <herramienta> [objeto JSON o - para stdin]
mcp-ia call-compact <servidor> <herramienta> [objeto JSON o - para stdin]
Servidores: ${ids.join(', ')}`;

function server(id) {
  if (id === 'guest-vmware-mcp' || id === 'windows-control-mcp') return windows;
  if (id === 'cisco-pt-mcp') return 'cisco-packet-tracer';
  if (!ids.includes(id)) throw new Error(`Servidor desconocido: ${id ?? '(vacío)'}. ${ids.join(', ')}`);
  return id;
}

function config(format = 'opencode', selected) {
  const suite = selected.length === 1 && selected[0] === 'all';
  const names = suite ? all : selected.length ? [...new Set(selected.map(server))] : defaults;
  const entries = names.map(id => [id, { command: process.execPath, args: [script, 'serve', id] }]);
  const servers = Object.fromEntries(entries);
  if (format === 'json') return print({ mcpServers: servers });
  if (format === 'vscode') return print({
    servers: Object.fromEntries(entries.map(([id, e]) => [id, { type: 'stdio', ...e }]))
  });
  if (format === 'codex') {
    return console.log(entries.map(([id, e]) => [
      `[mcp_servers.${id}]`, `command = ${JSON.stringify(e.command)}`, `args = ${JSON.stringify(e.args)}`,
      `env_vars = ${JSON.stringify(envNames(id))}`, 'startup_timeout_sec = 60',
    ].join('\n')).join('\n\n'));
  }
  if (format === 'opencode') {
    const settings = { $schema: 'https://opencode.ai/config.json', mcp: { servers: {} } };
    if (suite) {
      settings.permissions = ['push_files', 'create_branch', 'create_pull_request', 'merge_pull_request', 'actions_run_trigger']
        .map(name => ({ action: `github_${name}`, resource: '*', effect: 'ask' }));
    }
    for (const [id, e] of entries) {
      const item = { type: 'local', command: [e.command, ...e.args] };
      if (suite) {
        Object.assign(item, { disabled: true, codemode: true, protocol: 'legacy' });
        if (['windows-sistema', 'windows-vm', 'windows-real'].includes(id)) item.timeout = { startup: 60000 };
        if (id === 'vmware') item.environment = { VMWARE_COMPACT: '1' };
        if (id === 'cisco-packet-tracer') item.environment = { PT_MCP_NETWORK_VIEW: 'topology' };
      }
      settings.mcp.servers[id] = item;
    }
    return print(settings);
  }
  throw new Error(help);
}

function guestSettings() {
  // Mantener el destino y su credencial emparejados, también al cambiar la URL.
  const home = join(homedir(), '.mcp-portatil');
  const legacy = join(homedir(), '.local', 'share', 'mcp', 'guest-vmware-mcp');
  const folder = env.MCP_GUEST_DIR || (existsSync(home) || process.platform !== 'linux' ? home : legacy);
  if (!isAbsolute(folder)) throw new Error('MCP_GUEST_DIR debe ser una ruta absoluta.');
  // La plantilla manual usa otro par de nombres. No mezclar tokens y destinos de ambos perfiles.
  const hasKitSettings = env.MCP_GUEST_URL || env.MCP_GUEST_DIR || env.MCP_GUEST_TOKEN || env.MCP_GUEST_TOKEN_FILE;
  const useManualProfile = !hasKitSettings && Boolean(env.GUEST_MCP_URL);
  const address = useManualProfile ? env.GUEST_MCP_URL : env.MCP_GUEST_URL;
  const inlineToken = useManualProfile ? env.GUEST_MCP_TOKEN : env.MCP_GUEST_TOKEN;
  let url;
  if (address) {
    url = new URL(address);
    if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password)
      throw new Error('La URL del invitado debe ser HTTP(S) sin credenciales.');
    if (useManualProfile && !inlineToken) throw new Error('GUEST_MCP_URL requiere GUEST_MCP_TOKEN.');
    if (!inlineToken && !env.MCP_GUEST_TOKEN_FILE)
      throw new Error('Indica MCP_GUEST_TOKEN_FILE o MCP_GUEST_TOKEN para esa URL.');
  } else {
    const ipFile = join(folder, 'last_ip.txt');
    if (!existsSync(ipFile)) throw new Error('Configura MCP_GUEST_URL y MCP_GUEST_TOKEN_FILE o prepara ~/.mcp-portatil/last_ip.txt y token.txt.');
    const ip = readFileSync(ipFile, 'utf8').trim();
    if (!isIP(ip)) throw new Error('last_ip.txt debe contener solo la IP del invitado.');
    url = new URL(`http://${isIP(ip) === 6 ? `[${ip}]` : ip}:8765/mcp`);
  }
  const file = env.MCP_GUEST_TOKEN_FILE || join(folder, 'token.txt');
  if (!isAbsolute(file)) throw new Error('MCP_GUEST_TOKEN_FILE debe ser una ruta absoluta.');
  const token = (inlineToken || readFileSync(file, 'utf8')).trim();
  if (!token || /[\r\n]/.test(token)) throw new Error('Token del invitado vacío o inválido.');
  return { url, token };
}

function chromiumExecutable() {
  if (env.PLAYWRIGHT_MCP_EXECUTABLE_PATH) {
    if (!existsSync(env.PLAYWRIGHT_MCP_EXECUTABLE_PATH))
      throw new Error('No se encontró el navegador indicado en PLAYWRIGHT_MCP_EXECUTABLE_PATH.');
    return env.PLAYWRIGHT_MCP_EXECUTABLE_PATH;
  }
  const systemChrome = '/opt/google/chrome/chrome';
  if (process.platform === 'linux' && existsSync(systemChrome)) {
    // Ubuntu permite los espacios de nombres al Chrome instalado con su perfil de AppArmor.
    try {
      if (readFileSync('/proc/sys/kernel/apparmor_restrict_unprivileged_userns', 'utf8').trim() === '1')
        return systemChrome;
    } catch { /* Sin esta política, usar la versión de Chromium de Playwright. */ }
  }
  const browser = require('playwright').chromium.executablePath();
  if (!existsSync(browser)) throw new Error('Falta Chromium. En la carpeta del kit ejecuta: npx playwright install chromium');
  return browser;
}

async function serve(id) {
  if (id === 'windows-sistema') return windowsControl();
  if (id === 'windows-vm' || id === 'github') {
    const settings = id === 'github' ? undefined : guestSettings();
    const { serveRemote } = await import('./remote.mjs');
    return serveRemote(settings);
  }
  if (id === 'vmware' || id === 'vmware-visual-mcp') return vmware(id === 'vmware-visual-mcp');
  if (id === 'desktop' || id === real) return desktop();
  if (id === virtual) return workspace();
  if (id === 'cisco-packet-tracer') {
    env.PT_MCP_TIMEOUT_MS ??= '62000';
    process.stdin.once('end', () => process.exit(0));
    return import('./cisco/dist/server.js');
  }
  const cli = join(dirname(require.resolve('@playwright/mcp/package.json')), 'cli.js');
  const browser = chromiumExecutable();
  const output = env.PLAYWRIGHT_MCP_OUTPUT_DIR || join(tmpdir(), 'mcp-portatil', 'playwright');
  process.argv = [process.execPath, cli, '--headless', '--isolated', '--executable-path', browser, '--output-dir', output,
    '--snapshot-mode', 'none', '--codegen', 'none', '--console-level', 'error'];
  require(cli);
}

// Compact mode preserves the complete result locally; no base64 image is printed.
function compactResult(result) {
  const folder = mkdtempSync(join(tmpdir(), 'mcp-result-'));
  const full = join(folder, 'result.json');
  writeFileSync(full, JSON.stringify(result), { mode: 0o600 });
  let remaining = 4000;
  const content = (result.content || []).slice(0, 24).map((block, i) => {
    if (block.type === 'image' && typeof block.data === 'string') {
      const ext = block.mimeType === 'image/png' ? 'png' : block.mimeType === 'image/jpeg' ? 'jpg' : 'bin';
      const path = join(folder, 'image-' + i + '.' + ext);
      writeFileSync(path, Buffer.from(block.data, 'base64'), { mode: 0o600 });
      return { type: 'image_file', path, mimeType: block.mimeType };
    }
    if (block.type === 'text' && typeof block.text === 'string') {
      const text = block.text.slice(0, remaining);
      remaining -= text.length;
      return { type: 'text', text, truncated: text.length < block.text.length };
    }
    return { type: block.type, saved_in: full };
  });
  return { isError: Boolean(result.isError), content, full_result: full,
    omitted_blocks: Math.max(0, (result.content || []).length - 24) };
}

async function clientCommand(op, id, tool, raw) {
  let args;
  if (op === 'call' || op === 'call-compact') {
    if (!tool) throw new Error(help);
    args = JSON.parse(raw === '-' ? readFileSync(0, 'utf8') : (raw ?? '{}'));
    if (args === null || typeof args !== 'object' || Array.isArray(args)) throw new Error('Los argumentos deben ser un objeto JSON.');
  }
  const { Client } = await import('@modelcontextprotocol/sdk/client/index.js');
  const { StdioClientTransport } = await import('@modelcontextprotocol/sdk/client/stdio.js');
  const client = new Client({ name: 'mcp-ia', version: '1.0.0' });
  try {
    await client.connect(new StdioClientTransport({ command: process.execPath, args: [script, 'serve', id], env: childEnv(id) }));
    if (op === 'list' || op === 'list-names') {
      const tools = [];
      let cursor;
      do {
        const page = await client.listTools({ cursor });
        tools.push(...page.tools);
        cursor = page.nextCursor;
      } while (cursor);
      if (op === 'list-names') console.log(JSON.stringify(tools.map(t => t.name)));
      else print(tools);
    } else {
      // Discover native paging/projection before calling a Windows guest (older builds lack it).
      if (id === 'windows-vm' && ['list_dir', 'list_services', 'list_windows'].includes(tool))
        await client.listTools();
      const result = await client.callTool({ name: tool, arguments: args }, undefined, { timeout: 180000 });
      if (op === 'call-compact') console.log(JSON.stringify(compactResult(result)));
      else print(result);
      if (result.isError) process.exitCode = 1;
    }
  } finally { await client.close(); }
}

try {
  const [op, id, ...args] = process.argv.slice(2);
  if (!op || op === '--help' || op === '-h') console.log(help);
  else if (op === 'config') config(id, args);
  else if (op === 'serve') await serve(server(id));
  else if (op === 'http') {
    const name = server(id);
    if (args.length > 1) throw new Error(help);
    await serveHttp(name, args[0] ?? '8766', childEnv(name));
  }
  else if (['list','list-names','call','call-compact'].includes(op)) await clientCommand(op, server(id), ...args);
  else throw new Error(help);
} catch (error) {
  console.error(error.message);
  process.exitCode = 1;
}
