"""Offline MLT revisions. Never execute user-supplied XML."""
import hashlib
import json
import os
from fractions import Fraction
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

ROOT = Path(sys.argv[1]).resolve()
PROBE = sys.argv[2]
PREFIX = Path(sys.argv[3])


def require(condition, code):
    if not condition:
        raise ValueError(code)


def local(name, extensions):
    p = Path(name)
    require(p.is_absolute() and p.resolve() == p and p.is_relative_to(ROOT), "PATH")
    require(p.suffix.lower() in extensions and p.parent.is_dir(), "FORMAT_OR_DIRECTORY")
    require(len(name) <= 2048 and not any(ord(c) < 32 for c in name), "PATH")
    return p


def digest(data):
    return hashlib.sha256(data).hexdigest()


def fingerprint(p):
    s = p.stat()
    return [s.st_size, s.st_mtime_ns, s.st_ino]


def probe(p, count=False):
    cmd = [PROBE, "-v", "error", "-protocol_whitelist", "file",
           "-format_whitelist", "mov,matroska,webm,avi,mpegts", "-select_streams", "v:0",
           "-show_entries", "stream=width,height,avg_frame_rate,nb_frames,nb_read_frames,duration:format=duration",
           "-of", "json"]
    if count:
        cmd += ["-count_frames"]
    r = subprocess.run(cmd + [str(p)], capture_output=True, timeout=100)
    require(not r.returncode and not r.stderr, "PROBE_OR_DECODE")
    data = json.loads(r.stdout)
    require(data.get("streams"), "NO_VIDEO")
    v = data["streams"][0]
    fps = Fraction(v["avg_frame_rate"])
    require(1 <= fps <= 120 and 0 < v["width"] <= 7680 and 0 < v["height"] <= 7680, "PROFILE")
    total = v.get("nb_read_frames") or v.get("nb_frames")
    if not total:
        total = round(Fraction(v.get("duration") or data["format"]["duration"]) * fps)
    return [v["width"], v["height"], fps.numerator, fps.denominator], int(total)


def validate(clips, profile=None):
    require(0 < len(clips) <= 200, "CLIP_COUNT")
    info = {}
    ids = set()
    for c in clips:
        require(re.fullmatch("[A-Za-z][A-Za-z0-9_-]{0,47}", c["id"]) and c["id"] not in ids, "ID")
        ids.add(c["id"])
        p = local(c["input"], {".mp4", ".mov", ".mkv", ".webm", ".avi", ".ts"})
        require(p.is_file(), "MISSING_MEDIA")
        if p not in info:
            info[p] = probe(p)
        fmt, length = info[p]
        profile = profile or fmt
        require(profile == fmt, "PROFILE_MISMATCH")
        require(0 <= c["start"] < c["end"] <= length, "RANGE")
        require(0 <= c.get("fade", 0) * 2 < c["end"] - c["start"], "FADE_RANGE")
        require(-60 <= c.get("db", 0) <= 12, "GAIN_RANGE")
        require(c.setdefault("source", fingerprint(p)) == fingerprint(p), "MEDIA_CHANGED")
    return profile


def encode(clips, profile, parent):
    w, h, n, d = profile
    aspect = Fraction(w, h)
    root = ET.Element("mlt", LC_NUMERIC="C", version="7.0.0", title="Video Editor MCP")
    ET.SubElement(root, "profile", width=str(w), height=str(h), progressive="1",
                  frame_rate_num=str(n), frame_rate_den=str(d), sample_aspect_num="1",
                  sample_aspect_den="1", display_aspect_num=str(aspect.numerator),
                  display_aspect_den=str(aspect.denominator))
    for c in clips:
        prod = ET.SubElement(root, "producer", id="src_" + c["id"])
        for key, val in (("resource", c["input"]), ("mlt_service", "avformat")):
            ET.SubElement(prod, "property", name=key).text = val
        if c.get("db"):
            flt = ET.SubElement(prod, "filter")
            ET.SubElement(flt, "property", name="mlt_service").text = "volume"
            ET.SubElement(flt, "property", name="level").text = str(c["db"])
        if c.get("fade"):
            a, b, f = c["start"], c["end"] - 1, c["fade"]
            flt = ET.SubElement(prod, "filter")
            ET.SubElement(flt, "property", name="mlt_service").text = "brightness"
            ET.SubElement(flt, "property", name="level").text = f"{a}=0;{a+f}=1;{b-f}=1;{b}=0"
    playlist = ET.SubElement(root, "playlist", id="sequence")
    state = dict(clips=clips, profile=profile, parent=parent)
    ET.SubElement(playlist, "property", name="mcp:state").text = json.dumps(state, sort_keys=True)
    for c in clips:
        ET.SubElement(playlist, "entry", producer="src_" + c["id"],
                      **{"in": str(c["start"]), "out": str(c["end"] - 1)})
    tractor = ET.SubElement(root, "tractor", id="main")
    ET.SubElement(tractor, "track", producer="sequence")
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def apply(clips, op):
    kind, key = op["op"], op["id"]
    pos = next((i for i, c in enumerate(clips) if c["id"] == key), None)
    if kind == "insert":
        require(pos is None and op["at"] <= len(clips), "INSERT")
        clips.insert(op["at"], {k: op[k] for k in ("id", "input", "start", "end")})
        return
    require(pos is not None, "UNKNOWN_ID")
    c = clips[pos]
    if kind == "delete":
        clips.pop(pos)
    elif kind == "move":
        require(op["at"] < len(clips), "POSITION")
        clips.insert(op["at"], clips.pop(pos))
    elif kind == "split":
        cut = c["start"] + op["at"]
        require(c["start"] < cut < c["end"] and not c.get("fade"), "SPLIT")
        require(all(x["id"] != op["new_id"] for x in clips), "DUPLICATE_ID")
        right = dict(c, id=op["new_id"], start=cut)
        right.pop("label", None)
        clips.insert(pos + 1, right)
        c["end"] = cut
    elif kind in ("trim", "replace"):
        c.update(start=op["start"], end=op["end"])
        if kind == "replace":
            c.update(input=op["input"])
            c.pop("source", None)
    elif kind == "gain":
        c["db"] = op["db"]
    elif kind == "fade":
        c["fade"] = op["frames"]
    elif kind == "marker":
        c["label"] = op["label"]
    else:
        raise ValueError("OPERATION")


