import test from "node:test";
import assert from "node:assert/strict";
import {mkdtempSync,writeFileSync,rmSync,existsSync} from "node:fs";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {Client} from "@modelcontextprotocol/sdk/client/index.js";
import {StdioClientTransport} from "@modelcontextprotocol/sdk/client/stdio.js";
import {setTimeout as delay} from "node:timers/promises";

test("two stdio clients: exclusion, cancellation, timeout, recovery",async t=>{
  const root=mkdtempSync(join(existsSync("/tmp/opencode")?"/tmp/opencode":tmpdir(),"queue-"));
  const input=join(root,"dummy.mp4"),fake=join(root,"encoder");
  writeFileSync(input,"");
  writeFileSync(fake,'#!/bin/sh\nfor last do :; done\nsleep 1.5\ntouch "$last"\n',{mode:0o700});
  const clients=[];
  t.after(async()=>{await Promise.all(clients.map(c=>c.close()));rmSync(root,{recursive:true,force:true});});
  async function connect(){
    const c=new Client({name:"test",version:"1"});
    clients.push(c);
    await c.connect(new StdioClientTransport({command:process.execPath,args:["server.mjs"],
      env:{...process.env,VIDEO_EDITOR_ROOT:root,VIDEO_EDITOR_FFMPEG:fake}}));
    return async(name,args)=>JSON.parse((await c.callTool({name:"video_"+name,arguments:args})).content[0].text);
  }
  const [a,b]=await Promise.all([connect(),connect()]);
  const submit=(call,i,timeout_s=10)=>call("render",{input,output:join(root,i+".mp4"),background:true,timeout_s,reserve_mb:128});
  const one=await submit(a,1),two=await submit(b,2),three=await submit(a,3);
  assert.equal(one.status,"running");assert.equal(two.status,"queued");assert.equal(three.status,"queued");
  assert.equal((await a("job_cancel",{job_id:three.job_id})).status,"cancelled");
  await a("job_cancel",{job_id:one.job_id});
  const status=(call,j)=>call("job_status",{job_id:j.job_id});
  async function until(call,j,target){
    for(let i=0;i<60;i++){
      const s=await status(call,j);
      if(s.status===target)return s;
      await delay(100);
    }
    assert.fail(JSON.stringify(await status(call,j)));
  }
  await until(a,one,"cancelled");
  assert.equal((await until(b,two,"done")).result.ok,true);
  const four=await submit(a,4,1);
  await until(a,four,"timeout");
  assert.equal((await a("job_list",{})).total,3);
  for(const i of [1,3,4])assert.equal(existsSync(join(root,i+".mp4")),false);
});
