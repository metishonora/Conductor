"""Recoverable file publication. Caller holds the shared board lock and the run lease."""

from __future__ import annotations

from . import agents, records, staging
from .common import Problem, atomic, digest, encode, now, require

RESULTS = {
    "unchanged": "파일을 적용하지 않았습니다.",
    "partial": "일부 파일만 적용됐습니다. 변경 목록과 백업을 확인하세요.",
    "conflict": "사용자 변경을 감지했습니다. 현재 파일과 백업을 확인하세요.",
    "unknown": "적용 여부를 확인하지 못했습니다. 작업 폴더와 백업을 확인하세요.",
    "applied": "파일은 적용됐습니다. 보고서와 세션 기록을 확인하세요.",
}


def begin(root, b, row, report, proposed, changed, sid):
    """Save intended hashes before changing session mapping or working files."""
    row["report_hash"] = digest(report)
    if sid:
        row["session_binding"] = digest([row["session_key"], sid])
    row["publication"] = {
        "state": "applying",
        "after": staging.hashes(proposed),
        "paths": list(changed),
        "outcome": report["state"],
        "verification": report["verification"],
    }
    row.update(state="running", ended=None, changed=[])
    records.save(root, b)


def complete(b, row):
    intent = row["publication"]
    row.update(
        state=intent["outcome"],
        verification=intent["verification"],
        version=digest(intent["after"]),
        after=intent["after"],
        changed=intent["paths"],
        ended=now(),
        error="",
    )
    intent["state"] = "applied" if intent["paths"] else "unchanged"
    if intent["paths"]:
        source = next(r for r in b["runs"] if r["id"] == row.get("draft_from", row["id"]))
        if source.get("draft"):
            source["draft"].update(state="applied", by=row["id"])


def revert_session(root, row):
    if not row.get("session_key"):
        return
    data = records.sessions(root)
    key = row["session_key"]
    if data.get(key, {}).get("run") != row["id"]:
        return
    previous = data.pop(key).get("prior")
    if previous:
        data[key] = previous
    atomic(root / "sessions.json", encode(data) + "\n")


def reconcile(root, row, task):
    try:
        return staging.reconcile(root, row, task)
    except (OSError, Problem, KeyError):
        row["publication"]["state"] = "unknown"
        row["changed"] = None
        return "unknown"


def fail(root, row, task, message):
    if "publication" in row:
        result = reconcile(root, row, task)
        if not row["publication"]["paths"] and result == "applied":
            result = row["publication"]["state"] = "unchanged"
        message += " " + RESULTS[result]
        try:
            revert_session(root, row)
        except (OSError, Problem, KeyError):
            message += " 세션 연결을 확인하세요. 새 세션으로 인계할 수 있습니다."
    else:
        row["changed"] = []
    row.update(state="failed", ended=now(), verification="unverified", error=message)


def recover_run(root, board, row):
    """Reconcile a dead owner's run, never rerun a CLI or replay an intended change."""
    row.update(
        state="interrupted",
        ended=now(),
        recovered=True,
        error="실행이 중단됐습니다. 잔여 프로세스와 변경 파일을 확인하세요.",
    )
    if row["role"] == "review":
        return
    task = next(t for t in board["tasks"] if t["id"] == row["task"])
    if "publication" in row:
        intent = row["publication"]
        result = reconcile(root, row, task)
        if result == "applied":
            try:
                staging.confirm_backup(root, row)
                report = records.get_report(root, row)
                agents.validate(report)
                require(
                    report["state"] == intent["outcome"]
                    and report["verification"] == intent["verification"],
                    "보고서 상태가 일치하지 않습니다.",
                )
                if not row.get("manual"):
                    key = row["session_key"]
                    entry = records.sessions(root).get(key, {})
                    require(
                        entry.get("run") == row["id"]
                        and digest([key, entry.get("id")]) == row["session_binding"],
                        "세션 연결 복구가 필요합니다.",
                    )
                complete(board, row)
            except (OSError, Problem, KeyError):
                fail(root, row, task, "백업·보고서·세션 중 검증하지 못한 기록이 있습니다.")
        else:
            fail(root, row, task, "적용 중 중단됐습니다.")
    if row.get("stage_id"):
        try:
            if staging.occupied(root, row):
                row["stage_retained"] = True
                if not row.get("draft") and not row.get("publication"):
                    stage = staging.stage_for(root, row)
                    staging.capture(root, row, task, stage)
                    row["extras"] = staging.extras(stage, task)
        except (OSError, Problem):
            row["stage_retained"] = True
