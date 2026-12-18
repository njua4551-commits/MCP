"""Delivery checks. A technical pass never authorizes publication."""
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
from fractions import Fraction


def faststart(path):
    with path.open("rb") as stream:
        limit = path.stat().st_size
        while stream.tell() + 8 <= limit:
            pos = stream.tell()
            size = int.from_bytes(stream.read(4), "big")
            tag = stream.read(4)
            if size == 1:
                size = int.from_bytes(stream.read(8), "big")
            if size < stream.tell() - pos or pos + size > limit:
                return False
            if tag in (b"moov", b"mdat"):
                return tag == b"moov"
            stream.seek(pos + size)
    return False


def inspect(req):
    a = req["args"]
    src = Path(a["input"])
    if (not src.is_absolute() or not src.is_relative_to(Path(req["root"]).resolve())
            or src.resolve() != src or not src.is_file() or src.suffix.lower() != ".mp4"):
        raise ValueError("LOCAL_MP4_REQUIRED")
    flags = ["-protocol_whitelist", "file", "-format_whitelist", "mov"]
    meta = subprocess.run([req["ffprobe"], "-v", "error", *flags, "-show_entries",
                           "stream=codec_type,codec_name,width,height,sample_aspect_ratio,pix_fmt,avg_frame_rate,sample_rate,channels,duration",
                           "-of", "json", str(src)], capture_output=True, timeout=45, check=True)
    streams = json.loads(meta.stdout)["streams"]
    v, audio = [next((s for s in streams if s["codec_type"] == kind), {}) for kind in ("video", "audio")]
    cmd = [req["ffmpeg"], "-nostdin", "-nostats", "-hide_banner", "-xerror", *flags,
           "-threads", "2", "-i", str(src)]
    if v:
        cmd += ["-map", "0:v:0", "-vf", "blackdetect=d=0.3:pix_th=0.10,freezedetect=n=-60dB:d=1.5"]
    target = a.get("target_lufs", -16)
    if audio:
        cmd += ["-map", "0:a:0", "-af", f"loudnorm=I={target}:TP=-1.5:LRA=11:print_format=json"]
    if v and "expected_frames" in a:
        cmd += ["-fps_mode","passthrough","-progress","pipe:1","-stats_period","30"]
    result = subprocess.run(cmd + ["-f", "null", "-"], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            timeout=int(os.environ.get("VIDEO_JOB_TIMEOUT", "1200")))
    log = result.stderr.decode(errors="replace")
    blobs = re.findall(r'\{\s*"input_i"[^{}]*\}', log)
    loud = json.loads(blobs[-1]) if blobs else {}
    def number(key):
        val = float(loud.get(key, "nan"))
        return val if math.isfinite(val) else None
    lufs, peak = number("input_i"), number("input_tp")
    checks = {}
    def check(name, value, expected, ok=None):
        checks[name] = {"value": value, "expected": expected, "pass": value == expected if ok is None else ok}
    check("video_codec", v.get("codec_name"), "h264")
    check("resolution", [v.get("width"), v.get("height")], [a.get("width",1080), a.get("height",1920)])
    check("sar", v.get("sample_aspect_ratio"), "1:1")
    check("pix_fmt", v.get("pix_fmt"), "yuv420p")
    if a.get("fps"):
        fps = v.get("avg_frame_rate", "0/1")
        check("fps", fps, a["fps"], fps != "0/0" and abs(float(Fraction(fps))-a["fps"]) < .001)
    check("audio_codec", audio.get("codec_name"), "aac")
    if "expected_channels" in a:
        check("channels",audio.get("channels"),a["expected_channels"])
    if "expected_frames" in a:
        counts = re.findall(rb"^frame=\s*(\d+)",result.stdout,re.M)
        check("frames",int(counts[-1]) if counts and b"progress=end" in result.stdout else None,a["expected_frames"])
    check("sample_rate_hz", audio.get("sample_rate"), "48000")
    check("faststart", faststart(src), True)
    check("decode", result.returncode, 0)
    for name, pattern in [("black",r"black_start:([0-9.e+-]+)"),("freeze",r"freeze_start:\s*([0-9.e+-]+)")]:
        events = re.findall(pattern, log)
        check(name+"_starts_s", [float(x) for x in events[:40]], [], not events and bool(v) and not result.returncode)
        checks[name+"_starts_s"]["count"] = len(events)
    tolerance = a.get("lufs_tolerance", 1)
    check("integrated_lufs", lufs, [target-tolerance,target+tolerance], lufs is not None and abs(lufs-target)<=tolerance)
    check("true_peak_dbtp", peak, "<= -1", peak is not None and peak<=-1)
    return {"ok": True, "input": str(src), "pass": all(x["pass"] for x in checks.values()),
            "checks": checks, "human_review_required": True}


if __name__ == "__main__":
    try:
        print(json.dumps(inspect(json.load(sys.stdin)),allow_nan=False))
    except Exception as exc:
        print(json.dumps(dict(ok=False,error=str(exc)[:300])))
        sys.exit(1)
