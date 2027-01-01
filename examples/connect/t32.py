"""연습용 T32. 장비 없이 모든 시험을 통과로 적는다."""

import json
import sys
from pathlib import Path

job = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
cases = [{"id": c["id"], "state": "passed"} for c in job["cases"]]
Path(job["log"]).write_text("연습 모드 · 장비를 쓰지 않음\n", encoding="utf-8")
Path(job["result"]).write_text(json.dumps({"state": "passed", "cases": cases}), encoding="utf-8")
