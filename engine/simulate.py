"""Offline deterministic fixture process. No network, model CLI, shell or repository writes."""

import json
import sys
import time
import uuid


def write(packet, kind):
    """Test cases and scenarios for the practice workspace, in the shape of its examples."""
    from pathlib import Path

    module = packet["module"]
    if kind == "tc" and packet.get("failed"):
        return {
            "state": "blocked",
            "summary": "TC의 기대값이 사양과 같아요. 코드를 고쳐야 해요.",
            "remaining": "사양의 문구와 실패한 TC를 함께 확인하세요.",
            "cases": [],
            "uncovered": [],
        }
    cases, blocks = [], []
    for n, key in enumerate(packet["requirements"]):
        for at, title in enumerate(("정상 조건", "경계 조건") if kind == "tc" else ("실장비 확인",), 1):
            name = f"TC_{module}_{2 * n + at:02d}" if kind == "tc" else f"T32_{module}_{n + 1:02d}"
            late = kind == "tc" and module == "SignalRx" and title == "경계 조건"
            file = "tests/" + module + ("_tc.yaml" if kind == "tc" else ".cmm")
            what = packet["task"]["goal"] + ", " + title
            cases.append({"id": name, "requirement": key, "title": what, "file": file})
            blocks.append(
                f"- id: {name}\n  requirement: {key}\n  title: {what}\n"
                + ("  expected: '500 ms에 만료'\n" if late else "  expected: '사양과 같음'\n")
                + ("  wrong: '501 ms에 만료'\n  fails_when: 'elapsed_ms > 500U'\n" if late else "")
                if kind == "tc"
                else f'PRINT "{name}"\n'
            )
    Path(cases[0]["file"]).write_text("".join(blocks), encoding="utf-8")
    report = {
        "state": "done",
        "summary": f"요구사항 {len(packet['requirements'])}건의 TC {len(cases)}건을 썼어요."
        if kind == "tc"
        else "실제 장비에서 확인할 시험을 썼어요.",
        "remaining": "없음",
        "cases": cases,
    }
    if kind == "tc":
        hard = {"requirement": packet["requirements"][0], "reason": "실제 등화가 꺼지는지는 장비에서만 볼 수 있어요."}
        return {**report, "uncovered": [hard] if module == "LightCtrl" else []}
    steps = ["전원을 켜고 디버거를 연결해요.", "자동 조명을 켠 뒤 신호를 끊어요.", "등화가 꺼지는지 읽고 처음 상태로 되돌려요."]
    return {**report, "equipment": "LightCtrl 보드와 TRACE32 디버거", "steps": steps}


def run(request):
    packet = request["packet"]
    test = request["simulation"]
    sid = request["session"] or "demo-" + uuid.uuid4().hex
    if test.get("wrong_session"):
        sid = "demo-wrong"
    p = request["profile"]
    if p["driver"] == "codex":
        print(json.dumps({"type": "thread.started", "thread_id": sid}))
        print(
            json.dumps({"type": "turn.started", "model": p["model"], "reasoning_effort": p["effort"]}),
            flush=True,
        )
    time.sleep(test.get("delay", 0.03))
    if test.get("fail"):
        return 17
    if test.get("write"):
        report = write(packet, test["write"])
    elif "files" in packet:
        findings = []
        for path, source in packet["files"].items():
            for i, line in enumerate(source.splitlines(), 1):
                if "elapsed_ms > 500U" in line:
                    findings.append(
                        {
                            "file": path,
                            "line": i,
                            "severity": "Major",
                            "issue": "생성 코드에서 정확히 500ms일 때 타임아웃이 발생하지 않습니다.",
                            "impact": "제한 시점에 타임아웃이 한 주기 늦게 설정됩니다.",
                            "recommendation": "생성 원본의 전이 조건을 >=로 바꾸고 499·500·501ms를 검증하세요.",
                        }
                    )
                if "mode == 7U" in line:
                    findings.append(
                        {
                            "file": path,
                            "line": i,
                            "severity": "Minor",
                            "issue": "User Code에 모드 값 7이 직접 쓰입니다.",
                            "impact": "상태의 의미가 드러나지 않아 변경 대상을 찾기 어렵습니다.",
                            "recommendation": "모드 정의의 이름 있는 상수를 사용하세요.",
                        }
                    )
        report = {
            "summary": "예시 코드에서 확인한 지적 사항입니다."
            if findings
            else "예시 규칙에 해당하는 항목이 없습니다.",
            "findings": findings,
            "uncertain": [],
            "unverified": ["모의 검사 · 실제 모델 리뷰, 빌드, SIL 미실행"],
        }
    else:
        task = packet["task"]
        fixed = False
        if (
            test.get("fix") == "LightCtrl"
            and task["module"] == "LightCtrl"
            and "LightCtrl.c" in task["files"]
        ):
            from pathlib import Path

            path = Path("LightCtrl.c")
            data = path.read_text(encoding="utf-8")
            if "mode == 7U" in data and "/* User Code */" in data:
                data = data.replace("/* User Code */", "/* User Code */\n#define MODE_AUTO_LIGHT 7U", 1)
                path.write_text(data.replace("mode == 7U", "mode == MODE_AUTO_LIGHT"), encoding="utf-8")
                fixed = True
        report = {
            "state": "blocked" if test.get("blocked") else "done",
            "summary": "모의 수정 · 모드 값 7을 MODE_AUTO_LIGHT로 바꿨어요."
            if fixed
            else task["goal"] + " · 합성 보고",
            "verification": "failed" if test.get("failed_test") else "unverified",
            "evidence": "모의 TC_DL_03 · 기대 Locked, 실제 Unlocked"
            if test.get("failed_test")
            else "모의 작업 · 실제 테스트 미실행",
            "remaining": "입력 조건 확인 필요" if test.get("blocked") else "실제 환경에서 검증 필요",
            "attempts": "없음",
        }
        if test.get("fix") == "SignalRx":
            report.update(
                state="blocked",
                summary="생성 영역이라 경계 조건을 직접 수정할 수 없어요.",
                remaining="생성 원본의 조건을 바꾸고 재생성한 뒤 경계값을 확인하세요.",
            )
    result = json.dumps(report, ensure_ascii=False)
    if p["driver"] == "claude":
        events = [
            {
                "type": "result",
                "session_id": sid,
                "is_error": False,
                "modelUsage": {p["model"]: {}},
                "effort": p["effort"],
                "result": result,
            }
        ]
    elif p["driver"] == "antigravity":
        events = [
            {
                "event": "result",
                "result": {"conversation_id": sid, "status": "SUCCESS", "response": result},
            }
        ]
    else:
        events = [
            {"type": "item.completed", "item": {"type": "agent_message", "text": result}},
            {"type": "turn.completed"},
        ]
    for event in events:
        sys.stdout.buffer.write((json.dumps(event, ensure_ascii=False) + "\n").encode())
    return 0


if __name__ == "__main__":
    sys.exit(run(json.loads(sys.stdin.buffer.read().decode())))
