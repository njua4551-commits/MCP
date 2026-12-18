"""Small, deterministic FFmpeg quality tools.

The process is deliberately a JSON-lines-like one-shot interface: stdin contains
{root, tool, args, ffmpeg, ffprobe}; stdout contains one JSON object only.
"""
from __future__ import annotations
import hashlib, json, math, os, re, subprocess, sys, tempfile
from fractions import Fraction
from pathlib import Path

MEDIA = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".mts", ".m2ts", ".ts", ".wav", ".mp3", ".flac", ".aac", ".m4a"}
VIDEO = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".mts", ".m2ts", ".ts"}
MAX_OUT = 200_000
JOB_TIMEOUT = max(1, float(os.environ.get("VIDEO_JOB_TIMEOUT", "120")))
FORMAT_WHITELIST = "mov,mp4,m4v,matroska,webm,avi,mpegts,wav,mp3,flac,ogg"
OUTPUTS = {
    "video_loudness": {".mp4", ".mkv", ".mov", ".webm"},
    "video_frames": {".png", ".jpg", ".jpeg"},
    "video_proxy": {".mp4", ".mkv", ".mov", ".webm"},
    "video_normalize_media": {".mp4", ".mkv", ".mov", ".webm"},
}

def fail(msg): raise ValueError(msg)
def root_path(root):
    r = Path(root).expanduser().resolve()
    if not r.is_dir() or r.is_symlink(): fail("ROOT")
    return r
def local(root, value, exists=True, output=False, *, formats=MEDIA):
    if not isinstance(value, str) or len(value) > 2048 or not os.path.isabs(value): fail("PATH")
    p = Path(value)
    try: q = p.resolve(strict=False)
    except OSError: fail("PATH")
    if q != p: fail("PATH_CANONICAL")
    r = root_path(root)
    try: q.relative_to(r)
    except ValueError: fail("PATH_ROOT")
    cur = q
    while cur != r:
        if cur.is_symlink(): fail("SYMLINK")
        cur = cur.parent
    if exists and (not q.is_file() or q.is_symlink()): fail("MISSING_MEDIA")
    if output and q.exists(): fail("OUTPUT_EXISTS")
    if q.suffix.lower() not in formats and exists: fail("MEDIA_FORMAT")
    return q
def out(root, value, suffix=None, tool=None):
    p = local(root, value, False, True)
    allowed = OUTPUTS.get(tool) if tool else None
    if allowed and p.suffix.lower() not in allowed: fail("OUTPUT_FORMAT")
    if suffix and p.suffix.lower() != suffix: fail("OUTPUT_FORMAT")
    if not p.parent.is_dir(): fail("CREATE_PARENT_FIRST")
    return p
def cmd(binary, args, timeout=None):
    timeout = JOB_TIMEOUT if "VIDEO_JOB_TIMEOUT" in os.environ or timeout is None else min(float(timeout), JOB_TIMEOUT)
    try:
        p = subprocess.run([binary, *map(str,args)], capture_output=True, text=True,
                           timeout=timeout, env={**os.environ, "LC_ALL":"C", "LANG":"C"})
    except (OSError, subprocess.TimeoutExpired) as e: fail("COMMAND:" + type(e).__name__)
    if len(p.stdout) > MAX_OUT or len(p.stderr) > MAX_OUT: fail("OUTPUT_LIMIT")
    return p
