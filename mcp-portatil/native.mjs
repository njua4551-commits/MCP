import { accessSync, constants, existsSync, statSync } from 'node:fs';
import { spawn } from 'node:child_process';
import { homedir } from 'node:os';
import { delimiter, dirname, isAbsolute, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const kit = dirname(fileURLToPath(import.meta.url));
const userBin = join(homedir(), '.local', 'bin');
const windows = process.platform === 'win32';

function findExecutable(name, extraDirs = []) {
  const filename = windows ? `${name}.exe` : name;
  const dirs = [...(process.env.PATH || '').split(delimiter), ...extraDirs];
  for (const dir of dirs.filter(isAbsolute)) {
    const path = join(dir, filename);
    try {
      accessSync(path, constants.X_OK);
      if (statSync(path).isFile()) return path;
    } catch { /* Probar el siguiente directorio. */ }
  }
}

function launch(command, args, hint, env = process.env) {
  // El hijo habla MCP directamente por los mismos pipes; no se interpone un shell.
  const child = spawn(command, args, { stdio: 'inherit', windowsHide: true, env });
  const stop = () => child.kill();
  process.once('SIGTERM', stop);
  process.once('SIGINT', stop);
  child.once('error', error => console.error(`${hint} (${error.code || error.message})`));
  child.once('close', code => {
    process.off('SIGTERM', stop);
    process.off('SIGINT', stop);
    process.exitCode = code === 0 ? 0 : (code > 0 ? code : 1);
  });
}

export function desktop() {
  const backends = {
    linux: ['computer-use-linux', 'mcp', [userBin, join(homedir(), '.cargo', 'bin')]],
    win32: ['windows-mcp', 'serve', [userBin]],
    darwin: ['peekaboo', 'mcp', ['/opt/homebrew/bin', '/usr/local/bin']],
  };
  const backend = backends[process.platform];
  if (!backend) throw new Error(`Sin escritorio nativo para ${process.platform}. Conecta por MCP al equipo que tiene la sesión gráfica.`);
  const [name, arg, dirs] = backend;
  const override = process.env.MCP_DESKTOP_BIN;
  if (override && !isAbsolute(override)) throw new Error('MCP_DESKTOP_BIN debe ser la ruta absoluta al ejecutable nativo.');
  const hint = `No se pudo iniciar ${name}. Instálalo en este equipo o indica su ruta con MCP_DESKTOP_BIN.`;
  const command = override || findExecutable(name, dirs);
  if (!command) throw new Error(hint);
  launch(command, [arg], hint);
}

export function vmware(visual) {
  let script = join(kit, 'vmware', 'server.py');
  let python = process.env.MCP_PYTHON;
  if (visual) {
    if (!windows) throw new Error('vmware-visual-mcp necesita un host Windows. Para Workstation/Fusion usa vmware; para la versión visual conecta al MCP de ese host.');
    const dir = join(kit, '..', 'vmware-visual-mcp');
    script = join(dir, 'server.py');
    if (!existsSync(script)) throw new Error('Para vmware-visual-mcp descarga el repositorio completo, incluida la carpeta vmware-visual-mcp.');
    const venv = join(dir, '.venv', 'Scripts', 'python.exe');
    if (!python && existsSync(venv)) python = venv;
  }
  const args = [];
  if (!python && windows) {
    // Preferir el lanzador de Python 3 al alias de Microsoft Store.
    python = findExecutable('py');
    if (python) args.push('-3');
  }
  python ||= windows ? 'python' : 'python3';
  launch(python, [...args, script], 'No se pudo iniciar Python 3. Revisa MCP_PYTHON.', {
    ...process.env, PYTHONUTF8: '1', PYTHONIOENCODING: 'utf-8',
  });
}

export async function serveHttp(id, port, serverEnv) {
  if (!/^[0-9]+$/.test(port) || Number(port) < 1 || Number(port) > 65535) throw new Error('Puerto inválido (1–65535).');
  const token = process.env.MCP_PROXY_AUTH_TOKEN;
  if (!token || /\s/.test(token)) throw new Error('Define MCP_PROXY_AUTH_TOKEN con un token privado sin espacios antes de iniciar HTTP.');
  const uvx = findExecutable('uvx', [userBin, '/opt/homebrew/bin', '/usr/local/bin']);
  if (!uvx) throw new Error('El transporte HTTP opcional necesita uv (uvx).');
  const { getDefaultEnvironment } = await import('@modelcontextprotocol/sdk/client/stdio.js');
  // Esta versión exige Bearer en las peticiones y elimina el token antes de iniciar el MCP hijo.
  launch(uvx, ['--from', 'mcp-proxy==0.15.2', 'mcp-proxy', '--host', '127.0.0.1',
    '--port', port, '--pass-environment', '--', process.execPath, join(kit, 'mcp.mjs'), 'serve', id],
  'No se pudo iniciar el transporte HTTP.', { ...getDefaultEnvironment(), ...serverEnv, MCP_PROXY_AUTH_TOKEN: token });
}
