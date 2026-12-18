#!/usr/bin/env node
import { existsSync, mkdirSync, statSync, lstatSync, mkdtempSync, rmSync, linkSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, extname, isAbsolute, join, resolve, sep } from "node:path";
import { homedir } from "node:os";
import { spawn } from "node:child_process";
import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import { z } from "zod";
import { current, scheduler } from "./jobs.mjs";
import { quality } from "./quality.mjs";
import { captions } from "./captions.mjs";
import { timeline } from "./timeline.mjs";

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
    const job=current.getStore();
    if(job?.reason)return resolvePromise({ok:false,stdout:"",stderr:job.reason});
    if(job)timeout=(job.timeout+2)*1000;
    const child = spawn(command, args, { detached:!!(request||job) && process.platform !== "win32", stdio: [request ? "pipe" : "ignore", "pipe", "pipe"], env: { PATH: process.env.PATH, LANG: "C", LC_ALL: "C", VIDEO_JOB_TIMEOUT:String(job?.timeout??300), OMP_NUM_THREADS:"2" } });
    if(job)job.child=child;
    if (request) {
      child.stdin.on("error", () => {});
      child.stdin.end(JSON.stringify(request));
    }
    let stdout = "", stderr = "", done = false;
    const finish = (result) => { if (!done) { done = true; clearTimeout(timer); resolvePromise(result); } };
    child.stdout.setEncoding("utf8");
    child.stdout.on("data", d => { stdout += d; if (stdout.length > 524288) stdout = stdout.slice(-524288); });
    child.stderr.on("data", d => { stderr += d; if (stderr.length > 20000) stderr = stderr.slice(-20000); });
    child.on("error", e => finish({ ok: false, code: null, stdout, stderr: e.message }));
    child.on("close", code => {if(job)delete job.child;finish({ ok: code === 0, code, stdout, stderr });});
    const timer = setTimeout(() => {
      if ((request||job) && process.platform !== "win32" && child.pid) {
        try { process.kill(-child.pid, "SIGKILL"); } catch { child.kill("SIGKILL"); }
      } else child.kill("SIGKILL");
      finish({ ok: false, code: null, stdout, stderr: "Tiempo agotado." });
    }, timeout);
  });
}
function result(r, output) { return r.ok ? text({ ok: true, ...output, stderr: r.stderr.slice(-2000) }) : text({ ok: false, code: r.code, error: r.stderr.slice(-4000) || r.stdout.slice(-2000) }, true); }
const server = new McpServer({ name: "video-editor-mcp", version: "0.3.1" });
const expectedMedia = {
  expected_frames:z.number().int().positive().optional().describe("Cuadros decodificados esperados en la salida."),
  expected_channels:z.number().int().min(1).max(32).optional().describe("Canales esperados en el primer audio.")
};
const enqueue=scheduler(server,ROOT);
function queued(name,spec,handler){
  const render=name.endsWith("_render");
  const schema={...spec.inputSchema};
  if(render)schema.qc_profile=z.strictObject({...expectedMedia,width:z.number().int().positive(),height:z.number().int().positive(),
    fps:z.number().positive().optional(),target_lufs:z.number().min(-60).max(-5).default(-16)}).optional();
  const legacy=!schema.dry_run && !!schema.output;
  if(legacy)schema.dry_run=z.boolean().default(false);
  enqueue(name,{...spec,inputSchema:schema},async({qc_profile,...args})=>{
    if(legacy){
      if(args.dry_run){
        for(const key of ["input","audio","subtitles","project"])if(args[key])safePath(args[key],true);
        const dst=safePath(args.output);
        if(existsSync(dst))throw Error("OUTPUT_EXISTS");
        return text({ok:true,status:"dry_run",output:dst,scope:"paths_only"});
      }
      delete args.dry_run;
    }
    const result=await handler(args);
    if(!render||result.isError||args.dry_run||!qc_profile)return result;
    const file=safePath(args.output,true);
    const check=await run("python3",["-I",fileURLToPath(new URL("./qc.py",import.meta.url))],120000,
      {root:ROOT,args:{input:file,...qc_profile},ffmpeg:FFMPEG,ffprobe:FFPROBE});
    const data=JSON.parse(result.content[0].text);
    try{data.qc=JSON.parse(check.stdout);}catch{data.qc={ok:false,error:"QC_INCOMPLETE"};}
    return text(data,!check.ok);
  });
}
const projectScript = fileURLToPath(new URL("./project.py", import.meta.url));
const frame = z.number().int().min(0).max(100000000);
const id = z.string().regex(/^[a-zA-Z][a-zA-Z0-9_-]{0,47}$/);
const revision = z.string().regex(/^[0-9a-f]{64}$/);
const pathArg = z.string().min(1).max(2048);
const qc = {video_qc:{
  description:"MP4 con ruta absoluta local: perfil, cuadros y canales opcionales, faststart, negros, congelados, LUFS y pico. No aprueba publicación.",
  readOnly:true,inputSchema:{input:pathArg,width:z.number().int().positive().default(1080),height:z.number().int().positive().default(1920),
    fps:z.number().positive().max(240).optional(),target_lufs:z.number().min(-60).max(-5).default(-16),
    ...expectedMedia,lufs_tolerance:z.number().min(0).max(5).default(1)}
}};
const stabilize = {video_stabilize:{
  description:"Estabiliza un MP4 en dos pasadas con vidstab. Revisá recorte y movimiento.",
  readOnly:false,inputSchema:{input:pathArg,output:pathArg,smoothing:z.number().int().min(1).max(60).default(10),dry_run:z.boolean().default(true)}
}};
for(const [module,tools] of Object.entries({quality,captions,timeline,qc,stabilize})){
  for(const [tool,spec] of Object.entries(tools)){
    const script=fileURLToPath(new URL(`./${module}.py`,import.meta.url));
    const schema=spec.inputSchema.shape??spec.inputSchema;
    const register=tool==="video_probe"?server.registerTool.bind(server):queued;
    register(tool,{description:spec.description,inputSchema:schema,
      annotations:{readOnlyHint:spec.readOnly,destructiveHint:false,openWorldHint:false}},async args=>{
      const req={root:ROOT,tool,args,ffmpeg:FFMPEG,ffprobe:FFPROBE,whisper:WHISPER,model:MODEL,
        mlt_prefix:process.env.VIDEO_EDITOR_MLT_PREFIX||join(homedir(),".local/opt/ea-mlt-26.12/usr")};
      const r=await run("python3",["-I",script],120000,req);
      let data;
      try{data=JSON.parse(r.stdout);}catch{
        data={ok:false,error:r.stderr.slice(-400)||"Respuesta incompleta. Revisá el límite de tiempo y las dependencias."};
      }
      return text({schema_version:1,...data},!r.ok||data.ok===false);
    });
  }
}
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
queued("video_project_snapshot", {
  description:"Copia exacta o restauración de una versión MLT/Kdenlive en la misma carpeta, sin sobrescribir ni duplicar medios.",
  inputSchema:{input:pathArg,expected_revision:revision,output:pathArg},annotations:{destructiveHint:false},
}, args => project({...args,action:"snapshot"}));
queued("video_project_render", {
  description:"Render MP4 de MLT gestionado con melt; tramo de montaje [start,end) en cuadros o pieza completa. Verifica cantidad de cuadros.",
  inputSchema:{input:pathArg,expected_revision:revision,output:pathArg,start:frame.default(0),end:frame.optional()},
  annotations:{destructiveHint:false},
}, args => project({...args,action:"render"}));

