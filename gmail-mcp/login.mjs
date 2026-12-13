import { createServer } from "node:http";
import { randomBytes, createHash } from "node:crypto";
import { execFileSync, spawn } from "node:child_process";
import { readFileSync } from "node:fs";
import { exchange, save, scope } from "./oauth.mjs";

async function login() {
  const file = process.argv[2] || execFileSync("zenity", ["--file-selection",
    "--title=Selecciona el JSON del cliente de escritorio de Google", "--file-filter=*.json"],
    { encoding: "utf8" }).trim();
  const { client_id, client_secret } = JSON.parse(readFileSync(file, "utf8")).installed;
  if (!client_id?.endsWith(".apps.googleusercontent.com") || !client_secret) throw Error();
  const state = randomBytes(32).toString("base64url");
  const code_verifier = randomBytes(48).toString("base64url");
  const server = createServer();
  await new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(0, "127.0.0.1", resolve);
  });
  const redirect_uri = `http://127.0.0.1:${server.address().port}/`;
  const params = new URLSearchParams({
    client_id, redirect_uri, state, scope, response_type: "code", access_type: "offline",
    prompt: "select_account consent", code_challenge_method: "S256",
    code_challenge: createHash("sha256").update(code_verifier).digest("base64url"),
  });
  const timer = setTimeout(() => server.close(), 300000);
  let used = false;
  server.on("request", async (req, res) => {
    const url = new URL(req.url, redirect_uri);
    if (used || url.pathname !== "/" || url.searchParams.get("state") !== state) {
      return res.writeHead(400).end();
    }
    used = true;
    clearTimeout(timer);
    server.close();
    res.setHeader("Content-Type", "text/plain; charset=utf-8");
    res.setHeader("Cache-Control", "no-store");
    try {
      const code = url.searchParams.get("code");
      if (!code) throw Error();
      const data = await exchange({ client_id, client_secret, code, redirect_uri,
        code_verifier, grant_type: "authorization_code" });
      if (!data.refresh_token) throw Error();
      save({ client_id, client_secret, refresh_token: data.refresh_token });
      res.end("Gmail conectado a OpenCode en modo solo lectura. Puedes cerrar esta pestaña.");
    } catch {
      process.exitCode = 1;
      res.writeHead(400).end("No se pudo autorizar Gmail. Revisa el consentimiento y el llavero.");
    }
  });
  const link = `https://accounts.google.com/o/oauth2/v2/auth?${params}`;
  spawn("xdg-open", [link], { stdio: "ignore" });
}

login().catch(() => {
  console.error("Selecciona el JSON de un cliente OAuth de tipo Aplicación de escritorio.");
  process.exitCode = 1;
});
