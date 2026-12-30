"""Shared rules for module reviews, selected snapshots and legacy feature reports."""

from __future__ import annotations

from . import agents, records, tickets
from .common import require, snapshots, version


def groups(tasks):
    """The same module under another feature is a different review target."""
    result = {}
    for t in tasks:
        if t["role"] == "implementation":
            result.setdefault((t["feature"], t["module"]), []).append(t)
    return result


def files_for(tasks):
    return sorted({p for t in tasks if t["role"] == "implementation" for p in records.paths(t)})


def modules_for(files):
    return sorted({name.partition("/")[0] for name in files})


def scope_for(files):
    return "module" if len(modules_for(files)) == 1 else "integration"


def scope_of(row):
    # A previous feature-wide pass never implied an explicit integration check.
    return row.get("review_scope") or ("module" if len(modules_for(row["files"])) == 1 else "legacy")


def identity(row):
    return (
        scope_of(row),
        row.get("feature"),
        tuple(sorted(row.get("review_tasks") or [])),
        tuple(sorted(row["files"])),
    )


def ready(root, b, ds, tasks, *, legacy=False):
    """Only a new completion under the module policy may trigger a paid request."""
    rows = [records.latest(b, t) for t in tasks]
    if not tasks or (not legacy and not any(r and r.get("review_policy") == "module" for r in rows)):
        return False
    ids = {t["id"] for t in tasks}
    if any(j.get("task") in ids for j in tickets.waiting(b)):
        return False
    if not all(records.status(root, b, ds, t) == "done" for t in tasks):
        return False
    for row in rows:
        agents.validate(records.get_report(root, row))
    return True


def already_requested(b, feature, files, rev, ticket=None):
    # An automatic attempt, cancellation or failure consumes this version. A
    # superseded ticket skipped before launch must not suppress its replacement.
    for row in b["runs"] + b.get("desk", {}).get("jobs", []):
        if (
            row.get("automatic")
            and row["feature"] == feature
            and row["files"] == files
            and row.get("version", row.get("stamp")) == rev
            and row["id"] != ticket
            and row["state"] != "skipped"
        ):
            return True
    return False


def snapshot(root, b, files, automatic_tasks=()):
    data = snapshots(root, files)
    require(all(v["text"].strip() for v in data.values()), "빈 파일은 검토할 수 없습니다.")
    for t in automatic_tasks:
        # Check the bytes actually sent, even if the file changed after ready().
        require(
            version({p: data[p] for p in records.paths(t)}) == records.latest(b, t)["version"],
            "최종 파일이 변경되었습니다. 자동 리뷰를 보류합니다.",
        )
    return data


def request_fix(root, b, task, fix):
    require(isinstance(fix, dict) and type(fix.get("index")) is int, "수정할 지적을 선택하세요.")
    row = next(
        (
            r
            for r in b["runs"]
            if r["id"] == fix.get("id") and r["role"] == "review" and r["state"] == "done"
        ),
        None,
    )
    require(
        row and version(snapshots(root, row["files"])) == row["version"],
        "파일이 바뀌었습니다. 최신 버전을 리뷰하세요.",
    )
    require(
        not any(
            r["role"] == "review" and r["version"] == row["version"] and identity(r) == identity(row)
            for r in b["runs"][b["runs"].index(row) + 1 :]
        ),
        "더 최근 리뷰의 지적을 확인하세요.",
    )
    report = records.get_report(root, row)
    agents.validate(report, True)
    index = fix["index"]
    require(0 <= index < len(report["findings"]), "리뷰 지적 번호를 확인하세요.")
    finding = report["findings"][index]
    require(
        task["role"] == "implementation"
        and finding["file"] in records.paths(task)
        and row.get("feature") in (None, task["feature"])
        and (not row.get("review_tasks") or task["id"] in row["review_tasks"]),
        "담당 모듈을 확인하세요.",
    )
    return (
        f"{row['id']}의 지적을 검토하고 허용된 범위만 수정하세요. 생성 영역은 직접 변경하지 마세요.\n"
        f"{finding['file']}:{finding['line']} · {finding['issue'][:800]}\n수정 제안 · {finding['recommendation'][:800]}"
    )