server.registerTool("video_workspace", {
  description: "Describe la raíz autorizada y las dependencias disponibles.",
  annotations: { readOnlyHint: true },
}, async () => text({ root: ROOT, ffmpeg: FFMPEG, ffprobe: FFPROBE, whisper: WHISPER, whisper_model: MODEL, whisper_available: existsSync(WHISPER) && existsSync(MODEL) }));

queued("video_cut", {
  description: "Corta un segmento sin recodificar cuando es posible; crea una salida nueva y nunca sobrescribe.",
  inputSchema: { input: z.string(), output: z.string(), start: z.number().min(0), duration: z.number().positive(), reencode: z.boolean().default(false) },
}, async ({ input, output, start, duration, reencode }) => {
  if(![".mp4",".mov",".mkv",".webm",".wav",".mp3",".m4a"].includes(extname(output).toLowerCase()))throw Error("OUTPUT_FORMAT");
  const src = safePath(input, true), dst = outputPath(output, extname(output).toLowerCase());
  const args = ["-hide_banner", "-y", "-ss", String(start), "-i", src, "-t", String(duration), ...(reencode ? ["-c:v", "libx264", "-c:a", "aac"] : ["-c", "copy"]), dst];
  return result(await run(FFMPEG, args), { input: src, output: dst, start, duration, reencode });
});