def render(xml, path, start, end, profile):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    melt = shutil.which("melt")
    if (PREFIX / "bin/melt").is_file():
        melt = str(PREFIX / "bin/melt")
        env.update(LD_LIBRARY_PATH=str(PREFIX / "lib"), MLT_REPOSITORY=str(PREFIX / "lib/mlt-7"),
                   MLT_DATA=str(PREFIX / "share/mlt-7"))
    require(melt, "MISSING_MELT")
    project = path.with_suffix(".mlt")
    project.write_bytes(xml)
    cmd = [melt, "-silent", str(project), f"in={start}", f"out={end-1}", "-consumer",
           f"avformat:{path}", "vcodec=libx264", "acodec=aac", "pix_fmt=yuv420p",
           "crf=19", "threads=2", "real_time=-1", "terminate_on_pause=1",
           "frequency=48000", "movflags=+faststart"]
    result = subprocess.run(cmd, env=env, capture_output=True, timeout=int(os.environ.get("VIDEO_JOB_TIMEOUT","1200")))
    require(result.returncode == 0 and path.is_file(), "RENDER")
    require(probe(path, True) == (profile, end-start), "RENDER_PROFILE_OR_LENGTH")


def process(req):
    action = req["action"]
    src = None
    rev = profile = state = None
    clips = []
    if "input" in req:
        src = local(req["input"], {".mlt", ".kdenlive"})
        require(src.is_file() and src.stat().st_size <= 64*1024**2, "PROJECT_SIZE")
        raw = src.read_bytes()
        rev = digest(raw)
        require(action == "inspect" or req.get("expected_revision") == rev, "STALE_REVISION")
        require(b"<!DOCTYPE" not in raw.upper(), "DTD")
        root = ET.fromstring(raw)
        require(root.tag == "mlt", "NOT_MLT")
        meta = root.find("./playlist/property[@name='mcp:state']")
        if meta is not None and action != "snapshot":
            state = json.loads(meta.text)
            clips, profile = state["clips"], state["profile"]
        if action == "inspect":
            offset, limit = req["offset"], req["limit"]
            items = clips if state else [e.attrib for e in root.iter("entry")]
            fmt = root.find("profile")
            page = [{k: v if isinstance(v, (int, float)) else str(v)[:200]
                     for k,v in c.items() if k in ("id","input","start","end","in","out","producer","db","fade","label")}
                    for c in items[offset:offset+limit]]
            return dict(revision=rev, managed=bool(state and encode(clips, profile, state["parent"]) == raw),
                        profile=profile or (fmt.attrib if fmt is not None else None),
                        tracks=len(root.findall(".//track")), count=len(items), items=page,
                        next=offset+limit if offset+limit < len(items) else None)
        if action != "snapshot":
            require(state and encode(clips, profile, state["parent"]) == raw, "UNSUPPORTED_PROJECT")
            validate(clips, profile)
    else:
        require(action == "patch" and "expected_revision" not in req, "BASE_REQUIRED")
    ext = src.suffix.lower() if action == "snapshot" else ".mp4" if action == "render" else ".mlt"
    dst = local(req["output"], {ext})
    require(dst != src, "SOURCE_PROTECTED")
    result = dict(output=str(dst), parent=rev)
    if action == "patch":
        for op in req["edits"]:
            apply(clips, op)
        profile = validate(clips, profile)
        raw = encode(clips, profile, rev)
        result.update(frames=sum(c["end"]-c["start"] for c in clips), revision=digest(raw))
        if req["dry_run"]:
            require(not dst.exists() or dst.read_bytes() == raw, "OUTPUT_EXISTS")
            return dict(result, status="dry_run")
    elif action == "snapshot":
        require(src.parent == dst.parent, "SNAPSHOT_DIRECTORY")
        result.update(revision=rev)
    if dst.exists():
        require(action != "render" and dst.is_file() and dst.read_bytes() == raw, "OUTPUT_EXISTS")
        return dict(result, status="reused")
    with tempfile.TemporaryDirectory(dir=dst.parent) as tmp:
        path = Path(tmp) / ("result" + ext)
        if action == "render":
            total = sum(c["end"]-c["start"] for c in clips)
            start, end = req["start"], req.get("end", total)
            require(0 <= start < end <= total, "RENDER_RANGE")
            render(raw, path, start, end, profile)
            result.update(frames=end-start)
        else:
            path.write_bytes(raw)
        require(not src or digest(src.read_bytes()) == rev, "STALE_REVISION")
        for c in clips:
            require(fingerprint(Path(c["input"])) == c["source"], "MEDIA_CHANGED")
        path.chmod(0o600)
        os.link(path, dst)
    return dict(result, status="created")


if __name__ == "__main__":
    try:
        print(json.dumps(dict(ok=True, **process(json.load(sys.stdin)))))
    except Exception as exc:
        print(json.dumps(dict(ok=False, code=type(exc).__name__, error=str(exc)[:350])))
        sys.exit(1)