def probe(root, src, ffprobe, extended=True):
    s = local(root, src)
    a = ["-protocol_whitelist","file","-format_whitelist",FORMAT_WHITELIST,
         "-v","error","-show_format","-show_streams","-of","json",str(s)]
    p = cmd(ffprobe, a)
    if p.returncode: fail("PROBE:" + p.stderr[-500:])
    try: data = json.loads(p.stdout)
    except Exception: fail("PROBE_JSON")
    vs = next((x for x in data.get("streams",[]) if x.get("codec_type")=="video"), None)
    aud = next((x for x in data.get("streams",[]) if x.get("codec_type")=="audio"), None)
    if not vs and not aud: fail("NO_MEDIA")
    if not extended: return data
    def frac(v):
        try: return str(Fraction(str(v)))
        except Exception: return None
    avg, rate = (vs.get("avg_frame_rate","0/0"), vs.get("r_frame_rate","0/0")) if vs else ("0/0","0/0")
    tags = (vs or {}).get("tags", {})
    rot = tags.get("rotate")
    for side in (vs or {}).get("side_data_list", []):
        if side.get("rotation") is not None: rot = side.get("rotation")
    try: rot_value = int(rot) if rot is not None else None
    except (TypeError, ValueError): rot_value = None
    vfr = bool(vs and avg not in ("0/0","N/A") and rate not in ("0/0","N/A") and avg != rate)
    return {"input":str(s), "metadata":data, "video":vs, "audio":aud,
            "fps": {"exact":frac(avg), "avg_frame_rate":avg, "r_frame_rate":rate,
            "variable": vfr},
            "orientation": {"rotation": rot_value, "displaymatrix": next((x.get("displaymatrix") for x in (vs or {}).get("side_data_list", []) if x.get("displaymatrix")), None)},
            "color": {"space":(vs or {}).get("colorspace"), "range":(vs or {}).get("color_range"),
                      "pix_fmt":(vs or {}).get("pix_fmt")},
            "sar": (vs or {}).get("sample_aspect_ratio"),
            "duration": float(data.get("format",{}).get("duration") or (vs or aud or {}).get("duration") or 0),
            "warnings": ["VFR: conviene convertir a fps constante antes de montar"] if vfr else []}
def measure_loudness(root, src, ffmpeg, target=-16):
    s=local(root,src)
    p=cmd(ffmpeg,["-protocol_whitelist","file","-format_whitelist",FORMAT_WHITELIST,"-hide_banner","-nostats","-vn","-i",s,"-af",f"loudnorm=I={target}:TP=-1.5:LRA=11:print_format=json","-f","null","-"],150)
    blob=p.stderr
    m=re.findall(r"\{[\s\S]*?\}",blob)
    if p.returncode or not m: fail("LOUDNESS")
    try: return json.loads(m[-1])
    except Exception: fail("LOUDNESS_JSON")
def sha256(path):
    h=hashlib.sha256()
    with open(path,"rb") as f:
        for block in iter(lambda:f.read(1024*1024),b""): h.update(block)
    return h.hexdigest()
def dry(a): return bool(a.get("dry_run", True))
def media_command(src, dst, args):
    args=["-protocol_whitelist","file",*args,"-movflags","+faststart",dst]
    return args
def proxy_record(dst, source, settings):
    return Path(str(dst)+".mcp.json")
def reusable_proxy(dst, source, settings):
    meta=proxy_record(dst, source, settings)
    if not dst.is_file() or meta.is_symlink() or not meta.is_file() or meta.stat().st_size>4096: return False
    try:
        data=json.loads(meta.read_text())
        return data.get("source_sha256")==sha256(source) and data.get("settings")==settings and data.get("output_sha256")==sha256(dst)
    except (OSError, ValueError): return False
def seconds(v, default=0):
    try: return max(0., float(v))
    except Exception: fail("NUMBER")
def parse_events(stderr, kind):
    if kind=="silence":
        starts=[float(x) for x in re.findall(r"silence_start:\s*([0-9.]+)",stderr)]
        ends=[float(x) for x in re.findall(r"silence_end:\s*([0-9.]+)",stderr)]
        return [{"start":a,"end":b,"duration":round(b-a,3)} for a,b in zip(starts,ends) if b>=a]
    return [{"time":float(x)} for x in re.findall(r"pts_time:([0-9.]+)",stderr)]
