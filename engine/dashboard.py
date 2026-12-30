"""Build an offline snapshot. Never expose CLI paths, session IDs or source text."""

from __future__ import annotations

import base64
from functools import lru_cache

from . import reviews
from .agents import validate
from .common import (
    BASE,
    STAGES,
    Problem,
    atomic,
    encode,
    now,
    read_text,
    snapshots,
    version,
)
from .records import current_decisions, get_report, paths, status


@lru_cache(maxsize=2)
def resources(interactive=False):
    font = base64.b64encode((BASE / "assets/PretendardVariable.woff2").read_bytes()).decode()
    html = read_text(BASE / "assets/app.html")
    return (
        html.replace("__FONT__", font)
        .replace("__CONNECTION__", "'self'" if interactive else "'none'")
        .split("<!--CONDUCTOR_STATE-->")
    )


def page(model, interactive=False):
    head, tail = resources(interactive)
    return head + encode(model).replace("<", "\\u003c") + tail


def export(root, model):
    atomic(root / "Conductor.html", page(model))


def empty():
    return {
        "project": "Conductor",
        "mode": "unknown",
        "time": now(),
        "tasks": [],
        "decisions": [],
        "reviews": [],
        "errors": [],
        "stages": STAGES,
        "features": [],
    }


def damaged(root):
    model = empty()
    model["errors"].append("BOARD.md 또는 DECISIONS.md를 읽을 수 없습니다. 형식과 인코딩을 확인하세요.")
    export(root, model)


def public_run(root, row, model):
    result = {
        k: row.get(k)
        for k in (
            "id",
            "requested",
            "observed",
            "started",
            "ended",
            "state",
            "error",
            "role",
            "resumed",
            "verification",
            "changed",
            "decisions",
            "version",
            "feature",
            "module",
            "modules",
            "queued_at",
            "automatic",
            "review_tasks",
            "files",
            "instruction",
            "manual",
            "task",
            "ticket",
            "draft",
            "draft_from",
            "draft_incomplete",
            "stage_retained",
            "extras",
            "session_notice",
            "recovered",
        )
    }
    if row.get("stage_retained"):
        result["stage_id"] = row.get("stage_id")
    if row.get("publication"):
        result["publication"] = row["publication"]["state"]
        result["backup"] = (root / "results" / row["id"] / "before").is_dir()
    if row["state"] in ("done", "blocked"):
        try:
            report = get_report(root, row)
            validate(report, row["role"] == "review")
            result["report"] = report
        except (Problem, ValueError, TypeError, KeyError):
            result["state"] = "unreadable"
            result["verification"] = "unverified"
            model["errors"].append(row["id"] + " 결과 읽을 수 없음")
    return result


def build_model(root, b, ds):
    data = empty()
    data.update(project=b["project"], mode=b["mode"], features=b["features"], decisions=ds)
    for task in b["tasks"]:
        item = dict(task)
        item["decisions"] = [d["id"] for d in current_decisions(ds, task)]
        item["history"] = [
            public_run(root, r, data) for r in reversed(b["runs"]) if r.get("task") == task["id"]
        ]
        try:
            item["state"] = status(root, b, ds, task)
            if item["state"] in ("missing", "question"):
                item["missing"] = [
                    k for k, v in snapshots(root, paths(task), True).items() if v is None
                ]
        except Problem as e:
            item["state"] = "unreadable"
            data["errors"].append(task["id"] + " · " + str(e))
        if item["history"]:
            last = item["history"][0]
            if last["state"] == "unreadable":
                item["state"] = "unreadable"
            item["decisionChanged"] = last["decisions"] != item["decisions"]
        data["tasks"].append(item)
    seen = set()
    for row in reversed(b["runs"]):
        if row["role"] != "review":
            continue
        item = public_run(root, row, data)
        try:
            item["stale"] = version(snapshots(root, row["files"], True)) != row["version"]
        except Problem:
            item["stale"] = True
            data["errors"].append(row["id"] + " 현재 파일 읽을 수 없음")
        item["review_scope"] = reviews.scope_of(row)
        key = reviews.identity(row)
        item["current"] = not item["stale"] and key not in seen
        if not item["stale"]:
            seen.add(key)
        data["reviews"].append(item)
    return data


def render(root, b, ds):
    data = build_model(root, b, ds)
    export(root, data)
    return data
