#!/usr/bin/env node
import { existsSync, mkdirSync, statSync, lstatSync, mkdtempSync, rmSync, linkSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, extname, isAbsolute, join, resolve, sep } from "node:path";
import { homedir } from "node:os";
import { spawn } from "node:child_process";
import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import { z } from "zod";

const ROOT = resolve(process.env.VIDEO_EDITOR_ROOT || join(homedir(), ".local/share/opencode/video-workspace"));
const FFMPEG = process.env.VIDEO_EDITOR_FFMPEG || "ffmpeg";
const FFPROBE = process.env.VIDEO_EDITOR_FFPROBE || "ffprobe";
const WHISPER = process.env.VIDEO_EDITOR_WHISPER || join(homedir(), ".local/lib/opencode-av/whisper-cli");
const MODEL = process.env.VIDEO_EDITOR_WHISPER_MODEL || join(homedir(), ".local/lib/opencode-av/ggml-base.bin");
mkdirSync(ROOT, { recursive: true, mode: 0o700 });

const text = (value, isError = false) => ({ content: [{ type: "text", text: typeof value === "string" ? value : JSON.stringify(value) }], isError });
function safePath(input, mustExist = false) {
  if (!isAbsolute(input)) throw new Error("La ruta debe ser absoluta.");
  const path = resolve(input);
  if (path !== ROOT && !path.startsWith(ROOT + sep)) throw new Error(`Ruta fuera de VIDEO_EDITOR_ROOT: ${ROOT}`);
  for (let p = path; p !== ROOT; p = dirname(p)) {
    if (lstatSync(p, { throwIfNoEntry: false })?.isSymbolicLink()) throw new Error("Enlace simbólico no permitido.");
  }
  if (mustExist && !existsSync(path)) throw new Error("No existe el archivo indicado.");
  if (mustExist && !statSync(path).isFile()) throw new Error("La ruta no es un archivo.");
  return path;
}
function outputPath(input, extension) {
  const path = safePath(input);
  if (extname(path).toLowerCase() !== extension) throw new Error(`La salida debe usar extensión ${extension}.`);
  if (existsSync(path)) throw new Error("La salida ya existe; no se sobrescriben originales ni resultados.");
  mkdirSync(dirname(path), { recursive: true, mode: 0o700 });
  return path;
}
function run(command, args, timeout = 120000, request) {
  return new Promise((resolvePromise) => {
    if (command === FFMPEG || command === FFPROBE) {
      args = args.flatMap(a => a === "-y" ? ["-n"] : a === "-i" ? ["-protocol_whitelist","file","-i"] : [a]);
      if (command === FFPROBE) args.unshift("-protocol_whitelist","file");
    }
    const child = spawn(command, args, { detached:!!request && process.platform !== "win32", stdio: [request ? "pipe" : "ignore", "pipe", "pipe"], env: { PATH: process.env.PATH, LANG: "C", LC_ALL: "C" } });
    if (request) {
      child.stdin.on("error", () => {});
      child.stdin.end(JSON.stringify(request));
    }
    let stdout = "", stderr = "", done = false;
    const finish = (result) => { if (!done) { done = true; clearTimeout(timer); resolvePromise(result); } };
    child.stdout.on("data", d => { stdout += d; if (stdout.length > 20000) stdout = stdout.slice(-20000); });
    child.stderr.on("data", d => { stderr += d; if (stderr.length > 20000) stderr = stderr.slice(-20000); });
    child.on("error", e => finish({ ok: false, code: null, stdout, stderr: e.message }));
    child.on("close", code => finish({ ok: code === 0, code, stdout, stderr }));
    const timer = setTimeout(() => {
      if (request && process.platform !== "win32" && child.pid) {
        try { process.kill(-child.pid, "SIGKILL"); } catch { child.kill("SIGKILL"); }
      } else child.kill("SIGKILL");
      finish({ ok: false, code: null, stdout, stderr: "Tiempo agotado." });
    }, timeout);
  });
}
function result(r, output) { return r.ok ? text({ ok: true, ...output, stderr: r.stderr.slice(-2000) }) : text({ ok: false, code: r.code, error: r.stderr.slice(-4000) || r.stdout.slice(-2000) }, true); }
const server = new McpServer({ name: "video-editor-mcp", version: "0.2.0" });
const projectScript = fileURLToPath(new URL("./project.py", import.meta.url));
const frame = z.number().int().min(0).max(100000000);
const id = z.string().regex(/^[a-zA-Z][a-zA-Z0-9_-]{0,47}$/);
const revision = z.string().regex(/^[0-9a-f]{64}$/);
const pathArg = z.string().min(1).max(2048);
const edit = z.discriminatedUnion("op", [
  z.strictObject({op:z.literal("insert"),id,input:pathArg,at:frame,start:frame,end:frame}),
  z.strictObject({op:z.literal("replace"),id,input:pathArg,start:frame,end:frame}),
  z.strictObject({op:z.literal("trim"),id,start:frame,end:frame}),
  z.strictObject({op:z.literal("split"),id,at:frame,new_id:id}),
  z.strictObject({op:z.literal("move"),id,at:frame}),
  z.strictObject({op:z.literal("delete"),id}),
  z.strictObject({op:z.literal("gain"),id,db:z.number().min(-60).max(12)}),
  z.strictObject({op:z.literal("fade"),id,frames:frame}),
  z.strictObject({op:z.literal("marker"),id,label:z.string().max(100)}),
]);
async function project(request) {
  const prefix = process.env.VIDEO_EDITOR_MLT_PREFIX || join(homedir(), ".local/opt/ea-mlt-26.12/usr");
  const r = await run("python3", ["-I", projectScript, ROOT, FFPROBE, prefix], 300000, request);
  return r.ok ? text(JSON.parse(r.stdout)) : text(r.stdout || r.stderr.slice(-500), true);
}
server.registerTool("video_project_inspect", {
  description:"Inspecciona MLT/Kdenlive sin ejecutarlo. SHA256, perfil, pistas y clips paginados. Solo MLT gestionado admite cambios.",
  inputSchema:{input:pathArg,offset:frame.default(0),limit:z.number().int().min(1).max(12).default(8)},
  annotations:{readOnlyHint:true},
}, args => project({...args,action:"inspect"}));
server.registerTool("video_project_patch", {
  description:"Nueva versión MLT atómica. Sin input crea desde insert; con input exige expected_revision. Rangos fuente [start,end), split en cuadro relativo, move/insert en índice desde 0. dry_run por defecto.",
  inputSchema:{input:pathArg.optional(),expected_revision:revision.optional(),output:pathArg,
    edits:z.array(edit).min(1).max(64),dry_run:z.boolean().default(true)},
  annotations:{destructiveHint:false},
}, args => project({...args,action:"patch"}));
server.registerTool("video_project_snapshot", {
  description:"Copia exacta o restauración de una versión MLT/Kdenlive en la misma carpeta, sin sobrescribir ni duplicar medios.",
  inputSchema:{input:pathArg,expected_revision:revision,output:pathArg},annotations:{destructiveHint:false},
}, args => project({...args,action:"snapshot"}));
server.registerTool("video_project_render", {
  description:"Render MP4 de MLT gestionado con melt; tramo de montaje [start,end) en cuadros o pieza completa. Verifica cantidad de cuadros.",
  inputSchema:{input:pathArg,expected_revision:revision,output:pathArg,start:frame.default(0),end:frame.optional()},
  annotations:{destructiveHint:false},
}, args => project({...args,action:"render"}));

