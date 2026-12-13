import { execFileSync } from "node:child_process";

export const scope = "https://www.googleapis.com/auth/gmail.readonly";
const key = ["application", "opencode-gmail-readonly", "profile", "default"];

export async function exchange(params) {
  const response = await fetch("https://oauth2.googleapis.com/token", {
    method: "POST", body: new URLSearchParams(params), redirect: "error",
    signal: AbortSignal.timeout(20000),
  });
  const data = await response.json();
  if (!response.ok || !data.access_token || data.scope !== scope) {
    throw new Error("Google no confirmó acceso exclusivo de lectura. Repite el inicio de sesión.");
  }
  return data;
}

export function save(credentials) {
  execFileSync("secret-tool", ["store", "--label=OpenCode Gmail (solo lectura)", ...key],
    { input: JSON.stringify(credentials), stdio: "pipe", timeout: 30000 });
}

let cached;
export async function accessToken() {
  if (cached?.until > Date.now()) return cached.token;
  let credentials;
  try {
    credentials = JSON.parse(execFileSync("secret-tool", ["lookup", ...key],
      { stdio: "pipe", timeout: 10000 }));
  } catch {
    throw new Error("Desbloquea el llavero o ejecuta node ~/Proyectos/MCP/gmail-mcp/login.mjs");
  }
  const data = await exchange({ ...credentials, grant_type: "refresh_token" });
  cached = { token: data.access_token, until: Date.now() + (data.expires_in - 90) * 1000 };
  return cached.token;
}
