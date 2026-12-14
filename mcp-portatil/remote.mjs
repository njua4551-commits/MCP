import { existsSync, readFileSync } from 'node:fs';
import { homedir } from 'node:os';
import { isAbsolute, join } from 'node:path';
import { StdioServerTransport } from '@modelcontextprotocol/sdk/server/stdio.js';
import { StreamableHTTPClientTransport } from '@modelcontextprotocol/sdk/client/streamableHttp.js';

const githubTools = [
  'search_repositories', 'get_file_contents', 'list_commits', 'get_commit', 'list_branches',
  'create_branch', 'push_files', 'create_pull_request', 'pull_request_read', 'list_pull_requests',
  'merge_pull_request', 'actions_list', 'actions_get', 'actions_run_trigger',
];
const githubFields = new Map([
  ['get_file_contents', ['name', 'type']],
  ['list_commits', ['sha', 'commit']],
  ['list_pull_requests', ['number', 'title', 'state', 'draft']],
]);
const guestFields = new Map([
  ['list_dir', ['name', 'type']],
  ['list_services', ['name', 'status']],
  ['list_windows', ['title', 'pid', 'minimized']],
]);

function githubSettings() {
  const fallback = join(homedir(), '.config', 'opencode', 'github-mcp.token');
  const file = process.env.MCP_GITHUB_TOKEN_FILE ||
    (!process.env.GITHUB_PERSONAL_ACCESS_TOKEN && process.platform === 'win32' && existsSync(fallback) ? fallback : undefined);
  if (file && !isAbsolute(file)) throw new Error('MCP_GITHUB_TOKEN_FILE debe ser una ruta absoluta.');
  const token = (file ? readFileSync(file, 'utf8') : process.env.GITHUB_PERSONAL_ACCESS_TOKEN)?.trim();
  if (!token || /[\r\n]/.test(token)) throw new Error('Configura MCP_GITHUB_TOKEN_FILE o GITHUB_PERSONAL_ACCESS_TOKEN.');
  return { url: new URL('https://api.githubcopilot.com/mcp/'), token };
}

// Older Windows guests do not yet implement compact. Only project recognized
// JSON rows, keeping FastMCP's structured and text representations in sync.
function project(result, fields) {
  if (!result || result.isError || result.content?.length !== 1) return;
  const block = result.content[0];
  if (block.type !== 'text') return;
  const original = block.text;
  if (result.structuredContent && result.structuredContent.result !== original) return;
  let rows;
  try { rows = JSON.parse(original); } catch { return; }
  if (!Array.isArray(rows)) return;
  block.text = JSON.stringify(rows.map(row => {
    if (!row || row.error || !fields.every(key => Object.hasOwn(row, key))) return row;
    return Object.fromEntries(fields.map(key => [key, row[key]]));
  }));
  if (result.structuredContent) result.structuredContent.result = block.text;
}

export function compactPolicy(github) {
  const columns = github ? githubFields : guestFields;
  const nativeCompact = new Set();
  const pending = new Map();
  return {
    request(m) {
      if (m.method !== 'tools/call') return;
      const name = m.params?.name;
      const fields = columns.get(name);
      if (!fields) return;
      const args = m.params.arguments ??= {};
      const compact = args.compact !== false;
      if (!github && nativeCompact.has(name)) {
        args.compact = compact;
        return;
      }
      delete args.compact;
      if (!compact) return;
      if (github) args.fields ??= fields;
      else pending.set(m.id, fields);
    },
    response(m) {
      if ('method' in m) return;
      const fields = pending.get(m.id);
      pending.delete(m.id);
      if (fields) project(m.result, fields);
      for (const tool of m.result?.tools ?? []) {
        if (github) delete tool.icons;
        const props = tool.inputSchema?.properties;
        const keys = columns.get(tool.name);
        if (!props || !keys) continue;
        if (!github) {
          if (props.compact) nativeCompact.add(tool.name);
          else nativeCompact.delete(tool.name);
        }
        if (github && props.fields) {
          props.fields.description = tool.name === 'get_file_contents'
            ? 'Override directory fields. Ignored for files.' : 'Override compact fields.';
        }
        props.compact = { type: 'boolean', default: true,
          description: `${keys.join(', ')} by default. false: full records.` };
      }
    },
    failed(id) { pending.delete(id); },
  };
}

export async function serveRemote(guest) {
  const github = !guest;
  const { url, token } = guest ?? githubSettings();
  const policy = compactPolicy(github);
  const headers = { Authorization: `Bearer ${token}` };
  if (github) headers['X-MCP-Tools'] = githubTools.join(',');
  const local = new StdioServerTransport();
  const http = new StreamableHTTPClientTransport(url, {
    requestInit: { headers, redirect: 'error' },
  });
  let initId, closing = false;
  const close = async () => {
    if (closing) return;
    closing = true;
    const deadline = setTimeout(() => process.exit(), 1800).unref();
    try { await http.terminateSession(); } catch { /* The remote may be offline. */ }
    await http.close();
    await local.close();
    clearTimeout(deadline);
  };
  local.onmessage = m => {
    if (m.method === 'initialize') initId = m.id;
    policy.request(m);
    http.send(m).catch(e => {
      policy.failed(m.id);
      if ('method' in m && 'id' in m && !closing) {
        const service = github ? 'GitHub' : 'VMware';
        const message = `${service}: comprueba URL, red y token${e.code > 0 ? ` (HTTP ${e.code})` : ''}.`;
        local.send({ jsonrpc: '2.0', id: m.id, error: { code: -32000, message } }).catch(close);
      }
    });
  };
  http.onmessage = m => {
    if (m.id === initId && m.result?.protocolVersion) http.setProtocolVersion(m.result.protocolVersion);
    policy.response(m);
    local.send(m).catch(close);
  };
  local.onerror = () => { console.error('Entrada stdio inválida.'); void close(); };
  await http.start();
  await local.start();
  process.stdin.once('end', close);
  process.once('SIGINT', close);
  process.once('SIGTERM', close);
}