queued("video_render", {
  description: "Renderiza una edición reproducible con filtros permitidos: escala y fps.",
  inputSchema: { input: z.string(), output: z.string(), width: z.number().int().min(160).max(7680).optional(), height: z.number().int().min(90).max(4320).optional(), fps: z.number().min(1).max(120).optional(), crf: z.number().int().min(0).max(51).default(20) },
}, async ({ input, output, width, height, fps, crf }) => {
  const src = safePath(input, true), dst = outputPath(output, ".mp4");
  const filters = [width && height ? `scale=${width}:${height}` : "", fps ? `fps=${fps}` : ""].filter(Boolean);
  if(!!width!==!!height)throw Error("WIDTH_AND_HEIGHT_REQUIRED");
  const dir=mkdtempSync(join(dirname(dst),".render-")), tmp=join(dir,"master.mp4");
  try{
    const args = ["-hide_banner", "-y", "-i", src, "-c:v", "libx264", "-threads","3","-preset", "medium", "-crf", String(crf), "-pix_fmt","yuv420p","-c:a", "aac","-ar","48000","-movflags","+faststart", ...(filters.length ? ["-vf", filters.join(",")] : []), tmp];
    const r=await run(FFMPEG,args);
    if(r.ok)linkSync(tmp,dst);
    return result(r, { input: src, output: dst, filters, crf });
  }finally{rmSync(dir,{recursive:true,force:true});}
});

queued("video_audio", {
  description: "Reemplaza o mezcla audio desde otro archivo dentro de la raíz autorizada.",
  inputSchema: { input: z.string(), audio: z.string(), output: z.string(), mix: z.boolean().default(false) },
}, async ({ input, audio, output, mix }) => {
  const src = safePath(input, true), track = safePath(audio, true), dst = outputPath(output, ".mp4");
  const args = ["-hide_banner", "-y", "-i", src, "-i", track, ...(mix ? ["-filter_complex", "[0:a][1:a]amix=inputs=2:duration=first[a]", "-map", "0:v:0", "-map", "[a]"] : ["-map", "0:v:0", "-map", "1:a:0"]), "-c:v", "copy", "-c:a", "aac", "-shortest", dst];
  return result(await run(FFMPEG, args), { input: src, audio: track, output: dst, mix });
});

queued("video_subtitles", {
  description: "Quema subtítulos SRT dentro de la raíz autorizada en una salida MP4.",
  inputSchema: { input: z.string(), subtitles: z.string(), output: z.string() },
}, async ({ input, subtitles, output }) => {
  const src = safePath(input, true), srt = safePath(subtitles, true), dst = outputPath(output, ".mp4");
  if (/['\\:;[\],\n\r]/.test(srt)) throw new Error("Usá una ruta de subtítulos simple.");
  const escaped = srt;
  return result(await run(FFMPEG, ["-hide_banner", "-y", "-i", src, "-vf", `subtitles='${escaped}'`, "-c:v", "libx264", "-c:a", "copy", dst]), { input: src, subtitles: srt, output: dst });
});

queued("video_preview", {
  description: "Genera una vista previa pequeña y ligera en MP4.",
  inputSchema: { input: z.string(), output: z.string(), seconds: z.number().positive().max(120).default(15) },
}, async ({ input, output, seconds }) => {
  const src = safePath(input, true), dst = outputPath(output, ".mp4");
  return result(await run(FFMPEG, ["-hide_banner", "-y", "-i", src, "-t", String(seconds), "-vf", "scale=-2:360", "-c:v", "libx264", "-preset", "veryfast", "-crf", "30", "-c:a", "aac", dst]), { input: src, output: dst, seconds });
});

queued("video_export_mlt", {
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
