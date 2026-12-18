#!/usr/bin/env python3
"""Declarative, managed MLT timelines.

Only XML reconstructed from a validated manifest is ever passed to melt.
"""
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from fractions import Fraction
from pathlib import Path


VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".ts"}
TIMEOUT = float(os.environ.get("VIDEO_JOB_TIMEOUT", "600"))


def fail(code, message):
    raise ValueError(f"{code}: {message}")


def no_links(path):
    for p in (Path(path), *Path(path).parents):
        if p.is_symlink():
            fail("SYMLINK", "no se permiten enlaces simbólicos")


def inside(root, value, suffix=None, exists=False):
    if not isinstance(value, str) or not os.path.isabs(value):
        fail("PATH", "las rutas deben ser absolutas")
    p = Path(value)
    no_links(p)
    try:
        p.relative_to(root)
    except ValueError:
        fail("PATH", "ruta fuera de root")
    if suffix and p.suffix.lower() != suffix:
        fail("FORMAT", f"se esperaba {suffix}")
    if exists and not p.is_file():
        fail("MISSING", "no existe el archivo")
    return p


def integer(value, name, minimum=0):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or int(value) != value or value < minimum:
        fail("SCHEMA", f"{name} debe ser entero >= {minimum}")
    return int(value)


def number(value, name, minimum=None, maximum=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        fail("SCHEMA", f"{name} debe ser numérico")
    if minimum is not None and value < minimum or maximum is not None and value > maximum:
        fail("SCHEMA", f"{name} fuera de límites")
    return float(value)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def profile(raw):
    raw = raw or {}
    p = {
        "width": integer(raw.get("width", 1080), "width", 160),
        "height": integer(raw.get("height", 1920), "height", 90),
        "fps_num": integer(raw.get("fps_num", 30), "fps_num", 1),
        "fps_den": integer(raw.get("fps_den", 1), "fps_den", 1),
    }
    if p["width"] > 7680 or p["height"] > 7680 or Fraction(p["fps_num"], p["fps_den"]) > 120:
        fail("PROFILE", "perfil fuera de límites")
    return p


def run(cmd, timeout=None, env=None):
    try:
        return subprocess.run(cmd, capture_output=True, timeout=timeout or TIMEOUT,
                             check=False, env=env)
    except subprocess.TimeoutExpired:
        fail("TIMEOUT", f"proceso excedió {timeout or TIMEOUT:g} s")


def probe(path, ffprobe):
    """Probe the real source, never an MLT playlist."""
    cmd = [ffprobe, "-v", "error", "-protocol_whitelist", "file",
           "-show_entries",
           "stream=index,codec_type,width,height,avg_frame_rate,duration,nb_frames:"
           "format=duration", "-of", "json", str(path)]
    r = run(cmd, 30)
    if r.returncode or not r.stdout.strip():
        fail("FFPROBE", r.stderr.decode(errors="replace")[-300:])
    try:
        data = json.loads(r.stdout)
        streams = data.get("streams", [])
    except Exception:
        fail("FFPROBE", "respuesta inválida")
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    chosen = video or audio
    if not chosen:
        fail("MEDIA", f"sin stream reproducible: {path.name}")
    try:
        duration = float(chosen.get("duration") or data.get("format", {}).get("duration"))
    except (TypeError, ValueError):
        fail("MEDIA", "duración ausente")
    if not math.isfinite(duration) or duration <= 0:
        fail("MEDIA", "duración inválida")
    fps = None
    if video:
        try:
            fps = Fraction(video["avg_frame_rate"])
        except Exception:
            fail("MEDIA", "fps de fuente inválido")
        if fps <= 0 or fps > 120:
            fail("MEDIA", "fps de fuente fuera de límites")
    frames = int(round(duration * fps)) if fps else None
    return {"width": video.get("width") if video else None,
            "height": video.get("height") if video else None,
            "fps_num": fps.numerator if fps else None,
            "fps_den": fps.denominator if fps else None,
            "duration": duration, "frames": frames,
            "has_video": bool(video), "has_audio": bool(audio)}


def validate_manifest(args, root, ffprobe):
    m = args.get("manifest", args.get("decisions", args))
    if not isinstance(m, dict):
        fail("SCHEMA", "manifest debe ser objeto")
    p = profile(m.get("profile"))
    tracks = m.get("tracks")
    if tracks != ["base", "overlay", "audio"] and not (
        isinstance(tracks, list) and len(tracks) == 3
    ):
        fail("TRACKS", "las pistas deben ser base, overlay y audio (3)")
    clips = m.get("clips")
    if not isinstance(clips, list) or not clips or len(clips) > 200:
        fail("CLIPS", "se requiere entre 1 y 200 clips")
    ids, checked, spans = set(), [], [[], [], []]
    for c in clips:
        if not isinstance(c, dict) or not isinstance(c.get("id"), str) or c["id"] in ids:
            fail("ID", "id inválido o repetido")
        ids.add(c["id"])
        track = integer(c.get("track"), "track")
        if track > 2:
            fail("TRACK", "track debe estar entre 0 y 2")
        start, end = integer(c.get("start"), "start"), integer(c.get("end"), "end", 1)
        if end <= start:
            fail("RANGE", "end debe ser mayor que start")
        media = inside(root, c.get("input"), exists=True)
        if media.suffix.lower() not in VIDEO_EXTS | {".wav", ".m4a", ".aac"}:
            fail("FORMAT", "extensión de medio no permitida")
        info = probe(media, ffprobe)  # mandatory source validation
        needs_video = track < 2
        if needs_video and not info["has_video"]:
            fail("MEDIA", f"pista {track} necesita vídeo")
        if track == 2 and not info["has_audio"]:
            fail("MEDIA", "la pista audio necesita audio")
        if info["has_video"]:
            source_fps = Fraction(info["fps_num"], info["fps_den"])
            if source_fps != Fraction(p["fps_num"], p["fps_den"]):
                fail("FPS_MISMATCH", f"{media.name}: {source_fps} != perfil")
        source_in = integer(c.get("source_in", 0), "source_in")
        source_out = integer(c.get("source_out", source_in + end - start), "source_out", 1)
        if source_out <= source_in or info["frames"] is not None and source_out > info["frames"]:
            fail("SOURCE_RANGE", f"rango fuente inválido: {media.name}")
        if source_out - source_in != end - start:
            fail("RANGE", "duración de fuente y timeline no coincide")
        if spans[track] and spans[track][-1][1] > start:
            fail("OVERLAP", f"clips superpuestos en pista {track}")
        spans[track].append((start, end))
        gain = c.get("gain_db", c.get("gain"))
        if gain is not None:
            gain = number(gain, "gain_db", -60, 12)
        keyframes = c.get("keyframes", [])
        if not isinstance(keyframes, list) or len(keyframes) > 100:
            fail("KEYFRAMES", "lista inválida")
        checked_kf = []
        for k in keyframes:
            if not isinstance(k, dict):
                fail("KEYFRAMES", "cada keyframe debe ser objeto")
            f = integer(k.get("frame"), "keyframe.frame", start)
            if f > end:
                fail("KEYFRAMES", "keyframe fuera del clip")
            x = number(k.get("x", 0), "keyframe.x", 0, 1)
            y = number(k.get("y", 0), "keyframe.y", 0, 1)
            scale = number(k.get("scale", 1), "keyframe.scale", .01, 20)
            opacity = number(k.get("opacity", 1), "keyframe.opacity", 0, 1)
            checked_kf.append({"frame": f, "x": x, "y": y, "scale": scale, "opacity": opacity})
        checked.append({**c, "input": str(media), "track": track, "start": start, "end": end,
                        "source_in": source_in, "source_out": source_out,
                        "gain_db": gain, "keyframes": checked_kf,
                        "source": {"size": media.stat().st_size, "mtime_ns": media.stat().st_mtime_ns},
                        "probe": info})
    for spans_for_track in spans:
        spans_for_track.sort()
    return {"schema": "timeline-2", "profile": p,
            "tracks": tracks, "clips": checked,
            "duration": max(c["end"] for c in checked)}


def geometry(k):
    # MLT affine geometry: x/y are top-left percentages, scale is size.
    return f'{k["frame"]}={k["x"]*100:.4f}%/{k["y"]*100:.4f}%:{k["scale"]*100:.4f}%x{k["scale"]*100:.4f}%:{k["opacity"]*100:.4f}'


def rect(k):
    return f'{k["frame"]}={k["x"]*100:.4f}% {k["y"]*100:.4f}% {k["scale"]*100:.4f}% {k["scale"]*100:.4f}% {k["opacity"]:.4f}'


def xml_bytes(m):
    p = m["profile"]
    root = ET.Element("mlt", version="7.0.0", LC_NUMERIC="C", title="managed timeline")
    ET.SubElement(root, "profile", width=str(p["width"]), height=str(p["height"]),
                  progressive="1", frame_rate_num=str(p["fps_num"]),
                  frame_rate_den=str(p["fps_den"]), sample_aspect_num="1",
                  sample_aspect_den="1", display_aspect_num=str(p["width"]),
                  display_aspect_den=str(p["height"]))
    producers = {}
    for c in m["clips"]:
        pid = "producer_" + c["id"]
        producers[c["id"]] = pid
        prod = ET.SubElement(root, "producer", id=pid)
        for name, value in (("resource", c["input"]), ("mlt_service", "avformat")):
            ET.SubElement(prod, "property", name=name).text = value
        if c["gain_db"] is not None:
            f = ET.SubElement(prod, "filter")
            ET.SubElement(f, "property", name="mlt_service").text = "volume"
            ET.SubElement(f, "property", name="level").text = f'{10 ** (c["gain_db"] / 20):.8f}'
            ET.SubElement(f, "property", name="mcp:gain_db").text = str(c["gain_db"])
        if c["keyframes"]:
            f = ET.SubElement(prod, "filter")
            ET.SubElement(f, "property", name="mlt_service").text = "affine"
            ET.SubElement(f, "property", name="transition.geometry").text = ";".join(
                geometry(k) for k in c["keyframes"])
            ET.SubElement(f, "property", name="mcp:affine_keyframes").text = json.dumps(
                c["keyframes"], separators=(",", ":"), sort_keys=True)
    playlists = []
    for track in range(3):
        pl = ET.SubElement(root, "playlist", id=f"track_{track}")
        for c in sorted((x for x in m["clips"] if x["track"] == track), key=lambda x: x["start"]):
            if c["start"] > (pl.attrib.get("mcp_end") and int(pl.attrib["mcp_end"]) or 0):
                pos = int(pl.attrib.get("mcp_end", 0))
                ET.SubElement(pl, "blank", length=str(c["start"] - pos))
            ET.SubElement(pl, "entry", producer=producers[c["id"]], **{
                "in": str(c["source_in"]), "out": str(c["source_out"] - 1)})
            pl.attrib["mcp_end"] = str(c["end"])
        pl.attrib.pop("mcp_end", None)
        playlists.append(pl)
    tractor = ET.SubElement(root, "tractor", id="main", **{"in": "0", "out": str(m["duration"] - 1)})
    for i, pl in enumerate(playlists):
        attrs = {"producer": pl.attrib["id"], "hide": "video"} if i == 2 else {"producer": pl.attrib["id"], "hide": "audio"}
        ET.SubElement(tractor, "track", **attrs)
    # qtblend is the real compositor. Its animated rect is deliberately
    # separate from the affine filter on the producer, so the change is
    # visible even when the input producer has no alpha channel.
    overlays = [c for c in m["clips"] if c["track"] == 1]
    for c in overlays:
        tr = ET.SubElement(tractor, "transition", **{"in": str(c["start"]), "out": str(c["end"] - 1)})
        for n, value in (("mlt_service", "qtblend"), ("a_track", "0"),
                         ("b_track", "1"), ("always_active", "1")):
            ET.SubElement(tr, "property", name=n).text = value
        kfs = c["keyframes"] or [{"frame": c["start"], "x": 0, "y": 0,
                                  "scale": 1, "opacity": 1},
                                 {"frame": c["end"] - 1, "x": 0, "y": 0,
                                  "scale": 1, "opacity": 1}]
        ET.SubElement(tr, "property", name="rect").text = ";".join(rect(k) for k in kfs)
    ET.SubElement(root, "property", name="mcp:manifest").text = json.dumps(
        m, sort_keys=True, separators=(",", ":"))
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def melt_env(prefix):
    return dict(os.environ, QT_QPA_PLATFORM="offscreen",
                LD_LIBRARY_PATH=str(Path(prefix) / "lib"),
                MLT_REPOSITORY=str(Path(prefix) / "lib/mlt-7"),
                MLT_DATA=str(Path(prefix) / "share/mlt-7"))


def melt_binary(prefix):
    p = Path(prefix) / "bin/melt"
    return str(p) if p.is_file() else shutil.which("melt")


def check_melt(xml, prefix):
    binary = melt_binary(prefix)
    if not binary:
        fail("MISSING_MELT", "no se encontró melt")
    r = run([binary, "-silent", str(xml), "in=0", "out=1", "-consumer", "null"], 120,
            melt_env(prefix))
    if r.returncode:
        fail("MELT_LOAD", r.stderr.decode(errors="replace")[-500:])


def render(xml, output, start, end, prefix):
    binary = melt_binary(prefix)
    if not binary:
        fail("MISSING_MELT", "no se encontró melt")
    cmd = [binary, "-silent", str(xml), f"in={start}", f"out={end - 1}", "-consumer",
           f"avformat:{output}", "vcodec=libx264", "acodec=aac", "pix_fmt=yuv420p",
           "ar=48000", "movflags=+faststart", "crf=20", "threads=2",
           "real_time=-1", "terminate_on_pause=1"]
    r = run(cmd, env=melt_env(prefix))
    if r.returncode or not output.is_file():
        fail("RENDER", r.stderr.decode(errors="replace")[-500:])


def verify_output(path, ffprobe, expected, profile):
    cmd = [ffprobe, "-v", "error", "-count_frames", "-show_entries",
           "stream=codec_type,width,height,avg_frame_rate,nb_read_frames,"
           "sample_rate,pix_fmt", "-of", "json", str(path)]
    r = run(cmd, 30)
    if r.returncode:
        fail("OUTPUT_PROBE", r.stderr.decode(errors="replace")[-300:])
    data = json.loads(r.stdout)
    video = next((x for x in data.get("streams", []) if x.get("codec_type") == "video"), None)
    audio = next((x for x in data.get("streams", []) if x.get("codec_type") == "audio"), None)
    if not video or int(video.get("nb_read_frames", 0)) != expected:
        fail("FRAME_COUNT", "la salida no contiene los cuadros solicitados")
    if (video.get("width"), video.get("height")) != (profile["width"], profile["height"]):
        fail("OUTPUT_PROFILE", "resolución inesperada")
    if Fraction(video["avg_frame_rate"]) != Fraction(profile["fps_num"], profile["fps_den"]):
        fail("OUTPUT_PROFILE", "fps inesperado")
    if audio is None or str(audio.get("sample_rate")) != "48000":
        fail("OUTPUT_AUDIO", "se requieren 48 kHz")
    return {"frames": int(video["nb_read_frames"]), "audio_rate": 48000,
            "width": video["width"], "height": video["height"]}


def visual_delta(path, ffmpeg, frames):
    # Numeric visual evidence: compare first and last rendered frames.
    size = 64 * 64 * 3
    frames_raw = []
    for frame in (0, frames - 1):
        r = run([ffmpeg, "-v", "error", "-i", str(path),
                 "-vf", f"select='eq(n,{frame})',scale=64:64", "-frames:v", "1",
                 "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"], 60)
        if r.returncode or len(r.stdout) < size:
            fail("VISUAL_CHECK", "no se pudieron extraer cuadros")
        frames_raw.append(r.stdout[:size])
    a, b = frames_raw
    delta = sum(abs(x - y) for x, y in zip(a, b)) / len(a)
    return {"first_last_mean_abs": round(delta, 4), "changed": delta > 0.5}


def load(path, root, ffprobe):
    raw = path.read_bytes()
    if len(raw) > 64 * 1024 * 1024 or b"<!DOCTYPE" in raw.upper():
        fail("UNTRUSTED_XML", "XML no permitido")
    try:
        tree = ET.fromstring(raw)
        node = tree.find("./property[@name='mcp:manifest']")
        m = json.loads(node.text) if node is not None else None
    except Exception:
        fail("PROJECT", "proyecto inválido")
    if tree.tag != "mlt" or not isinstance(m, dict):
        fail("PROJECT", "solo se aceptan proyectos MLT gestionados")
    checked = validate_manifest({"manifest": m}, root, ffprobe)
    rebuilt = xml_bytes(checked)
    if rebuilt != raw:
        fail("PROJECT_CHANGED", "el proyecto no coincide con su manifiesto")
    return checked, raw


def process(req):
    root = Path(req["root"]).resolve()
    no_links(root)
    if not root.is_dir():
        fail("ROOT", "root no existe")
    tool, args = req["tool"], req.get("args", {})
    ffprobe, ffmpeg = req.get("ffprobe", "ffprobe"), req.get("ffmpeg", "ffmpeg")
    prefix = req.get("mlt_prefix", os.path.expanduser("~/.local/opt/ea-mlt-26.12/usr"))
    if tool == "video_project_build":
        m = validate_manifest(args, root, ffprobe)
        out = inside(root, args.get("output", ""), ".mlt")
        raw = xml_bytes(m)
        result = {"tool": tool, "output": str(out), "revision": sha(raw), "tracks": 3,
                  "duration_frames": m["duration"], "status": "dry_run"}
        if args.get("dry_run", True):
            return result
        if out.exists():
            fail("OUTPUT_EXISTS", "no se sobrescribe la salida")
        out.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=out.parent, prefix=".timeline-", delete=False) as f:
            temp = Path(f.name)
            f.write(raw)
        os.chmod(temp, 0o600)
        try:
            os.link(temp, out)
        except FileExistsError:
            fail("OUTPUT_EXISTS", "la salida apareció durante la operación")
        finally:
            temp.unlink(missing_ok=True)
        return dict(result, status="created")
    project = inside(root, args.get("project", ""), ".mlt", True)
    m, raw = load(project, root, ffprobe)
    if tool == "video_project_validate":
        checked = bool(args.get("check_melt", True))
        if checked:
            with tempfile.TemporaryDirectory(dir=root) as td:
                rebuilt = Path(td) / "validated.mlt"
                rebuilt.write_bytes(xml_bytes(m))
                check_melt(rebuilt, prefix)
        return {"tool": tool, "valid": True, "revision": sha(raw), "tracks": 3,
                "duration_frames": m["duration"], "melt_check": checked}
    if tool == "video_timeline_render":
        out = inside(root, args.get("output", ""), ".mp4")
        if out.exists():
            fail("OUTPUT_EXISTS", "no se sobrescribe la salida")
        start, end = integer(args.get("start", 0), "start"), integer(args.get("end", m["duration"]), "end", 1)
        if end <= start or end > m["duration"]:
            fail("RENDER_RANGE", "rango [start,end) inválido")
        if args.get("dry_run", True):
            return {"tool": tool, "status": "dry_run", "output": str(out),
                    "start": start, "end": end, "duration_frames": end - start}
        with tempfile.TemporaryDirectory(dir=root, prefix=".render-") as td:
            xml = Path(td) / "timeline.mlt"
            tmp_output = Path(td) / "render.mp4"
            xml.write_bytes(xml_bytes(m))
            render(xml, tmp_output, start, end, prefix)
            evidence = verify_output(tmp_output, ffprobe, end - start, m["profile"])
            visual = visual_delta(tmp_output, ffmpeg, end - start) if any(
                c["keyframes"] for c in m["clips"]) else {"changed": False, "reason": "sin keyframes"}
            out.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.link(tmp_output, out)
            except FileExistsError:
                fail("OUTPUT_EXISTS", "la salida apareció durante la operación")
        return {"tool": tool, "status": "created", "output": str(out),
                "start": start, "end": end, "duration_frames": end - start,
                "verification": evidence, "visual_verification": visual}
    fail("TOOL", "herramienta no soportada")


if __name__ == "__main__":
    try:
        print(json.dumps({"ok": True, **process(json.load(sys.stdin))}, separators=(",", ":")))
    except Exception as exc:
        print(json.dumps({"ok": False, "code": type(exc).__name__, "error": str(exc)[:500]},
                         separators=(",", ":")))
        sys.exit(1)
