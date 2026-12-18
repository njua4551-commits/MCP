import json
import os
import subprocess
import sys
from pathlib import Path


HERE = Path(__file__).parent
SCRIPT = HERE / "captions.py"


def invoke(root, tool, args, **extra):
    request = {"root": str(root), "tool": tool, "args": args, **extra}
    return subprocess.run([sys.executable, str(SCRIPT)], input=json.dumps(request),
                          text=True, capture_output=True)


def test_captions_srt_and_no_overwrite(tmp_path):
    words = tmp_path / "words.json"
    words.write_text(json.dumps({"words": [
        {"word": "Hola", "start": 0, "end": 0.4},
        {"word": "mundo", "start": 0.4, "end": 0.9},
    ]}))
    output = tmp_path / "captions.srt"
    result = invoke(tmp_path, "video_captions",
                    {"input": str(words), "output": str(output), "style": "sobrio"})
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["cues"] == 1
    assert "00:00:00,000 --> 00:00:00,900" in output.read_text()
    refused = invoke(tmp_path, "video_captions",
                     {"input": str(words), "output": str(output)})
    assert refused.returncode == 1
    assert json.loads(refused.stdout)["error"] == "OUTPUT_EXISTS"
    plan = invoke(tmp_path, "video_captions",
                  {"input": str(words), "output": str(tmp_path / "plan.srt"),
                   "dry_run": True})
    assert plan.returncode == 0
    assert json.loads(plan.stdout)["status"] == "dry_run"
    assert not (tmp_path / "plan.srt").exists()
    preview_plan = invoke(tmp_path, "video_captions",
                          {"input": str(words), "output": str(tmp_path / "preview.ass"),
                           "preview": True, "preview_output": str(tmp_path / "preview.png"),
                           "dry_run": True})
    assert preview_plan.returncode == 0
    assert not (tmp_path / "preview.ass").exists()
    assert not (tmp_path / "preview.png").exists()


def test_captions_boundary_and_symlink(tmp_path):
    outside = tmp_path.parent / "outside-words.json"
    outside.write_text('{"words":[{"word":"x","start":0,"end":1}]}')
    link = tmp_path / "link.json"
    link.symlink_to(outside)
    result = invoke(tmp_path, "video_captions",
                    {"input": str(link), "output": str(tmp_path / "x.srt")})
    assert result.returncode == 1
    assert json.loads(result.stdout)["error"] == "SYMLINK_NOT_ALLOWED"
    result = invoke(tmp_path, "video_captions",
                    {"input": str(outside), "output": str(tmp_path / "x.srt")})
    assert result.returncode == 1
    assert json.loads(result.stdout)["error"] == "PATH_OUTSIDE_ROOT"


def test_transcribe_with_lightweight_fake_tools(tmp_path):
    media = tmp_path / "input.mp4"
    media.write_bytes(b"fixture")
    model = tmp_path / "model.bin"
    model.write_bytes(b"fixture")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    ffprobe = bin_dir / "ffprobe"
    ffprobe.write_text("#!/bin/sh\nprintf '1.0\\n'\n")
    ffmpeg = bin_dir / "ffmpeg"
    ffmpeg.write_text("#!/bin/sh\n: > \"${@: -1}\" 2>/dev/null || :\n")
    # POSIX sh does not support ${@: -1}; the fake only needs to be invoked.
    ffmpeg.write_text("#!/bin/sh\nout=\"\"\nfor x in \"$@\"; do out=\"$x\"; done\n: > \"$out\"\n")
    whisper = bin_dir / "whisper"
    whisper.write_text("#!/bin/sh\nout=\"\"\nprev=\"\"\nfor x in \"$@\"; do [ \"$prev\" = \"-of\" ] && out=\"$x.json\"; prev=\"$x\"; done\nprintf '{\"segments\":[{\"words\":[{\"word\":\"hola\",\"start\":0,\"end\":0.45},{\"word\":\"mundo\",\"start\":0.45,\"end\":0.9}]}]}' > \"$out\"\n")
    for tool in (ffprobe, ffmpeg, whisper):
        tool.chmod(0o755)
    output = tmp_path / "transcript.json"
    result = invoke(tmp_path, "video_transcribe",
                    {"input": str(media), "output": str(output), "language": "es"},
                    ffmpeg=str(ffmpeg), ffprobe=str(ffprobe), whisper=str(whisper),
                    model=str(model))
    assert result.returncode == 0, result.stderr
    data = json.loads(output.read_text())
    assert [word["word"] for word in data["words"]] == ["hola", "mundo"]
    text_output = tmp_path / "transcript.txt"
    legacy = invoke(tmp_path, "video_transcribe",
                    {"input": str(media), "output": str(text_output), "language": "es"},
                    ffmpeg=str(ffmpeg), ffprobe=str(ffprobe), whisper=str(whisper),
                    model=str(model))
    assert legacy.returncode == 0
    assert text_output.read_text().strip() == "hola mundo"
