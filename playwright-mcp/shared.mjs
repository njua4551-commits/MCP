// Bridge stdio to a per-user coordinator. No TCP listener or browser debugging port.
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdirSync, lstatSync } from "node:fs";
import { connect } from "node:net";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { setTimeout as delay } from "node:timers/promises";

const dir = join(process.env.XDG_RUNTIME_DIR || `/run/user/${process.getuid()}`, "oc-playwright");
mkdirSync(dir, { mode: 0o700, recursive: true });
const stat = lstatSync(dir);
if (!stat.isDirectory() || stat.uid !== process.getuid() || (stat.mode & 0o077))
  throw Error("Directorio de coordinación inseguro.");
const path = join(dir, "mcp.sock");
async function open() {
  const socket = connect(path);
  await once(socket, "connect");
  return socket;
}
let socket;
for (let attempt = 0; !socket; attempt++) {
  try {
    socket = await open();
  } catch (error) {
    if (!["ENOENT", "ECONNREFUSED"].includes(error.code) || attempt >= 80) throw error;
    if (attempt % 20 === 0) {
      const child = spawn("flock", ["-n", "-F", join(dir, "lock"), process.execPath,
        fileURLToPath(new URL("./broker.mjs", import.meta.url)), path],
        { detached: true, stdio: "ignore" });
      child.unref();
    }
    await delay(75);
  }
}
process.stdin.pipe(socket).pipe(process.stdout);
socket.on("error", e => console.error(e.message));
socket.on("close", () => process.stdin.destroy());
