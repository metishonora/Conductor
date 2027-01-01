"""Build an offline snapshot. Never expose CLI paths, session IDs or source text."""

from __future__ import annotations

import base64
from datetime import datetime
from functools import lru_cache

from . import links, progress, reviews, verify
from .agents import validate
from .common import (
    BASE,
    STAGES,
    Problem,
    atomic,
    encode,
    now,
    read_text,
    require,
    snapshots,
    version,
)
from .records import current_decisions, get_report, paths, status, verdict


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
        "areas": [],
        "release": "",
        "connected": [],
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
            "handoff_from",
            "checked",
            "auto",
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
            "guide",
            "recovered",
            "basis",
        )
    }
    result["verification"] = verdict(row)
    if row.get("brief"):
        result["brief"] = {k: row["brief"][k] for k in ("goal", "accept", "source", "files", "context")}
    result["events"] = progress.read(root, row)
    result["duration_ms"] = None
    if row["ended"]:
        try:
            delta = datetime.fromisoformat(row["ended"]) - datetime.fromisoformat(row["started"])
            if delta.total_seconds() >= 0:
                result["duration_ms"] = round(delta.total_seconds() * 1000)
        except (TypeError, ValueError, OverflowError):
            pass  # Older histories may lack comparable timestamps.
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


def blocker(report):
    """Prefer the actual reason over a generic state label, without inventing one."""
    for field in ("summary", "remaining"):
        text = report.get(field, "").strip()
        if text.rstrip(".") not in ("", "-", "없음", "보류", "보류됨", "차단", "차단됨", "blocked"):
            return text
    return "원인 미확인"


def build_model(root, b, ds):
    from . import basis

    data = empty()
    decisions = [
        d
        if not d.get("link")
        else {
            **d,
            "confirmed_tasks": d["tasks"],
            "tasks": [t["id"] for t in b["tasks"] if basis.applies(d, t)],
        }
        for d in ds
    ]
    data.update(project=b["project"], mode=b["mode"], features=b["features"], decisions=decisions)
    data.update(areas=b.get("areas", []), release=b.get("release", ""))
    cache = {}
    wired = None
    try:
        wired = links.load(root)
        data["connected"] = links.connected(wired)
    except Problem as e:
        data["errors"].append(str(e))
    for task in b["tasks"]:
        item = dict(task)
        item["decisions"] = [d["id"] for d in current_decisions(ds, task)]
        item["history"] = [
            public_run(root, r, data) for r in reversed(b["runs"]) if r.get("task") == task["id"]
        ]
        try:
            item["state"] = status(root, b, ds, task)
            basis.display(root, b, ds, task, item, cache)
            if item["state"] in ("missing", "question"):
                item["missing"] = [k for k, v in snapshots(root, paths(task), True).items() if v is None]
        except Problem as e:
            item["state"] = "unreadable"
            data["errors"].append(task["id"] + " · " + str(e))
        if wired is not None and task["role"] == "implementation":
            item["checks"] = verify.public(root, b, ds, task, wired)
        if item["history"]:
            last = item["history"][0]
            if item["state"] == "blocked" and last.get("report"):
                item["blocker"] = blocker(last["report"])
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


def details(data, rid):
    """Single-run projection of the same local data used by the console."""
    for task in data["tasks"]:
        for run in task["history"]:
            if run["id"] == rid:
                applied = [
                    {k: d[k] for k in ("id", "answer", "source", "replaces")}
                    for d in data["decisions"]
                    if d["id"] in run["decisions"] and task["id"] in d["tasks"]
                ]
                return {**run, "applied_decisions": applied}
    review = next((r for r in data["reviews"] if r["id"] == rid), None)
    require(review, "실행 번호를 찾을 수 없습니다. status에서 번호를 확인하세요.")
    return review


def render(root, b, ds):
    data = build_model(root, b, ds)
    export(root, data)
    return data
