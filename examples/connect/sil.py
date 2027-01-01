"""연습용 SIL. 코드를 돌리지 않고, TC에 적힌 글자가 코드에 있는지만 본다."""

import json
import re
import sys
from pathlib import Path

job = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
code = "\n".join((Path(job["source"]) / n).read_text(encoding="utf-8") for n in job["files"])
plan = "\n".join(f.read_text(encoding="utf-8") for f in sorted(Path(job["tests"]).rglob("*.yaml")))
cases = []
for case in job["cases"]:
    block = plan.partition(f"id: {case['id']}\n")[2].partition("- id: ")[0]
    fault = re.search(r"fails_when: '(.*)'", block)
    found = fault and fault[1] in code
    words = {k: (re.search(rf"{k}: '(.*)'", block) or [0, ""])[1] for k in ("expected", "wrong")}
    cases.append(
        {
            "id": case["id"],
            "state": "failed" if found else "passed",
            "expected": words["expected"],
            "actual": words["wrong"] if found else words["expected"],
        }
    )
Path(job["log"]).write_text("\n".join(c["id"] + " " + c["state"] for c in cases) + "\n", encoding="utf-8")
state = "failed" if any(c["state"] == "failed" for c in cases) else "passed"
Path(job["result"]).write_text(json.dumps({"state": state, "cases": cases}, ensure_ascii=False), encoding="utf-8")
