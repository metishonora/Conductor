"""사내 도구를 돌리고 결과를 Conductor의 형식으로 옮기는 예시. connect 폴더에 복사해 고친다."""

import json
import subprocess
import sys
import xml.etree.ElementTree as ElementTree
from pathlib import Path

TOOL = [r"C:\path\to\run_sil.bat"]  # 고칠 곳 1: 평소 쓰는 사내 명령
REPORT = "report.xml"  # 고칠 곳 2: 도구가 남기는 결과 파일


def run(job):
    command = [*TOOL, job["module"], job["source"], job["tests"], job["out"]]  # 고칠 곳 3: 인수
    with open(job["log"], "wb") as log:
        return subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, check=False).returncode


def read(file):
    """고칠 곳 4: 도구의 결과를 TC마다 한 줄로. 아래는 JUnit XML의 예다."""
    cases = []
    for case in ElementTree.parse(file).iter("testcase"):
        bad = case.find("failure")
        skipped = case.find("skipped") is not None
        cases.append(
            {
                "id": case.get("name"),
                "state": "failed" if bad is not None else "skipped" if skipped else "passed",
                "message": (bad.get("message") or bad.text or "").strip()[:500] if bad is not None else "",
            }
        )
    return cases


def main():
    job = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    code = run(job)
    report = Path(job["out"]) / REPORT
    if report.is_file():
        cases = read(report)
        bad = code != 0 or any(c["state"] == "failed" for c in cases)
        answer = {"state": "failed" if bad else "passed", "cases": cases}
    else:
        answer = {"state": "error", "message": f"결과 파일이 없습니다. 종료 코드 {code}"}
    Path(job["result"]).write_text(json.dumps(answer, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