def review_av(root, args):
    media = local(root, args["input"])
    report = local(root, args["report"], formats={".json"})
    if report.suffix != ".json" or report.stat().st_size > 32*1024*1024:
        fail("REPORT_SIZE_OR_TYPE")
    if media.suffix.lower() not in MEDIA:
        fail("MEDIA_TYPE")

    def number(x):
        if type(x) not in (float, int) or not math.isfinite(x):
            fail("REPORT_NUMBER")
        return x

    data = json.loads(report.read_bytes())
    digest = sha256(media)
    if data.get("local") is not True or data.get("archivo") != digest:
        fail("REPORT_MISMATCH")
    v, a = data["video"], data["audio"]
    lo, hi = number(v["inicio"]), number(v["fin"])
    start, end = number(args.get("start", lo)), number(args.get("end", hi))
    if not 0 <= lo <= start < end <= hi:
        fail("INTERVAL")
    def inside(t):
        return start <= number(t) < end
    frames = [number(row[0]) for row in v["cuadros"] if inside(row[0])]
    if not frames or len(v["cuadros"]) != v["n"] or frames != sorted(frames):
        fail("REPORT_FRAMES")
    rms = [(number(t),number(db)) for t,db in a["rms"] if inside(t)]
    if not rms:
        fail("NO_AUDIO_COVERAGE")
    marks = args.get("marks") or []
    if len(marks)>24 or not all(inside(t) for t in marks):
        fail("MARK_RANGE")
    flashes = [t for t,_ in v["visuales"] if inside(t)]
    sounds = sorted(number(t) for t,_ in a["ataques"])
    def sample(rows, n):
        if len(rows)<=n:
            return rows
        return [rows[round(i*(len(rows)-1)/(n-1))] for i in range(n)]
    events = marks or sample(flashes, 12)
    pairs = []
    for t in events:
        near = sorted((s for s in sounds if abs(s-t)<=.45), key=lambda s:abs(s-t))
        pairs.append(dict(time=t, delta_ms=round((near[0]-t)*1000,2) if near else None,
                          candidates=len(near), attacks=near[:3]))
    times = sorted(set(events + ([] if marks else sample(frames, 8))))
    tiles = []
    for t in times:
        frame = min(frames,key=lambda x:abs(t-x))
        stamp, db = min(rms,key=lambda x:abs(frame-x[0]))
        tiles.append(dict(request=t, frame=frame, rms_time=stamp, rms_dbfs=db))
    alerts = []
    for row in v["alertas"]:
        kind, t = row[:2]
        if kind not in ("brusco","salto_luz","fijo","repetido"):
            continue
        if inside(t) or (kind in ("fijo","repetido") and t<start and len(row)>2 and number(row[2])>start):
            alerts.append([kind,t,*[number(x) for x in row[2:3]]])
    quiet = [[max(start,x),min(end,y)] for x,y in a["silencios"] if number(x)<end and number(y)>start]
    cuts = [x for x,_ in v["escenas"] if inside(x)]
    return dict(source_sha256=digest, interval=[start,end], frames=len(frames),
                report_audio={k:float(a[k]) if str(a.get(k)) not in ("None","-inf","inf") and
                              math.isfinite(float(a[k])) else None for k in ("lufs","tp")},
                rms_range=[min(d for _,d in rms),max(d for _,d in rms)],
                alerts=alerts[:50], alert_count=len(alerts), silence=quiet[:50],
                scene_starts=cuts[:50], flash_count=len(flashes), pairs=pairs,
                times=[max(0,math.floor(r["frame"]*1e6)/1e6) for r in tiles], tiles=tiles,
                interpretation="Nearest attack minus visual event; hypotheses only, not a sync verdict.")

