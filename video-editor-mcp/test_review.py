import json
import pytest
from quality import review_av, sha256

def test_review(tmp_path):
    media=tmp_path/"sample.mp4"
    media.write_bytes(b"fixture")
    report=tmp_path/"sample.json"
    data={"archivo":sha256(media),"local":True,
          "video":{"inicio":0,"fin":2,"n":2,"cuadros":[[0],[1]],"visuales":[[1,1]],
                   "alertas":[["fijo",0,1.5]],"escenas":[[0,2]]},
          "audio":{"rms":[[0,-120],[1,-22]],"ataques":[[.8,1],[1.1,1]],"silencios":[[0,.3]]}}
    report.write_text(json.dumps(data))
    args={"input":str(media),"report":str(report),"start":1}
    r=review_av(tmp_path,args)
    assert r["pairs"][0]["delta_ms"]==100 and r["pairs"][0]["candidates"]==2
    assert r["times"]==[1] and r["alert_count"]==1 and not r["silence"]
    with pytest.raises(ValueError,match="MARK_RANGE"):
        review_av(tmp_path,dict(args,marks=[2]))
    with pytest.raises(ValueError,match="PATH_ROOT"):
        review_av(tmp_path,dict(args,report=str(tmp_path.parent/"sample.json")))
    media.write_bytes(b"changed")
    with pytest.raises(ValueError,match="REPORT_MISMATCH"):
        review_av(tmp_path,args)
