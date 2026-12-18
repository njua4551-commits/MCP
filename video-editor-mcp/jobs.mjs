import {AsyncLocalStorage} from "node:async_hooks";
import {randomUUID,createHash} from "node:crypto";
import {openSync,closeSync,mkdirSync,appendFileSync,lstatSync,statfsSync,readFileSync,readdirSync} from "node:fs";
import {join} from "node:path";
import {spawnSync} from "node:child_process";
import {z} from "zod";

export const current = new AsyncLocalStorage();
const jobs = new Map(), queue = [];
let active, timer, directory;
const uid = z.string().uuid();
const terminal = j => ["done","failed","cancelled","timeout"].includes(j.status);
const priority = name => name.endsWith("render") ? 0 : name==="video_transcribe" ? 1 : name==="video_proxy" ? 2 : 3;
const reply = (data,isError=false)=>({content:[{type:"text",text:JSON.stringify({schema_version:1,...data})}],isError});
function view(j,detail=false) {
  const elapsed = j.started ? (j.finished??Date.now())-j.started : 0;
  return {job_id:j.id,tool:j.name,status:j.status,elapsed_s:elapsed/1000,
    progress_pct:j.status==="done"?100:j.estimate&&j.started?Math.min(99,Math.floor(elapsed/10/j.estimate)):null,
    output:j.output,partial:null,...(detail?{result:j.result,log:j.log}:{})};
}
function record(j){
  if(!j.log)return;
  try{appendFileSync(j.log,JSON.stringify({...view(j),at:new Date().toISOString(),request_sha256:j.digest})+"\n",{mode:0o600,flag:"a"});}
  catch{j.log=null;}
}
function stop(j,reason="cancelled"){
  if(terminal(j))return;
  j.reason=reason;
  if(j.child?.pid){
    try{process.kill(-j.child.pid,"SIGKILL");}catch{j.child.kill("SIGKILL");}
  }
  if(!j.started){
    queue.splice(queue.indexOf(j),1);
    finish(j,reply({ok:false,error:reason},true));
  }
}
function finish(j,r){
  j.finished=Date.now();
  j.status=j.reason??(r.isError?"failed":"done");
  try{j.result=JSON.parse(r.content[0].text);}catch{j.result={error:r.content[0].text.slice(-600)};}
  record(j);
  if(j.fd!==undefined)closeSync(j.fd);
  if(active===j)active=null;
  j.resolve(j.reason?reply({ok:false,error:j.reason},true):r);
  delete j.work; delete j.resolve; delete j.child;
  queueMicrotask(pump);
}
function pump(){
  if(active||!queue.length)return;
  clearTimeout(timer);
  const j=queue[0];
  try{
    // flock is attached to the shared open file description, held until close.
    if(process.platform==="linux"){
      const fd=openSync(directory,"r");
      const r=spawnSync("flock",["-n","3"],{stdio:["ignore","ignore","ignore",fd]});
      if(r.status!==0){
        closeSync(fd);
        if(r.status!==1)throw Error("FLOCK_UNAVAILABLE");
        timer=setTimeout(pump,750);return;
      }
      j.fd=fd;
    }
    if(j.long){
      const fs=statfsSync(j.root);
      if(fs.bavail*fs.bsize<j.reserve*1048576)throw Error("DISK_RESERVE");
      const power="/sys/class/power_supply";
      const flags=readdirSync(power).map(x=>{
        try{return readFileSync(join(power,x,"online"),"utf8").trim();}catch{return null;}
      }).filter(Boolean);
      if(flags.length&&!flags.includes("1"))throw Error("AC_REQUIRED");
    }
  }catch(e){queue.shift();finish(j,reply({ok:false,error:e.message},true));return;}
  active=queue.shift();j.started=Date.now();j.status="running";record(j);
  const limit=setTimeout(()=>stop(j,"timeout"),j.timeout*1000);
  current.run(j,async()=>{
    let r;
    try{r=await j.work();}catch(e){r=reply({ok:false,error:e.message},true);}
    finally{clearTimeout(limit);}
    finish(j,r);
  });
}
export function scheduler(server,root){
  directory=join(root,".video-jobs");
  mkdirSync(directory,{recursive:true,mode:0o700});
  if(!lstatSync(directory).isDirectory())throw Error("JOB_DIRECTORY");
  const get=id=>{if(!jobs.has(id))throw Error("UNKNOWN_JOB");return jobs.get(id);};
  server.registerTool("video_job_status",{description:"Estado y resultado local. Progreso estimado solo con estimate_s.",inputSchema:{job_id:uid},annotations:{readOnlyHint:true}},
    ({job_id})=>reply(view(get(job_id),true)));
  server.registerTool("video_job_list",{description:"Trabajos de esta conexión, recientes primero.",inputSchema:{offset:z.number().int().nonnegative().default(0)},annotations:{readOnlyHint:true}},
    ({offset})=>reply({total:jobs.size,jobs:[...jobs.values()].reverse().slice(offset,offset+20).map(j=>view(j))}));
  server.registerTool("video_job_cancel",{description:"Cancela solamente el trabajo indicado de esta conexión.",inputSchema:{job_id:uid},annotations:{destructiveHint:true}},
    ({job_id})=>{const j=get(job_id);stop(j);return reply({...view(j),cancel_requested:!!j.reason});});
  const shutdown=()=>{for(const j of [...jobs.values()])stop(j);};
  process.stdin.once("end",shutdown);
  for(const signal of ["SIGTERM","SIGINT"])process.once(signal,()=>{shutdown();process.exit(0);});
  return (name,spec,handler)=>{
    const options={background:z.boolean().default(false),timeout_s:z.number().int().min(1).max(7200).default(1200),
      estimate_s:z.number().positive().max(86400).optional(),reserve_mb:z.number().int().min(128).max(524288).default(1024)};
    server.registerTool(name,{...spec,description:spec.description+" Para tareas largas usá background:true y consultá job_id.",inputSchema:{...spec.inputSchema,...options}},
      ({background,timeout_s,estimate_s,reserve_mb,...args})=>{
        if(args.dry_run)return handler(args);
        if(queue.length>=16)throw Error("QUEUE_FULL");
        while(jobs.size>=64)jobs.delete([...jobs.values()].find(terminal).id);
        const id=randomUUID();
        const j={id,name,root,status:"queued",timeout:timeout_s,estimate:estimate_s,reserve:reserve_mb,
          long:background&&priority(name)<3,output:args.output,work:()=>handler(args),
          digest:createHash("sha256").update(JSON.stringify(args)).digest("hex")};
        if(!spec.annotations?.readOnlyHint)j.log=join(directory,id+".jsonl");
        const done=new Promise(resolve=>{j.resolve=resolve;});
        jobs.set(id,j);queue.push(j);queue.sort((a,b)=>priority(a.name)-priority(b.name));
        record(j);pump();
        return background?reply(view(j)):done;
      });
  };
}
