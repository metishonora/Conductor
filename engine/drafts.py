"""On-demand, local-only comparison and explicit adoption of a rejected worker copy."""

from __future__ import annotations

import hashlib
from contextlib import ExitStack
from difflib import unified_diff

from . import basis, publication, records, runner, staging, tickets
from .common import Problem, digest, require, snapshots, tag


def find(b, rid):
    rid = tag(rid)
    row = next((r for r in b["runs"] if r["id"] == rid), None)
    require(
        row and row["state"] != "running" and row.get("draft", {}).get("state") == "available",
        "이미 처리했거나 비교할 변경본이 없습니다.",
    )
    task = next(t for t in b["tasks"] if t["id"] == row["task"])
    return row, task


def eligibility(b, ds, row, t, current, proposed):
    later = [r for r in b["runs"][b["runs"].index(row) + 1 :] if r.get("task") == t["id"]]
    if any(
        r.get("draft_from") != row["id"]
        or r["state"] != "failed"
        or r.get("publication", {}).get("state") != "unchanged"
        for r in later
    ):
        return "후속 실행이 있습니다. 최신 작업에서 파일을 확인하세요."
    if row.get("draft_incomplete"):
        return "일부 변경본을 보관하지 못했습니다. 남은 임시 폴더를 확인하세요."
    if row["state"] == "blocked":
        return "담당자 확인이 필요한 보류 작업입니다. 조건을 확정한 뒤 다시 실행하세요."
    if staging.hashes(current) != row["before"]:
        return "실행 후 원본이 달라졌습니다. 파일을 직접 대조하세요."
    if row["decisions"] != [d["id"] for d in records.current_decisions(ds, t)]:
        return "적용할 결정이 바뀌었습니다. 현재 조건으로 다시 실행하세요."
    if sum(len(item["text"].encode()) for item in proposed.values() if item) > staging.LIMIT:
        return "적용할 파일의 합이 512 KiB를 넘습니다. 범위를 나눠 주세요."
    if not all(item and item["text"].strip() for item in proposed.values()):
        return "비어 있거나 누락된 파일을 확인하세요."
    if any(t["module"] in x["modules"] for x in runner.active(b) + tickets.waiting(b)):
        return "같은 모듈의 실행이나 대기 요청을 먼저 확인하세요."
    return ""


def display_text(item):
    if not item:
        return ""
    text = item["text"]
    # Snapshots decode UTF-8-SIG. Preserve any difference in BOM in the visible comparison.
    if item["hash"] != hashlib.sha256(text.encode()).hexdigest():
        return "⟨UTF-8 BOM⟩" + text
    return text


def lines(text):
    # Show meaningful line-ending-only changes, including a missing newline at EOF.
    for line in text.splitlines(keepends=True):
        if line.endswith("\r\n"):
            yield line[:-2] + " ␍"
        elif line.endswith("\n"):
            yield line[:-1]
        else:
            yield line + " ⟨줄바꿈 없음⟩"


def inspect(root, b, ds, rid):
    row, t = find(b, rid)
    saved = staging.draft_data(root, row, t)
    current = snapshots(root, records.paths(t), True)
    proposed = {**current, **saved}
    reason = eligibility(b, ds, row, t, current, proposed)
    if not reason and t.get("basis"):
        try:
            basis.assert_ready(root, b, ds, t)
        except (OSError, Problem):
            reason = "사양을 다시 확인한 뒤 현재 조건으로 실행하세요."
    if not previewable(current, saved):
        reason = reason or "화면에 전체 차이를 표시할 수 없어 적용을 보류합니다."
    stamp = digest([row["id"], tickets.stamp(root, b, ds, t, current), staging.hashes(saved)])
    return row, t, current, proposed, saved, reason, stamp


def compare(root, rid):
    with records.transaction(root) as (b, ds):
        row, t, current, _, saved, reason, stamp = inspect(root, b, ds, rid)
    # Keep potentially expensive line comparisons outside the workspace lock.
    files = difference(current, saved)
    return {"run": row["id"], "task": t["id"], "files": files, "stamp": stamp, "reason": reason}


