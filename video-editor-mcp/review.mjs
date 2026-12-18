import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StdioClientTransport } from "@modelcontextprotocol/sdk/client/stdio.js";
import { fileURLToPath } from "node:url";
import { resolve, join, extname } from "node:path";
import { mkdtemp, copyFile, writeFile, mkdir, rm } from "node:fs/promises";
import { tmpdir } from "node:os";

const [media, report, destination, ...marks] = process.argv.slice(2);
if (!destination) throw Error("review.mjs MEDIA REPORT.json NEW_DIRECTORY [SECONDS ...]");
process.umask(0o077);
const root = await mkdtemp(join(tmpdir(), "review-"));
const client = new Client({name:"local-av-review", version:"1.0"});
async function call(name, args) {
  const result = await client.callTool({name, arguments:args}, undefined, {timeout:125000});
  const data = JSON.parse(result.content[0].text);
  if (result.isError || data.ok !== true) throw Error(data.error || "MCP failure");
  return data;
}
try {
  const input = join(root, "video" + extname(media));
  const metadata = join(root, "input.json");
  const output = join(root, "frames.png");
  await copyFile(media,input);
  await copyFile(report,metadata);
  await client.connect(new StdioClientTransport({
    command:process.execPath, args:[fileURLToPath(new URL("./server.mjs", import.meta.url))],
    env:{VIDEO_EDITOR_ROOT:root}
  }));
  const review = await call("video_review_av",{input,report:metadata,marks:marks.map(Number)});
  await call("video_frames",{input,output,times:review.times,dry_run:false});
  await mkdir(destination);
  await copyFile(output,join(destination,"frames.png"));
  await writeFile(join(destination,"review.json"),JSON.stringify(review,null,2),{flag:"wx"});
  console.log(resolve(destination));
} finally {
  try { await client.close(); } finally { await rm(root,{recursive:true,force:true}); }
}