def run_tool(root, tool, a, ffmpeg, ffprobe):
    if tool=="video_review_av": return review_av(root,a)
    src=a.get("input",a.get("path"))
    if tool=="video_probe": return probe(root,src,ffprobe,True)
    if tool in ("video_loudness","loudness"):
        before=measure_loudness(root,src,ffmpeg,a.get("target",-16)); result={"input":str(local(root,src)),"before":before}
        if a.get("output"):
            dst=out(root,a["output"],tool="video_loudness"); target=a.get("target",a.get("objective",-16))
            if dry(a): return {**result,"output":str(dst),"dry_run":True,"target":target}
            # First pass above supplies the measured values to loudnorm's
            # second pass.  This is intentionally a new file, never in-place.
            measured_i=float(before.get("input_i",-99))
            offset=float(before.get("target_offset",float(target)-measured_i))
            p=cmd(ffmpeg,["-protocol_whitelist","file","-format_whitelist",FORMAT_WHITELIST,"-hide_banner","-n","-i",local(root,src),"-af",
                         f"loudnorm=I={target}:TP=-1.5:LRA=11:measured_I={before.get('input_i',-99)}:"
                         f"measured_TP={before.get('input_tp',0)}:measured_LRA={before.get('input_lra',0)}:"
                         f"measured_thresh={before.get('input_thresh',-99)}:offset={offset}:linear=true",
                         "-c:v","copy","-c:a","aac","-ar","48000","-movflags","+faststart",dst],300)
            if p.returncode: fail("NORMALIZE")
            result.update(output=str(dst),after=measure_loudness(root,str(dst),ffmpeg))
        return result
    if tool=="video_frames":
        dst=out(root,a["output"],tool="video_frames"); times=a.get("times",[])
        if not times and a.get("interval") is not None:
            it=a["interval"]
            if isinstance(it, dict):
                start, end, step = float(it.get("start",0)), float(it["end"]), float(it.get("step",1))
            elif isinstance(it, (list,tuple)) and len(it) in (2,3):
                start, end = float(it[0]), float(it[1]); step=float(it[2]) if len(it)==3 else 1.
            else: fail("INTERVAL")
            if step <= 0 or end < start: fail("INTERVAL")
            times=[]; x=start
            while x <= end + 1e-9 and len(times) <= 100:
                times.append(round(x,6)); x += step
        if len(times)>100: fail("LIMIT")
        times=times or [0]
        cols=min(len(times),4)
        rows=math.ceil(len(times)/cols)
        if dry(a): return {"input":str(local(root,src)),"output":str(dst),"times":times,"dry_run":True}
        with tempfile.TemporaryDirectory(dir=dst.parent) as temp:
            for index,stamp in enumerate(times):
                frame=Path(temp)/f"{index:03}.png"
                p=cmd(ffmpeg,["-protocol_whitelist","file","-format_whitelist",FORMAT_WHITELIST,"-v","error","-n","-ss",str(float(stamp)),"-i",local(root,src),"-vf","scale=320:320:force_original_aspect_ratio=decrease,pad=320:320:(ow-iw)/2:(oh-ih)/2","-frames:v","1","-update","1",frame])
                if p.returncode or not frame.is_file(): fail(f"FRAME_AT_{stamp}")
            sheet=Path(temp)/("sheet"+dst.suffix)
            p=cmd(ffmpeg,["-v","error","-n","-i",Path(temp)/"%03d.png","-vf",f"tile={cols}x{rows}","-frames:v","1","-update","1",sheet])
            if p.returncode or not sheet.is_file(): fail("FRAMES")
            os.link(sheet,dst)
        return {"input":str(local(root,src)),"output":str(dst),"times":times}
    if tool=="video_rhythm":
        p=cmd(ffmpeg,["-protocol_whitelist","file","-format_whitelist",FORMAT_WHITELIST,"-hide_banner","-i",local(root,src),"-vf",f"select='gt(scene,{float(a.get('threshold',.35))})',showinfo","-f","null","-"],150)
        if p.returncode: fail("RHYTHM")
        cuts=parse_events(p.stderr,"scene"); dur=probe(root,src,ffprobe)["duration"]; points=[0]+[x["time"] for x in cuts]+[dur]
        spans=[round(b-a,3) for a,b in zip(points,points[1:]) if b>=a]
        mean=sum(spans)/len(spans) if spans else 0
        sd=(sum((x-mean)**2 for x in spans)/len(spans))**.5 if spans else 0
        return {"cuts":cuts,"durations":spans,"mean":mean,"stdev":sd,"regular_alert":bool(spans and sd < .1*mean)}
    if tool=="video_silence":
        p=cmd(ffmpeg,["-protocol_whitelist","file","-format_whitelist",FORMAT_WHITELIST,"-hide_banner","-i",local(root,src),"-af",f"silencedetect=noise={a.get('threshold',a.get('umbral',-35))}dB:d={a.get('min_duration',a.get('duration_min',a.get('duración_mínima',.5)))}","-f","null","-"],150)
        if p.returncode: fail("SILENCE")
        return {"silences":parse_events(p.stderr,"silence"),"proposal_only":True}
    if tool=="video_scenes":
        p=cmd(ffmpeg,["-protocol_whitelist","file","-format_whitelist",FORMAT_WHITELIST,"-hide_banner","-i",local(root,src),"-vf",f"select='gt(scene,{a.get('threshold',.35)})',showinfo","-f","null","-"],150)
        if p.returncode: fail("SCENES")
        return {"scenes":parse_events(p.stderr,"scene"),"proposal_only":True}
    if tool=="video_compare":
        x=run_tool(root,"video_probe",{"input":a.get("a",a.get("input_a"))},ffmpeg,ffprobe); y=run_tool(root,"video_probe",{"input":a.get("b",a.get("input_b"))},ffmpeg,ffprobe)
        lx=measure_loudness(root,a.get("a",a.get("input_a")),ffmpeg)
        ly=measure_loudness(root,a.get("b",a.get("input_b")),ffmpeg)
        rx=run_tool(root,"video_rhythm",{"input":a.get("a",a.get("input_a"))},ffmpeg,ffprobe)
        ry=run_tool(root,"video_rhythm",{"input":a.get("b",a.get("input_b"))},ffmpeg,ffprobe)
        def summary(p,l,r):
            v=p.get("video") or {}; return {"duration":p["duration"],"resolution":[v.get("width"),v.get("height")],"fps":p["fps"]["exact"],"lufs":l.get("input_i"),"peak":l.get("input_tp"),"cuts":len(r["cuts"]),"shot_durations":r["durations"]}
        sx,sy=summary(x,lx,rx),summary(y,ly,ry)
        return {"a":sx,"b":sy,"probes":{"a":x,"b":y},"differences":{k:sx[k]!=sy[k] for k in sx}}
    if tool in ("video_proxy","video_normalize_media","normalize_media"):
        src_path=local(root,src); height=int(a.get("height",720) if tool=="video_proxy" else a.get("height",0))
        settings={"tool":tool,"height":height,"fps":a.get("fps")}
        dst=local(root,a["output"],False)
        if dst.suffix.lower() not in {".mp4",".mov"} or not dst.parent.is_dir(): fail("OUTPUT_FORMAT")
        meta=proxy_record(dst,src_path,settings)
        if reusable_proxy(dst,src_path,settings):
            return {"input":str(src_path),"output":str(dst),"reused":True,"source_sha256":sha256(src_path)}
        if dst.exists() or meta.is_symlink() or meta.exists(): fail("OUTPUT_EXISTS")
        if dry(a): return {"input":str(src_path),"output":str(dst),"dry_run":True,"settings":settings}
        vf=[f"scale=-2:{height}"] if height else []
        if tool != "video_proxy":
            vf.append(f"fps={float(a.get('fps',30))}")
        args=["-protocol_whitelist","file","-format_whitelist",FORMAT_WHITELIST,"-hide_banner","-n","-i",src_path,"-c:v","libx264","-preset","veryfast","-g","30","-pix_fmt","yuv420p","-c:a","aac","-ar","48000","-metadata:s:v:0","rotate=0"]
        if vf: args += ["-vf",",".join(vf)]
        args += ["-movflags","+faststart",dst]
        p=cmd(ffmpeg,args,300)
        if p.returncode: fail("MEDIA_CONVERT")
        with meta.open("x") as record:
            json.dump({"source_sha256":sha256(src_path),"settings":settings,"output_sha256":sha256(dst)},record)
        return {"input":str(src_path),"output":str(dst),"preserved_original":True,"source_sha256":sha256(src_path)}
    fail("UNKNOWN_TOOL")

def main():
    try:
        req=json.load(sys.stdin); root=req["root"]; result=run_tool(root,req["tool"],req.get("args") or {},req.get("ffmpeg","ffmpeg"),req.get("ffprobe","ffprobe"))
        print(json.dumps({"ok":True,**result},ensure_ascii=False,separators=(",",":")))
    except Exception as e:
        print(json.dumps({"ok":False,"code":type(e).__name__,"error":str(e)[:500]},ensure_ascii=False,separators=(",",":"))); return 1
    return 0
if __name__=="__main__": sys.exit(main())