def difference(current, saved):
    files = []
    visible = previewable(current, saved)
    for name, item in saved.items():
        original = current[name]
        left = display_text(original)
        right = display_text(item)
        if left == right:
            diff = "표시할 텍스트 차이가 없습니다. 인코딩이나 BOM을 확인하세요."
        elif not visible:
            diff = "큰 파일은 로컬에서 직접 비교하세요."
        else:
            changes = unified_diff(list(lines(left)), list(lines(right)), n=3, lineterm="")
            diff = "\n".join(list(changes)[2:])
        files.append({"file": name, "diff": diff, "created": not original})
    return files


def kept(places, expected):
    """The first stored copy that is still exactly what the run recorded."""
    for path in places:
        try:
            raw = staging.checked_bytes(path, expected)
            return {"text": raw.decode("utf-8-sig"), "hash": expected}
        except (OSError, UnicodeDecodeError, Problem):
            continue
    return None


def changes(root, rid):
    """What one finished run changed in the work files. Reads only copies that match its record."""
    rid = tag(rid)
    with records.transaction(root) as (b, _):
        at = next((i for i, r in enumerate(b["runs"]) if r["id"] == rid), None)
        row = b["runs"][at] if at is not None else None
        require(
            row
            and row["role"] == "implementation"
            and row["state"] != "running"
            and row.get("changed")
            and row.get("after"),
            "이 실행에서 바뀐 코드가 없습니다.",
        )
        later = [r for r in b["runs"][at + 1 :] if row["module"] in (r.get("module"), *r["modules"])]
        before, after, lost = {}, {}, []
        for name in row["changed"]:
            was, now = row["before"].get(name), row["after"].get(name)
            places = [root / "work" / name] + [staging.moved(root, r, name) for r in later]
            old = kept([staging.moved(root, row, name)], was) if was else None
            new = kept(places, now) if now else None
            if not new or (was and not old):
                lost.append(name)
            else:
                before[name], after[name] = old, new
    return {"run": rid, "files": difference(before, after), "lost": lost}


def apply(root, b, ds, rid, expected):
    row, t, current, proposed, saved, reason, stamp = inspect(root, b, ds, rid)
    require(expected == stamp, "비교 이후 파일이나 작업이 바뀌었습니다. 다시 비교하세요.")
    require(not reason, reason)
    report = {
        "summary": row["id"] + "의 보관본을 사용자가 확인하고 적용했습니다.",
        "state": "done",
        "verification": "unverified",
        "evidence": "사용자 확인 · 테스트 미실행",
        "remaining": "적용한 코드의 검증 필요",
        "attempts": "없음",
    }
    with ExitStack() as stack:
        manual = runner.reserve(
            root,
            b,
            stack,
            {"model": "변경본 적용", "alias": "manual", "driver": "manual", "effort": "해당 없음"},
            task=t["id"],
            module=t["module"],
            modules=[t["module"]],
            role=t["role"],
            feature=t["feature"],
            manual=True,
            **({"basis": t["basis"]} if t.get("basis") else {}),
            decisions=row["decisions"],
            before=staging.hashes(current),
            draft_from=rid,
            changed=[],
        )
        try:
            publication.begin(root, b, manual, report, proposed, list(saved), None)
            records.write_report(root, manual, report)
            staging.publish(root, manual, t, current, proposed)
            publication.complete(b, manual)
        except (OSError, Problem) as exc:
            message = (
                str(exc) if isinstance(exc, Problem) else "변경본 적용 중 저장 오류가 발생했습니다."
            )
            publication.fail(root, manual, t, message)
            records.save(root, b)
            raise Problem(manual["error"]) from exc
        records.save(root, b)
    staging.remove_draft(root, row)
    return t


def previewable(current, saved):
    budget = 180_000
    for name, item in saved.items():
        left = display_text(current[name])
        right = display_text(item)
        if left != right:
            budget -= len(left) + len(right)
            if budget < 0 or left.count("\n") + right.count("\n") > 6000:
                return False
    return True


def discard(root, b, ds, rid, expected):
    row, _, _, _, _, _, stamp = inspect(root, b, ds, rid)
    require(stamp == expected, "비교 이후 변경됐습니다. 다시 확인하세요.")
    require(staging.remove_draft(root, row), "변경본이 사용 중입니다. 파일을 닫고 다시 시도하세요.")
    row["draft"]["state"] = "discarded"
