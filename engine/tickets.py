"""Small durable queue in BOARD.md. Queue claim and run reservation share one lock."""

from __future__ import annotations

from .common import digest, now, require, snapshots, tag, version
from .records import current_decisions, latest, paths, validate_review


def book(b):
    return b.setdefault("desk", {"jobs": [], "messages": [], "paused": False, "receipts": []})


def validate(b):
    if "desk" not in b:
        return
    d = b["desk"]
    require(
        isinstance(d, dict) and type(d["paused"]) is bool and isinstance(d["receipts"], list),
        "대기열 형식을 확인하세요.",
    )
    for field in ("messages", "jobs"):
        rows = d[field]
        require(
            isinstance(rows, list)
            and all(isinstance(x, dict) for x in rows)
            and len({tag(x["id"]) for x in rows}) == len(rows),
            "대기열 번호를 확인하세요.",
        )
    runs = {r["id"]: r for r in b["runs"]}
    tasks = {t["id"]: t for t in b["tasks"]}
    for j in d["jobs"]:
        require(
            j["state"] in ("queued", "linked", "cancelled", "failed", "skipped")
            and j["kind"] in ("task", "review")
            and isinstance(j["requested"], dict)
            and isinstance(j["stamp"], str),
            "잘못된 작업 대기열입니다.",
        )
        if j["kind"] == "task":
            require(j["task"] in tasks, "대기 중인 작업을 확인하세요.")
        else:
            validate_review(j, tasks)
        if j["state"] == "linked":
            require(
                j["run"] in runs and runs[j["run"]].get("ticket") == j["id"],
                "대기 번호와 실행 번호가 다릅니다.",
            )
    for message in d["messages"]:
        require(
            message["role"] in ("user", "coordinator", "system")
            and message["state"] in ("queued", "running", "done", "failed", "interrupted", "cancelled")
            and isinstance(message["text"], str)
            and set(message["tasks"]) <= tasks.keys(),
            "대화 형식을 확인하세요.",
        )


def stamp(root, b, ds, task, data=None):
    previous = latest(b, task)
    return digest(
        [
            task,
            previous and previous["id"],
            *([previous and previous["state"]] if task.get("basis") else []),
            current_decisions(ds, task),
            version(data if data is not None else snapshots(root, paths(task), True)),
        ]
    )


def waiting(b):
    return [j for j in book(b)["jobs"] if j["state"] == "queued"]


def find(b, ticket):
    job = next((j for j in book(b)["jobs"] if j["id"] == ticket), None)
    require(job, "대기 번호가 없습니다.")
    return job


def attach(b, tid, row, expected):
    if not tid:
        return
    job = find(b, tid)
    require(job["state"] == "queued" and not book(b)["paused"], "취소 또는 보류된 요청입니다.")
    require(job["stamp"] == expected, "대기 중 파일이나 결정이 바뀌었습니다. 확인 후 다시 요청하세요.")
    require(job["requested"] == row["requested"], "대기 중 모델 설정이 바뀌었습니다. 다시 요청하세요.")
    require(
        job.get("task") == row.get("task")
        and job.get("files") == row.get("files")
        and job["feature"] == row["feature"]
        and job["modules"] == row["modules"]
        and job.get("automatic") == row.get("automatic")
        and job.get("review_scope", row.get("review_scope")) == row.get("review_scope")
        and (not job.get("review_scope") or job.get("review_tasks") == row.get("review_tasks")),
        "대상 작업이 바뀌었습니다.",
    )
    row["ticket"] = tid
    row["queued_at"] = job["time"]
    job.update(state="linked", run=row["id"])


def add(b, kind, profile, expected, **values):
    desk = book(b)
    job = {
        "id": f"Q{len(desk['jobs']) + 1:04d}",
        "state": "queued",
        "kind": kind,
        "requested": profile,
        "stamp": expected,
        "time": now(),
        **values,
    }
    desk["jobs"].append(job)
    return job