server.registerTool("video_workspace", {
  description: "Describe la raíz autorizada y las dependencias disponibles.",
  annotations: { readOnlyHint: true },
}, async () => text({ root: ROOT, ffmpeg: FFMPEG, ffprobe: FFPROBE, whisper: WHISPER, whisper_model: MODEL, whisper_available: existsSync(WHISPER) && existsSync(MODEL) }));

server.registerTool("video_probe", {
  description: "Lee metadatos de un vídeo/audio dentro de la raíz autorizada.",
  inputSchema: { input: z.string().min(1) },
  annotations: { readOnlyHint: true },
}, async ({ input }) => {
  const file = safePath(input, true);
  const r = await run(FFPROBE, ["-v", "error", "-show_format", "-show_streams", "-of", "json", file]);
  return result(r, { input: file, metadata: r.ok ? JSON.parse(r.stdout) : undefined });
});

server.registerTool("video_cut", {
  description: "Corta un segmento sin recodificar cuando es posible; crea una salida nueva y nunca sobrescribe.",
  inputSchema: { input: z.string(), output: z.string(), start: z.number().min(0), duration: z.number().positive(), reencode: z.boolean().default(false) },
}, async ({ input, output, start, duration, reencode }) => {
  const src = safePath(input, true), dst = outputPath(output, extname(output).toLowerCase() || ".mp4");
  const args = ["-hide_banner", "-y", "-ss", String(start), "-i", src, "-t", String(duration), ...(reencode ? ["-c:v", "libx264", "-c:a", "aac"] : ["-c", "copy"]), dst];
  return result(await run(FFMPEG, args), { input: src, output: dst, start, duration, reencode });
});

