import subprocess
from qc import inspect


def test_good_bad_and_freeze(tmp_path):
    for name, source, db, fast in [
        ("good","testsrc2=size=1080x1920",6,True),
        ("bad","testsrc2=size=720x1280",0,False),
        ("black","color=black:size=320x180",6,True),
    ]:
        path = tmp_path / (name+".mp4")
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i",source+":r=24:d=2","-f","lavfi","-i",
                        "sine=sample_rate=48000:duration=2:frequency=440","-af",f"volume={db}dB",
                        "-c:a","aac","-c:v","libx264","-threads","2","-preset","ultrafast",
                        *(["-movflags","+faststart"] if fast else []),str(path)],check=True)
        data=inspect(dict(root=str(tmp_path),ffprobe="ffprobe",ffmpeg="ffmpeg",args=dict(input=str(path),fps=24)))
        checks=data["checks"]
        print(name, checks["resolution"]["value"],checks["integrated_lufs"]["value"],data["pass"])
        assert data["pass"] == (name=="good"),checks
        assert checks["faststart"]["pass"] == fast
        if name=="good":
            args=dict(input=str(path),fps=24,expected_frames=49,expected_channels=2)
            mismatch=inspect(dict(root=str(tmp_path),ffprobe="ffprobe",ffmpeg="ffmpeg",args=args))
            assert not mismatch["pass"]
            assert mismatch["checks"]["frames"]==dict(value=48,expected=49,**{"pass":False})
            assert mismatch["checks"]["channels"]["value"]==1
            args.update(expected_frames=48,expected_channels=1)
            assert inspect(dict(root=str(tmp_path),ffprobe="ffprobe",ffmpeg="ffmpeg",args=args))["pass"]
        if name=="bad":
            assert not checks["resolution"]["pass"] and not checks["integrated_lufs"]["pass"]
        if name=="black":
            assert not checks["black_starts_s"]["pass"] and not checks["freeze_starts_s"]["pass"]
