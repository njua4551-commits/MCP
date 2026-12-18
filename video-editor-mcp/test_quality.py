import json, os, subprocess, tempfile
from pathlib import Path

HERE=Path(__file__).parent
def call(root, tool, args, ffmpeg="ffmpeg", ffprobe="ffprobe"):
    p=subprocess.run(["python3",str(HERE/"quality.py")],input=json.dumps({"root":str(root),"tool":tool,"args":args,"ffmpeg":ffmpeg,"ffprobe":ffprobe}),text=True,capture_output=True)
    assert len(p.stdout.splitlines())==1
    return p, json.loads(p.stdout)
def test_probe_and_confinement():
    with tempfile.TemporaryDirectory() as d:
        root=Path(d); src=root/"tone.wav"
        subprocess.run(["ffmpeg","-y","-f","lavfi","-i","sine=frequency=440:duration=0.2",str(src)],check=True,capture_output=True)
        p,r=call(root,"video_probe",{"input":str(src)})
        assert p.returncode==0 and r["ok"] and "metadata" in r and "fps" in r
        p,r=call(root,"video_probe",{"input":"/tmp/nope.wav"})
        assert p.returncode==1 and not r["ok"]
def test_output_is_not_overwritten():
    with tempfile.TemporaryDirectory() as d:
        root=Path(d); src=root/"tone.wav"; src.write_bytes(b"x"); dst=root/"out.mp4"; dst.write_bytes(b"keep")
        p,r=call(root,"video_normalize_media",{"input":str(src),"output":str(dst)})
        assert p.returncode==1 and r["code"]=="ValueError" and dst.read_bytes()==b"keep"