server.registerTool("video_render", {
  description: "Renderiza una edición reproducible con filtros permitidos: escala y fps.",
  inputSchema: { input: z.string(), output: z.string(), width: z.number().int().min(160).max(7680).optional(), height: z.number().int().min(90).max(4320).optional(), fps: z.number().min(1).max(120).optional(), crf: z.number().int().min(0).max(51).default(20) },
}, async ({ input, output, width, height, fps, crf }) => {
  const src = safePath(input, true), dst = outputPath(output, ".mp4");
  const filters = [width && height ? `scale=${width}:${height}` : "", fps ? `fps=${fps}` : ""].filter(Boolean);
  const args = ["-hide_banner", "-y", "-i", src, "-c:v", "libx264", "-preset", "medium", "-crf", String(crf), "-c:a", "aac", ...(filters.length ? ["-vf", filters.join(",")] : []), dst];
  return result(await run(FFMPEG, args), { input: src, output: dst, filters, crf });
});

server.registerTool("video_audio", {
  description: "Reemplaza o mezcla audio desde otro archivo dentro de la raíz autorizada.",
  inputSchema: { input: z.string(), audio: z.string(), output: z.string(), mix: z.boolean().default(false) },
}, async ({ input, audio, output, mix }) => {
  const src = safePath(input, true), track = safePath(audio, true), dst = outputPath(output, ".mp4");
  const args = ["-hide_banner", "-y", "-i", src, "-i", track, ...(mix ? ["-filter_complex", "[0:a][1:a]amix=inputs=2:duration=first[a]", "-map", "0:v:0", "-map", "[a]"] : ["-map", "0:v:0", "-map", "1:a:0"]), "-c:v", "copy", "-c:a", "aac", "-shortest", dst];
  return result(await run(FFMPEG, args), { input: src, audio: track, output: dst, mix });
});

