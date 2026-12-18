"""Optional conservative vidstab pass on a local MP4, never on playlists."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def main(req):
    root = Path(req["root"]).resolve(strict=True)
    args = req["args"]

    def local(key):
        path = Path(args[key])
        if not path.is_absolute() or not path.is_relative_to(root) or path.resolve() != path:
            raise ValueError("INVALID_PATH")
        if path.suffix.lower() != ".mp4" or path.is_symlink():
            raise ValueError("LOCAL_MP4_ONLY")
        return path

    src, dst = local("input"), local("output")
    if not src.is_file() or dst.exists() or not dst.parent.is_dir():
        raise ValueError("CHECK_SOURCE_AND_NEW_OUTPUT")
    cmd = [req["ffmpeg"], "-v", "error", "-nostdin", "-n", "-protocol_whitelist",
           "file", "-format_whitelist", "mov", "-i", str(src)]
    if args.get("dry_run", True):
        return {"status": "dry_run", "output": str(dst)}
    with tempfile.TemporaryDirectory(dir=dst.parent) as tmp:
        out = Path(tmp) / "out.mp4"
        subprocess.run(cmd + ["-vf", "vidstabdetect=shakiness=4:accuracy=9:result=motion.trf",
                              "-an", "-f", "null", "-"], cwd=tmp, check=True)
        effect = f"vidstabtransform=input=motion.trf:smoothing={args['smoothing']}:optzoom=1"
        subprocess.run(cmd + ["-vf", effect, "-map", "0:v:0", "-map", "0:a:0?", "-c:v",
                              "libx264", "-threads", "2", "-crf", "18", "-c:a", "copy",
                              "-movflags", "+faststart", str(out)], cwd=tmp, check=True)
        out.chmod(0o600)
        os.link(out, dst)
    return {"status": "created", "output": str(dst), "review": "Compare crop and motion with original"}


if __name__ == "__main__":
    try:
        print(json.dumps(dict(ok=True, **main(json.load(sys.stdin)))))
    except Exception as exc:
        print(json.dumps(dict(ok=False, error=str(exc)[:300])))
        sys.exit(1)
