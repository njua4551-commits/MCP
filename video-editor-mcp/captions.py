"""Local transcription and caption generation for video-editor-mcp.

The program is deliberately a small JSON-lines-like command: one JSON object is
read from stdin and one JSON object is written to stdout.  It never accepts a
path outside ``root`` and never replaces an existing file.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any


class OperationalError(Exception):
    pass


def fail(message: str) -> None:
    raise OperationalError(message)


def check_no_symlink(path: Path, root: Path) -> None:
    """Reject symlinks in every existing component between root and path."""
    try:
        relative = path.relative_to(root)
    except ValueError:
        fail("PATH_OUTSIDE_ROOT")
    current = Path(path.anchor)
    for part in Path(path).relative_to(Path(path.anchor)).parts:
        current /= part
        if current.exists() and current.is_symlink():
            fail("SYMLINK_NOT_ALLOWED")


def paths(req: dict[str, Any], args: dict[str, Any], *, output: bool = False) -> tuple[Path, Path]:
    raw_root = req.get("root")
    if not isinstance(raw_root, str) or not os.path.isabs(raw_root):
        fail("INVALID_ROOT")
    root = Path(raw_root)
    if not root.is_dir():
        fail("ROOT_NOT_FOUND")
    check_no_symlink(root, root)
    name = args.get("input")
    if output:
        name = args.get("output")
    if not isinstance(name, str) or not os.path.isabs(name):
        fail("PATH_MUST_BE_ABSOLUTE")
    path = Path(name)
    check_no_symlink(path, root)
    if path == root or not path.is_relative_to(root):
        fail("PATH_OUTSIDE_ROOT")
    if output:
        if path.exists():
            fail("OUTPUT_EXISTS")
        if not path.parent.is_dir():
            fail("OUTPUT_DIRECTORY_NOT_FOUND")
    elif not path.is_file():
        fail("INPUT_NOT_FOUND")
    return root, path


def atomic_write(path: Path, data: bytes) -> None:
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temp = Path(temporary)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temp, path)
        except FileExistsError:
            fail("OUTPUT_EXISTS")
    finally:
        temp.unlink(missing_ok=True)


def command_path(req: dict[str, Any], key: str, default: str) -> str:
    value = req.get(key, default)
    if not isinstance(value, str) or not value:
        fail(f"INVALID_{key.upper()}")
    return value


def job_timeout() -> float:
    value = os.environ.get("VIDEO_JOB_TIMEOUT", "600")
    try:
        timeout = float(value)
    except ValueError:
        fail("INVALID_VIDEO_JOB_TIMEOUT")
    if not 0.1 <= timeout <= 3600:
        fail("INVALID_VIDEO_JOB_TIMEOUT")
    return timeout


FORMAT_WHITELIST = "mov,mp4,m4v,matroska,webm,avi,mpegts,wav"


def safe_output(req: dict[str, Any], args: dict[str, Any], key: str) -> Path:
    copied = dict(args)
    copied["output"] = args.get(key)
    return paths(req, copied, output=True)[1]


def run_transcribe(req: dict[str, Any], args: dict[str, Any]) -> dict[str, Any]:
    _, source = paths(req, args)
    _, destination = paths(req, args, output=True)
    if destination.suffix.lower() not in {".json", ".txt"}:
        fail("TRANSCRIPT_OUTPUT_MUST_BE_JSON_OR_TEXT")
    ffmpeg = command_path(req, "ffmpeg", "ffmpeg")
    ffprobe = command_path(req, "ffprobe", "ffprobe")
    whisper = command_path(req, "whisper", "whisper-cli")
    model = req.get("model")
    if not isinstance(model, str) or not model:
        fail("MODEL_NOT_CONFIGURED")
    if args.get("model") == "small":
        model = str(Path(model).with_name("ggml-small.bin"))
    if not Path(model).is_file():
        fail("MODEL_NOT_FOUND")
    language = args.get("language", "auto")
    if not isinstance(language, str) or not re.fullmatch(r"[A-Za-z-]{1,16}", language):
        fail("INVALID_LANGUAGE")
    dry_run = bool(args.get("dry_run", False))
    if dry_run:
        return {"status": "dry_run", "output": str(destination), "source": str(source)}
    timeout = job_timeout()
    with tempfile.TemporaryDirectory(prefix=".captions-", dir=source.parent) as work:
        wav = Path(work) / "audio.wav"
        probe = subprocess.run(
            [ffprobe, "-protocol_whitelist", "file", "-format_whitelist", FORMAT_WHITELIST,
             "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(source)],
            capture_output=True, text=True, timeout=timeout,
        )
        if probe.returncode:
            fail("PROBE_FAILED")
        try:
            duration = float(probe.stdout.strip())
        except ValueError:
            fail("INVALID_DURATION")
        converted = subprocess.run(
            [ffmpeg, "-protocol_whitelist", "file", "-format_whitelist", FORMAT_WHITELIST,
             "-v", "error", "-nostdin", "-i", str(source), "-ar", "16000",
             "-ac", "1", "-c:a", "pcm_s16le", str(wav)],
            capture_output=True, text=True, timeout=timeout,
        )
        if converted.returncode:
            fail("AUDIO_CONVERSION_FAILED")
        prefix = Path(work) / "transcript"
        whisper_args = ["-m", model, "-f", str(wav), "-l", language,
                        "-ojf", "-ml", "1", "-sow", "-t", "2", "-of", str(prefix)]
        terms = args.get("terms", [])
        if terms and not isinstance(terms, list):
            fail("INVALID_TERMS")
        if terms:
            whisper_args += ["--prompt", ", ".join(str(term) for term in terms)]
        transcript = subprocess.run(
            [whisper, *whisper_args], capture_output=True, text=True, timeout=timeout,
        )
        if transcript.returncode:
            fail("TRANSCRIPTION_FAILED")
        json_file = prefix.with_suffix(".json")
        try:
            raw = json.loads(json_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            try:
                raw = json.loads(transcript.stdout)
            except json.JSONDecodeError:
                fail("TRANSCRIPTION_JSON_MISSING")
    # whisper.cpp -ml 1 -sow emits word segments with millisecond offsets.
    if isinstance(raw, dict) and isinstance(raw.get("transcription"), list):
        for segment in raw["transcription"]:
            if "words" not in segment and "offsets" in segment:
                offsets = segment["offsets"]
                segment["words"] = [{"word":segment["text"],"start":offsets["from"]/1000,
                                      "end":offsets["to"]/1000}]
    words = normalize_words(raw, duration)
    if not words:
        fail("NO_SPEECH")
    terms = args.get("terms", [])
    if terms and not isinstance(terms, list):
        fail("INVALID_TERMS")
    result = {"schema_version": 1, "language": language, "duration": duration,
              "words": words, "terms": terms, "source": str(source)}
    if destination.suffix.lower() == ".txt":
        atomic_write(destination, (" ".join(word["word"] for word in words) + "\n").encode("utf-8"))
    else:
        if not args.get("word_timestamps",True):
            result["text"] = " ".join(word["word"] for word in words)
            del result["words"]
        atomic_write(destination, (json.dumps(result, ensure_ascii=False, indent=2) + "\n").encode())
    return {"output": str(destination), "words": len(words), "duration": duration}


def normalize_words(raw: Any, duration: float) -> list[dict[str, Any]]:
    candidates = raw.get("words") if isinstance(raw, dict) else None
    if not isinstance(candidates, list):
        segments = raw.get("transcription") or raw.get("segments") if isinstance(raw, dict) else None
        if not isinstance(segments, list):
            fail("TRANSCRIPTION_HAS_NO_SEGMENTS")
        candidates = []
        for segment in segments:
            if not isinstance(segment, dict):
                continue
            nested = segment.get("words")
            if isinstance(nested, list):
                candidates.extend(nested)
                continue
            fail("WORD_TIMESTAMPS_MISSING")
    words = []
    for item in candidates:
        if not isinstance(item, dict):
            continue
        text = str(item.get("word", item.get("text", ""))).strip()
        if not text:
            continue
        try:
            start = float(item.get("start", item.get("t0", 0)))
            end = float(item.get("end", item.get("t1", start)))
        except (TypeError, ValueError):
            fail("INVALID_WORD_TIMES")
        if start < 0 or end < start or end > duration + 0.5:
            fail("INVALID_WORD_TIMES")
        words.append({"word": text, "start": round(start, 3), "end": round(end, 3)})
    if not words:
        fail("TRANSCRIPTION_HAS_NO_WORDS")
    return words


def read_words(path: Path) -> list[dict[str, Any]]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        fail("INVALID_WORDS_JSON")
    words = raw.get("words") if isinstance(raw, dict) else raw
    if not isinstance(words, list):
        fail("WORDS_LIST_REQUIRED")
    normalized = []
    for word in words:
        if not isinstance(word, dict):
            fail("INVALID_WORD")
        text = str(word.get("word", word.get("text", ""))).strip()
        try:
            start, end = float(word["start"]), float(word["end"])
        except (KeyError, TypeError, ValueError):
            fail("INVALID_WORD_TIMES")
        if not text or start < 0 or end < start:
            fail("INVALID_WORD")
        normalized.append({"word": text, "start": start, "end": end})
    if not normalized:
        fail("EMPTY_WORDS")
    return normalized


def ass_escape(text: str) -> str:
    return text.replace("\\", r"\\" ).replace("{", r"\{").replace("}", r"\}")


def srt_time(seconds: float) -> str:
    ms = max(0, round(seconds * 1000))
    hours, ms = divmod(ms, 3_600_000)
    minutes, ms = divmod(ms, 60_000)
    secs, ms = divmod(ms, 1000)
    return f"{hours:02}:{minutes:02}:{secs:02},{ms:03}"


def run_captions(req: dict[str, Any], args: dict[str, Any]) -> dict[str, Any]:
    _, source = paths(req, args)
    _, destination = paths(req, args, output=True)
    words = read_words(source)
    style = args.get("style", "sobrio")
    platform = args.get("platform", "generic")
    if style not in {"sobrio", "palabra-a-palabra"}:
        fail("UNKNOWN_STYLE")
    if not isinstance(platform, str) or len(platform) > 32:
        fail("INVALID_PLATFORM")
    fmt = args.get("format", destination.suffix.lower().lstrip("."))
    if fmt not in {"ass", "srt"} or destination.suffix.lower() != f".{fmt}":
        fail("CAPTION_FORMAT_MISMATCH")
    dry_run = bool(args.get("dry_run", False))
    preview = bool(args.get("preview", False))
    preview_path = None
    if preview:
        if not args.get("preview_output"):
            fail("PREVIEW_OUTPUT_REQUIRED")
        preview_path = safe_output(req, args, "preview_output")
        if preview_path.suffix.lower() != ".png":
            fail("PREVIEW_MUST_BE_PNG")
    if style == "palabra-a-palabra":
        cues = words
    else:
        cues, current = [], []
        for word in words:
            if current and (word["start"] - current[0]["start"] > 3.5 or len(" ".join(x["word"] for x in current)) >= 42):
                cues.append({"word": " ".join(x["word"] for x in current), "start": current[0]["start"], "end": current[-1]["end"]})
                current = []
            current.append(word)
        if current:
            cues.append({"word": " ".join(x["word"] for x in current), "start": current[0]["start"], "end": current[-1]["end"]})
    margin = {"youtube": 423, "tiktok": 480, "reels": 461}.get(platform.lower(), 400)
    if fmt == "srt":
        body = "\n\n".join(f"{i}\n{srt_time(c['start'])} --> {srt_time(c['end'])}\n{c['word']}"
                           for i, c in enumerate(cues, 1)) + "\n"
    else:
        alignment = 2
        lines = ["[Script Info]", "ScriptType: v4.00+", "PlayResX: 1080", "PlayResY: 1920",
                 "", "[V4+ Styles]", "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
                 "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, "
                 "Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
                 f"Style: Default,Arial,58,&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,1,0,0,0,100,100,0,0,1,3,1,{alignment},90,216,{margin},1",
                 "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
        for cue in cues:
            lines.append(f"Dialogue: 0,{ass_time(cue['start'])},{ass_time(cue['end'])},Default,,0,0,0,,{ass_escape(cue['word'])}")
        body = "\n".join(lines) + "\n"
    result = {"output": str(destination), "format": fmt, "style": style, "platform": platform,
              "cues": len(cues), "preview": str(preview_path) if preview_path else None}
    if dry_run:
        return {"status": "dry_run", **result}
    atomic_write(destination, body.encode("utf-8"))
    if preview_path:
        make_preview(preview_path, cues, command_path(req, "ffmpeg", "ffmpeg"),body,fmt,margin)
    return result


def make_preview(destination, cues, ffmpeg, body, fmt, margin):
    """Render a local PNG showing the configured safe zones and first cue."""
    timeout = job_timeout()
    with tempfile.TemporaryDirectory(prefix=".caption-preview-", dir=destination.parent) as work:
        (Path(work)/("sample."+fmt)).write_text(body,encoding="utf-8")
        instant=(cues[0]["start"]+cues[0]["end"])/2
        temporary = Path(work) / "preview.png"
        filter_graph = (
            f"drawbox=x=90:y=230:w=774:h={1690-margin}:color=green@0.75:t=5,"
            f"drawbox=x=90:y={1920-margin}:w=774:h={margin}:color=yellow@0.8:t=5,"
            f"settb=1/1000,setpts=PTS+{round(instant*1000)},subtitles=sample.{fmt},setpts=PTS-STARTPTS"
        )
        result = subprocess.run(
            [ffmpeg, "-protocol_whitelist", "file", "-format_whitelist", "lavfi,image2",
             "-v", "error", "-nostdin", "-f", "lavfi", "-i",
             "color=c=black:s=1080x1920:d=1", "-vf", filter_graph,
             "-frames:v", "1", str(temporary)],cwd=work,
            capture_output=True, text=True, timeout=timeout,
        )
        if result.returncode or not temporary.is_file():
            fail("PREVIEW_FAILED")
        try:
            os.link(temporary, destination)
        except FileExistsError:
            fail("OUTPUT_EXISTS")


def ass_time(seconds: float) -> str:
    centiseconds = max(0, round(seconds * 100))
    hours, centiseconds = divmod(centiseconds, 360000)
    minutes, centiseconds = divmod(centiseconds, 6000)
    secs, centiseconds = divmod(centiseconds, 100)
    return f"{hours}:{minutes:02}:{secs:02}.{centiseconds:02}"


def main() -> None:
    try:
        request = json.load(sys.stdin)
        if not isinstance(request, dict):
            fail("REQUEST_OBJECT_REQUIRED")
        tool = request.get("tool")
        args = request.get("args", {})
        if not isinstance(args, dict):
            fail("ARGS_OBJECT_REQUIRED")
        if tool == "video_transcribe":
            result = run_transcribe(request, args)
        elif tool == "video_captions":
            result = run_captions(request, args)
        else:
            fail("UNKNOWN_TOOL")
        print(json.dumps({"ok": True, **result}, ensure_ascii=False))
    except subprocess.TimeoutExpired:
        print(json.dumps({"ok": False, "error": "VIDEO_JOB_TIMEOUT"}))
        sys.exit(1)
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)[:350]}, ensure_ascii=False))
        sys.exit(1)


if __name__ == "__main__":
    main()
