import test, {after} from "node:test";
import assert from "node:assert/strict";
import { rm, writeFile, mkdtemp, readFile, symlink } from "node:fs/promises";
import { existsSync } from "node:fs";
import { homedir, tmpdir } from "node:os";
import { execFileSync } from "node:child_process";
import { join } from "node:path";
import { spawn } from "node:child_process";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StdioClientTransport } from "@modelcontextprotocol/sdk/client/stdio.js";
const root = await mkdtemp(join(existsSync("/tmp/opencode") ? "/tmp/opencode" : tmpdir(), "video-editor-mcp-"));
after(() => rm(root, {recursive:true,force:true}));
const input = join(root, "synthetic.mp4"), output = join(root, "cut.mp4");
await new Promise((resolve, reject) => { const p = spawn("ffmpeg", ["-hide_banner","-loglevel","error","-f","lavfi","-i","color=c=blue:s=320x180:r=10","-f","lavfi","-i","sine=frequency=440:sample_rate=48000","-t","2","-c:v","libx264","-c:a","aac","-shortest",input]); p.on("close", c => c ? reject(new Error(`ffmpeg ${c}`)) : resolve()); });
test("MCP initialize/list responds and includes safe tools", async () => {
  const transport = new StdioClientTransport({ command: process.execPath, args: ["server.mjs"], cwd: new URL(".", import.meta.url).pathname, env: { ...process.env, VIDEO_EDITOR_ROOT: root } });
  const client = new Client({ name: "video-editor-test", version: "1.0" }, { capabilities: {} });
  await client.connect(transport);
  const catalog = await client.listTools();
  const names = catalog.tools.map(t => t.name);
  assert.ok(names.includes("video_review_av"));
  assert.ok(names.includes("video_probe")); assert.ok(names.includes("video_render")); assert.ok(names.includes("video_export_mlt"));
  for(const name of ["qc","captions","transcribe","project_build","timeline_render","proxy","stabilize","job_status","compare"]){
    assert.ok(names.includes("video_"+name),name);
  }
  const renderArgs={input,output:join(root,"qc.mp4"),qc_profile:{width:320,height:180,fps:10}};
  const plan=await client.callTool({name:"video_render",arguments:{...renderArgs,dry_run:true}});
  assert.equal(JSON.parse(plan.content[0].text).status,"dry_run");
  assert.equal(existsSync(renderArgs.output),false);
  const rendered=await client.callTool({name:"video_render",arguments:renderArgs});
  const verified=JSON.parse(rendered.content[0].text).qc;
  assert.equal(verified.checks.faststart.pass,true);
  assert.equal(verified.checks.decode.pass,true);
  assert.equal(verified.checks.freeze_starts_s.pass,false);
  const meta=await client.callTool({name:"video_probe",arguments:{input}});
  assert.equal(JSON.parse(meta.content[0].text).metadata.streams[0].width,320);
  const response = await client.callTool({ name: "video_cut", arguments: { input, output, start: 0, duration: 1, reencode: true } });
  assert.equal(response.isError, false); assert.match(response.content[0].text, /"ok":true/);
  assert.ok((await import("node:fs")).existsSync(output));
  const refused = await client.callTool({ name: "video_probe", arguments: { input: "/etc/passwd" } });
  assert.equal(refused.isError, true);
  const duplicate = await client.callTool({ name: "video_cut", arguments: { input, output, start: 0, duration: 1, reencode: true } });
  assert.equal(duplicate.isError, true);
  await client.close();
});