server.registerTool("video_subtitles", {
  description: "Quema subtítulos SRT dentro de la raíz autorizada en una salida MP4.",
  inputSchema: { input: z.string(), subtitles: z.string(), output: z.string() },
}, async ({ input, subtitles, output }) => {
  const src = safePath(input, true), srt = safePath(subtitles, true), dst = outputPath(output, ".mp4");
  if (/['\\:;[\],\n\r]/.test(srt)) throw new Error("Usá una ruta de subtítulos simple.");
  const escaped = srt;
  return result(await run(FFMPEG, ["-hide_banner", "-y", "-i", src, "-vf", `subtitles='${escaped}'`, "-c:v", "libx264", "-c:a", "copy", dst]), { input: src, subtitles: srt, output: dst });
});

server.registerTool("video_preview", {
  description: "Genera una vista previa pequeña y ligera en MP4.",
  inputSchema: { input: z.string(), output: z.string(), seconds: z.number().positive().max(120).default(15) },
}, async ({ input, output, seconds }) => {
  const src = safePath(input, true), dst = outputPath(output, ".mp4");
  return result(await run(FFMPEG, ["-hide_banner", "-y", "-i", src, "-t", String(seconds), "-vf", "scale=-2:360", "-c:v", "libx264", "-preset", "veryfast", "-crf", "30", "-c:a", "aac", dst]), { input: src, output: dst, seconds });
});

server.registerTool("video_transcribe", {
  description: "Transcribe localmente con whisper-cli si está instalado; genera texto nuevo.",
  inputSchema: { input: z.string(), output: z.string() },
}, async ({ input, output }) => {
  const src = safePath(input, true), dst = outputPath(output, ".txt");
  if (!existsSync(WHISPER) || !existsSync(MODEL)) return text({ ok: false, error: "Whisper local o su modelo no está disponible.", whisper: WHISPER, model: MODEL }, true);
  const dir = mkdtempSync(join(dirname(dst), ".whisper-"));
  const wav = join(dir, "audio.wav");
  try {
  const audio = await run(FFMPEG, ["-hide_banner", "-y", "-i", src, "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", wav]);
  if (!audio.ok) return result(audio, { input: src });
  const tr = await run(WHISPER, ["-m", MODEL, "-f", wav, "-l", "auto", "--no-timestamps", "-otxt", "-of", join(dir,"result")], 600000);
  if (tr.ok) linkSync(join(dir,"result.txt"),dst);
  return result(tr, { input: src, output: dst });
  } finally { rmSync(dir,{recursive:true,force:true}); }
});

server.registerTool("video_export_mlt", {
  description: "Exporta un proyecto MLT XML editable por Kdenlive, con clips locales dentro de la raíz.",
  inputSchema: { input: z.string(), output: z.string(), title: z.string().max(120).default("Video edit") },
}, async ({ input, output, title }) => {
  const src = safePath(input, true), dst = outputPath(output, ".mlt");
  const probe = await run(FFPROBE, ["-v", "error", "-show_format", "-show_streams", "-of", "json", src]);
  if (!probe.ok) return result(probe, { input: src });
  const metadata = JSON.parse(probe.stdout);
  const stream = metadata.streams?.find(s => s.codec_type === "video") ?? {};
  const [fpsNum, fpsDen] = String(stream.avg_frame_rate || "30/1").split("/").map(Number);
  const frameRateNum = Number.isFinite(fpsNum) && fpsNum > 0 ? fpsNum : 30;
  const frameRateDen = Number.isFinite(fpsDen) && fpsDen > 0 ? fpsDen : 1;
  const duration = Number(metadata.format?.duration || stream.duration || 0);
  const out = Math.max(0, Math.ceil(duration * frameRateNum / frameRateDen) - 1);
  const xmlEscape = value => String(value).replaceAll("&", "&amp;").replaceAll('"', "&quot;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");
  const escaped = xmlEscape(src);
  const width = Number.isInteger(stream.width) ? stream.width : 1920;
  const height = Number.isInteger(stream.height) ? stream.height : 1080;
  const xml = `<?xml version="1.0" encoding="utf-8"?>\n<mlt LC_NUMERIC="C" version="7.0.0" title="${xmlEscape(title)}"><profile description="MCP ${width}x${height}" width="${width}" height="${height}" frame_rate_num="${frameRateNum}" frame_rate_den="${frameRateDen}"/><producer id="producer0"><property name="resource">${escaped}</property><property name="mlt_service">avformat</property></producer><playlist id="playlist0"><entry producer="producer0" in="0" out="${out}"/></playlist><tractor id="tractor0"><track producer="playlist0"/></tractor></mlt>\n`;
  await (await import("node:fs/promises")).writeFile(dst, xml, { mode: 0o600, flag:"wx" });
  return text({ ok: true, output: dst, editable: true, profile: { width, height, frame_rate_num: frameRateNum, frame_rate_den: frameRateDen }, out, duration, note: "Abrir en Kdenlive y verificar duración/perfil." });
});

await server.connect(new StdioServerTransport());
