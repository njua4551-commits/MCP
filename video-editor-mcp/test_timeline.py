import json
import os
import subprocess
from pathlib import Path


HERE = Path(__file__).parent


def call(root, tool, args, **env):
    e = None if not env else {**__import__("os").environ, **env}
    p = subprocess.run(
        ["python3", str(HERE / "timeline.py")],
        input=json.dumps({"root": str(root), "tool": tool, "args": args}),
        text=True, capture_output=True, env=e,
    )
    return p.returncode, json.loads(p.stdout)


def fixture(tmp_path):
    media = tmp_path / "fixture.mp4"
    overlay = tmp_path / "overlay.mp4"
    subprocess.run([
        "ffmpeg", "-v", "error", "-f", "lavfi", "-i",
        "color=c=blue:s=320x180:r=30", "-f", "lavfi", "-i",
        "sine=frequency=440:sample_rate=48000", "-t", "2",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
        "-shortest", str(media),
    ], check=True)
    subprocess.run([
        "ffmpeg", "-v", "error", "-f", "lavfi", "-i",
        "color=c=red:s=320x180:r=30", "-f", "lavfi", "-i",
        "sine=frequency=880:sample_rate=48000", "-t", "2",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
        "-shortest", str(overlay),
    ], check=True)
    return media, overlay


def manifest(media, overlay):
    return {
        "profile": {"width": 320, "height": 180, "fps_num": 30, "fps_den": 1},
        "tracks": ["base", "overlay", "audio"],
        "clips": [
            {"id": "base", "input": str(media), "track": 0, "start": 0, "end": 60,
             "source_in": 0, "source_out": 60},
            {"id": "overlay", "input": str(overlay), "track": 1, "start": 0, "end": 60,
             "source_in": 0, "source_out": 60,
             "keyframes": [{"frame": 0, "x": 0, "scale": .5, "opacity": .8},
                           {"frame": 59, "x": .5, "scale": 1, "opacity": .8}]},
            {"id": "audio", "input": str(media), "track": 2, "start": 0, "end": 60,
             "source_in": 0, "source_out": 60, "gain_db": -3},
        ],
    }


def test_real_fixture_build_validate_render(tmp_path):
    media, overlay = fixture(tmp_path)
    out = tmp_path / "timeline.mlt"
    m = manifest(media, overlay)
    code, plan = call(tmp_path, "video_project_build", {"output": str(out), "manifest": m})
    assert code == 0 and plan["status"] == "dry_run" and not out.exists()
    code, made = call(tmp_path, "video_project_build",
                      {"output": str(out), "manifest": m, "dry_run": False})
    assert code == 0 and made["status"] == "created"
    xml = out.read_text()
    assert "affine" in xml and "qtblend" in xml and "gain_db" in xml
    code, valid = call(tmp_path, "video_project_validate",
                       {"project": str(out), "check_melt": True})
    assert code == 0 and valid["valid"] and valid["melt_check"]
    rendered = tmp_path / "preview.mp4"
    code, result = call(tmp_path, "video_timeline_render",
                        {"project": str(out), "output": str(rendered), "start": 0, "end": 60,
                         "dry_run": False})
    assert code == 0 and result["verification"]["frames"] == 60
    assert result["verification"]["audio_rate"] == 48000
    assert result["visual_verification"]["changed"]


def test_overlap_and_fake_source_rejected(tmp_path):
    media, overlay = fixture(tmp_path)
    m = manifest(media, overlay)
    m["clips"][1]["track"] = 0
    m["clips"][1]["start"] = 30
    m["clips"][1]["end"] = 90
    m["clips"][1]["source_out"] = 60
    code, result = call(tmp_path, "video_project_build",
                        {"output": str(tmp_path / "bad.mlt"), "manifest": m})
    assert code == 1 and result["error"].startswith("OVERLAP")
    m = manifest(media, overlay)
    m["clips"][0]["source_out"] = 999
    code, result = call(tmp_path, "video_project_build",
                        {"output": str(tmp_path / "bad2.mlt"), "manifest": m})
    assert code == 1 and result["error"].startswith("SOURCE_RANGE")


def test_output_is_not_overwritten(tmp_path):
    media, overlay = fixture(tmp_path)
    out = tmp_path / "timeline.mlt"
    m = manifest(media, overlay)
    assert call(tmp_path, "video_project_build",
                {"output": str(out), "manifest": m, "dry_run": False})[0] == 0
    original = out.read_bytes()
    code, result = call(tmp_path, "video_project_build",
                        {"output": str(out), "manifest": m, "dry_run": False})
    assert code == 1 and "OUTPUT_EXISTS" in result["error"]
    assert out.read_bytes() == original


def test_optional_vertical_60s(tmp_path):
    if os.environ.get("RUN_TIMELINE_60S") != "1":
        import pytest
        pytest.skip("opt-in: RUN_TIMELINE_60S=1")
    base, overlay = tmp_path / "base60.mp4", tmp_path / "overlay60.mp4"
    for color, target in (("blue", base), ("red", overlay)):
        subprocess.run([
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i",
            f"color=c={color}:s=1080x1920:r=24", "-f", "lavfi", "-i",
            "sine=frequency=440:sample_rate=48000", "-t", "60",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
            "-shortest", str(target),
        ], check=True)
    m = {
        "profile": {"width": 1080, "height": 1920, "fps_num": 24, "fps_den": 1},
        "tracks": ["base", "overlay", "audio"],
        "clips": [
            {"id": "base", "input": str(base), "track": 0, "start": 0, "end": 1440,
             "source_in": 0, "source_out": 1440},
            {"id": "overlay", "input": str(overlay), "track": 1, "start": 0, "end": 1440,
             "source_in": 0, "source_out": 1440,
             "keyframes": [{"frame": 0, "x": 0, "scale": .5, "opacity": .8},
                           {"frame": 1439, "x": .5, "scale": 1, "opacity": .8}]},
            {"id": "audio", "input": str(base), "track": 2, "start": 0, "end": 1440,
             "source_in": 0, "source_out": 1440, "gain_db": -3},
        ],
    }
    project = tmp_path / "vertical60.mlt"
    assert call(tmp_path, "video_project_build",
                {"output": str(project), "manifest": m, "dry_run": False})[0] == 0
    output = tmp_path / "vertical60.mp4"
    code, result = call(tmp_path, "video_timeline_render",
                        {"project": str(project), "output": str(output),
                         "start": 0, "end": 1440, "dry_run": False})
    assert code == 0 and result["verification"]["frames"] == 1440