test("managed revisions, atomic failure, snapshot, restore, scoped render", async t => {
  const client = new Client({ name:"timeline-test", version:"1" });
  await client.connect(new StdioClientTransport({command:process.execPath,args:["server.mjs"],
    cwd:new URL(".",import.meta.url).pathname,env:{...process.env,VIDEO_EDITOR_ROOT:root}}));
  t.after(() => client.close());
  const call = async (op,args,error=false) => {
    const r = await client.callTool({name:`video_project_${op}`,arguments:args});
    assert.equal(!!r.isError,error,r.content[0].text);
    return JSON.parse(r.content[0].text);
  };
  const base = join(root,"base.mlt"), edited = join(root,"changed.mlt");
  const insert = {op:"insert",id:"a",input,at:0,start:0,end:20};
  const create = {output:base,edits:[insert]};
  const plan = await call("patch",create);
  assert.equal(plan.status,"dry_run");
  assert.ok(!existsSync(base));
  const first = await call("patch",{...create,dry_run:false});
  assert.equal(plan.revision,first.revision);
  assert.equal((await call("patch",{...create,dry_run:false})).status,"reused");
  const original = await readFile(base);
  const source = {input:base,expected_revision:first.revision};
  const patch = {...source,output:edited,dry_run:false,edits:[
    {op:"split",id:"a",at:10,new_id:"b"},{op:"move",id:"b",at:0},
    {op:"trim",id:"a",start:1,end:9},{op:"marker",id:"a",label:"fin"},
    {op:"gain",id:"a",db:-3},{op:"fade",id:"a",frames:2}]};
  assert.equal((await call("patch",{...patch,expected_revision:"0".repeat(64)},true)).error,"STALE_REVISION");
  await call("patch",{...patch,edits:[...patch.edits,{op:"delete",id:"unknown"}]},true);
  await call("patch",{...patch,edits:[{op:"trim",id:"a",start:0,end:21}]},true);
  assert.ok(!existsSync(edited));
  const changed = await call("patch",patch);
  assert.equal(changed.frames,18);
  const page = await call("inspect",{input:edited,limit:1});
  assert.equal(page.items[0].id,"b");
  assert.equal(page.next,1);
  assert.equal(page.revision,changed.revision);
  const v2 = {input:edited,expected_revision:changed.revision};
  const next = await call("patch",{...v2,output:join(root,"v3.mlt"),edits:[
    {op:"delete",id:"b"},{op:"replace",id:"a",input,start:0,end:16}]});
  assert.equal(next.frames,16);
  const backup = join(root,"backup.mlt"), restored = join(root,"restored.mlt");
  await call("snapshot",{...source,output:backup,dry_run:true});
  assert.equal(existsSync(backup),false);
  await call("snapshot",{...source,output:backup});
  await call("snapshot",{...source,input:backup,output:restored});
  assert.deepEqual(await readFile(restored),original);
  assert.deepEqual(await readFile(base),original);
  const link = join(root,"alias.mlt");
  await symlink(base,link);
  await call("inspect",{input:link},true);
  await call("snapshot",{...source,output:edited},true);
  if (process.env.TEST_MELT || existsSync(join(homedir(),".local/opt/ea-mlt-26.12/usr/bin/melt"))) {
    for (const [start,end] of [[0,18],[8,15]]) {
      const out = join(root,`preview${start}.mp4`);
      const r = await call("render",{...v2,output:out,start,end});
      assert.equal(r.frames,end-start);
      execFileSync("ffmpeg",["-v","error","-xerror","-i",out,"-f","null","-"]);
      const streams = execFileSync("ffprobe",["-v","error","-show_entries","stream=codec_type","-of","csv=p=0",out]).toString();
      assert.match(streams,/audio/);
      if (!start) {
        const pcm = execFileSync("ffmpeg",["-v","error","-i",out,"-ac","1","-ar","8000","-f","s16le","-"]);
        const rms = offset => Math.sqrt(Array.from({length:2400},(_,i)=>pcm.readInt16LE((i+offset)*2)**2).reduce((a,b)=>a+b)/2400);
        const ratio = rms(9600)/rms(2400);
        assert.ok(ratio > 0.62 && ratio < 0.8,`-3dB gain: ${ratio}`);
      }
      const rgb = execFileSync("ffmpeg",["-v","error","-i",out,"-vf","scale=1:1","-pix_fmt","rgb24","-f","rawvideo","-"]);
      assert.equal(rgb.length,(end-start)*3);
      assert.ok(rgb[2]>210 && rgb[0]<20,`expected blue, got ${rgb.subarray(0,3).join(",")}`);
      assert.ok(rgb[(10-start)*3+2]<30,"fade starts on black");
      assert.ok(rgb[(13-start)*3+2]>200,"fade returns to blue");
    }
    t.diagnostic("melt full + range: decode and audio OK");
  }
  await writeFile(input,"changed");
  assert.equal((await call("patch",patch,true)).ok,false);
});
