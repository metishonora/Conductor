"""연습용 빌드. 컴파일하지 않고 중괄호의 짝만 본다."""

import json
import sys
from pathlib import Path

job = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
lines = []
for name in job["files"]:
    text = (Path(job["source"]) / name).read_text(encoding="utf-8")
    bad = text.count("{") != text.count("}")
    lines.append(f"{name}: " + ("error: 중괄호의 짝이 맞지 않습니다." if bad else "ok"))
Path(job["log"]).write_text("\n".join(lines) + "\n", encoding="utf-8")
wrong = [x for x in lines if "error" in x]
answer = {"state": "failed" if wrong else "passed", "message": "\n".join(wrong)}
Path(job["result"]).write_text(json.dumps(answer, ensure_ascii=False), encoding="utf-8")
