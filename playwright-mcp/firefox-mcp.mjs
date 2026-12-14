// Un solo perfil persistente. El ejecutable abre la pantalla privada bajo demanda.
import "./reuse-firefox.mjs";
import { homedir } from "node:os";
import { join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const data = join(homedir(), ".local/share/opencode");
const cli = process.env.PLAYWRIGHT_MCP_CLI ??
  join(data, "mcp-portatil/node_modules/@playwright/mcp/cli.js");
const profile = process.env.PLAYWRIGHT_USER_DATA_DIR ?? join(data, "playwright-firefox");
const firefox = fileURLToPath(new URL("../computer-use-linux/firefox-virtual", import.meta.url));

process.argv = [
  process.execPath, cli, "--browser", "moz-firefox",
  "--executable-path", firefox, "--user-data-dir", profile,
  "--snapshot-mode", "none", "--codegen", "none", "--console-level", "error",
  ...process.argv.slice(2),
];
await import(pathToFileURL(cli));
