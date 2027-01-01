"""Explicit plan and answer previews, with requirement-to-output traceability."""

from __future__ import annotations

from . import areas, basis, planning, records, study, tickets
from .common import digest, label, require, snapshots, tag, version


def question(data, key):
    found = next((q for q in data["questions"] if q["id"] == key), None)
    require(found, "해당 분석의 질의 번호를 확인하세요.")
    return found


def related(ds, sid, qid):
    return [d for d in ds if d.get("link", {}).get("study") == sid and d["link"]["question"] == qid]


def target(data, task, qid):
    ref = task.get("basis", {})
    return ref.get("study") == data["id"] and qid in ref["questions"]


def document(root, b, ds, body, *, verify=True):
    key = tag(body.get("study"))
    area = tag(body["area"]) if "area" in body else None
    data = study.load(root, b, key, area=area, verify=verify)
    basis.verify(data, b["tasks"], ds)
    return data


def assignment(root, b, ds, body, *, commit=False):
    data = document(root, b, ds, body)
    choices = body.get("modules")
    require(
        isinstance(choices, list) and 1 <= len(choices) <= 20, "구현할 모듈과 대상 파일을 선택하세요."
    )
    plan = {
        "title": label(body.get("title", f"{data['title']} {data['to']} 구현"), "기능명", 150),
        "tasks": [],
    }
    refs, preview, claimed = [], [], set()
    for choice in choices:
        require(
            isinstance(choice, dict)
            and set(choice) <= {"module", "files", "context", "focus", "goal", "accept"},
            "작업 범위 형식을 확인하세요.",
        )
        module = tag(choice.get("module"))
        ref = basis.select(data, module, choice.get("focus", []))
        refs.append(ref)
        keys = set(ref["requirements"])
        facts = [r for r in data["requirements"] if r["id"] in keys]
        pages = sorted({e["page"] for r in facts for e in r["evidence"]})
        basis_text = f"{data['title']} v{data['to']} · " + ", ".join(str(p) for p in pages) + "쪽"
        plan["tasks"].append(
            {
                "module": module,
                "role": "implementation",
                "stage": 5,
                "goal": choice.get("goal", f"{module}의 배정 요구사항과 확정 결정을 구현"),
                "accept": choice.get(
                    "accept", "해당 요구사항별 변경 파일과 검증 근거, 미검증 범위를 보고"
                ),
                "source": basis_text,
                "files": choice.get("files"),
                "context": choice.get("context", []),
            }
        )
    plan = planning.validate(plan)
    if "title" not in body:
        if len(refs) == 1 and refs[0]["focus"]:
            focus = refs[0]["focus"]
            extra = f" 외 {len(focus) - 1}건" if len(focus) > 1 else ""
            plan["title"] = focus[0] + extra + " 구현"
        if any(f["title"] == plan["title"] for f in b["features"]):
            number = planning.next_id("F", {f["id"].casefold() for f in b["features"]})
            plan["title"] += " · " + number
    areas.own(b, data["area"], [t["module"] for t in plan["tasks"]])
    for spec, ref in zip(plan["tasks"], refs):
        module = spec["module"]
        require(module not in claimed, "모듈별로 하나의 작업을 선택하세요.")
        claimed.add(module)
        paths = records.paths(spec)
        folder = root / "work" / module
        require(folder.resolve() == folder, "외부 경로를 사용할 수 없습니다.")
        snap = snapshots(root, paths, True) if folder.is_dir() else {p: None for p in paths}
        task = {**spec, "id": None, "basis": ref}
        basis.packet(data, task, ds)  # Reject an oversized scope before registering any module.
        decisions = records.current_decisions(ds, task)
        preview.append(
            {
                **spec,
                "basis": ref,
                "decisions": [d["id"] for d in decisions],
                "pending": basis.pending(ds, task),
                "missing": [k for k, v in snap.items() if not v],
                "fileVersion": version(snap),
            }
        )
    output = {"study": data["id"], "title": plan["title"], "area": data["area"], "tasks": preview}
    output["stamp"] = digest([output, [t["id"] for t in b["tasks"]]])[:24]
    if not commit:
        return output
    require(
        body.get("confirmed") is True and body.get("stamp") == output["stamp"],
        "등록할 파일·요구사항·결정이 바뀌었습니다. 배정을 다시 확인하세요.",
    )
    feature, ids = planning.commit(
        root, b, {"action": "plan", "area": data["area"], "plan": plan, "confirmed": True}
    )
    for tid, ref in zip(ids, refs):
        next(t for t in b["tasks"] if t["id"] == tid)["basis"] = ref
    return {
        "message": f"{feature} · 구현 작업 {len(ids)}개를 등록했어요.",
        "feature": feature,
        "tasks": ids,
    }


def details(root, b, ds, task):
    latest = records.latest(b, task)
    return {
        "task": task["id"],
        "module": task["module"],
        "feature": task["feature"],
        "files": [task["module"] + "/" + name for name in task["files"]],
        "state": records.status(root, b, ds, task),
        "stamp": tickets.stamp(root, b, ds, task),
        "queued": [j["id"] for j in tickets.waiting(b) if j.get("task") == task["id"]],
        "latest": (
            {
                **{k: latest.get(k) for k in ("id", "state", "changed", "checked", "auto", "decisions")},
                "verification": records.verdict(latest),
            }
            if latest
            else None
        ),
    }


def impact(root, b, ds, body):
    data = document(root, b, ds, body)
    q = question(data, body.get("question"))
    history = related(ds, data["id"], q["id"])
    chosen = [t for t in b["tasks"] if target(data, t, q["id"])]
    unknown = [
        t["id"]
        for t in b["tasks"]
        if t["module"] in q["modules"] and areas.of_task(b, t) == data["area"] and not t.get("basis")
    ]
    missing = [m for m in q["modules"] if not any(t["module"] == m for t in chosen)]
    result = {
        "study": data["id"],
        "version": data["to"],
        "question": q,
        "modules": q["modules"],
        "evidence": [r for r in data["requirements"] if r["id"] in q["requirements"]],
        "tasks": [details(root, b, ds, t) for t in chosen],
        "unassigned": missing,
        "unlinked": unknown,
        "uncertain": q["uncertain"] or bool(unknown),
        "previous": history[-1] if history else None,
    }
    answer = body.get("answer")
    source = body.get("source")
    if answer is not None or source is not None:
        result.update(answer=label(answer, "답변"), source=label(source, "답변 근거"))
    result["stamp"] = digest(result)[:24]
    return result


def confirm(root, b, ds, body, *, from_card=False):
    view = impact(root, b, ds, body)
    require("answer" in view and "source" in view, "확정할 답변과 근거를 입력하세요.")
    q = view["question"]
    ids = [v["task"] for v in view["tasks"]]
    prior = view["previous"]
    require(
        body.get("replaces") == (prior["id"] if prior else None),
        "이전 결정 번호를 확인한 뒤 영향 범위를 다시 검토하세요.",
    )
    require(view["modules"], "영향 미확인 · 모듈을 확인한 뒤 다시 분석하세요.")
    if from_card:
        require(
            not view["uncertain"] and set(body["tasks"]) == set(ids),
            f"{q['id']} 영향 작업 {', '.join(ids)}을 모두 확인하세요. 불명확한 범위는 answer 명령에서 확인하세요.",
        )
    else:
        require(
            body.get("confirmed") is True and body.get("stamp") == view["stamp"],
            "답변 또는 영향 범위가 바뀌었습니다. 근거와 대상을 다시 확인하세요.",
        )
        require(
            not view["uncertain"] or body.get("acceptUnknown") is True,
            "영향 미확인 항목이 있습니다. 확인한 범위에만 적용할지 선택하세요.",
        )
    link = basis.link(view["study"], q)
    key = planning.next_id("D", {d["id"].casefold() for d in ds})
    records.decide(
        root, b, ds, key, view["answer"], view["source"], ids, body.get("replaces"), link=link
    )
    return {
        "message": f"{key} · {q['id']} 답변을 확정했어요.",
        "decision": key,
        "tasks": ids,
        "modules": q["modules"],
    }


def from_card(root, b, ds, body, selected):
    """Only an explicit question card (or its linked replacement) can resolve a question."""
    old = next((d for d in ds if d["id"] == body.get("replaces")), None)
    if old and old.get("link"):
        link = old["link"]
        ref = (link["study"], link["question"])
        require(
            body.get("study", ref[0]) == ref[0] and body.get("question", ref[1]) == ref[1],
            "대체할 질의 번호가 다릅니다.",
        )
    elif "study" in body or "question" in body:
        ref = (tag(body.get("study")), tag(body.get("question")))
        require(
            not body.get("replaces")
            and any(
                t.get("basis", {}).get("study") == ref[0] and basis.pending(ds, t)[:1] == [ref[1]]
                for t in selected
            ),
            "현재 답변이 필요한 사양 질의를 확인하세요.",
        )
    else:
        return None
    return confirm(root, b, ds, {**body, "study": ref[0], "question": ref[1]}, from_card=True)


def trace(root, b, ds, body):
    """Join only explicit relationships. A file match alone is not proof of a requirement test."""
    from . import dashboard

    data = document(root, b, ds, body, verify=False)
    key = tag(body.get("requirement"))
    item = next((r for r in data["requirements"] if r["id"] == key), None)
    change = next((c for c in data["changes"] if c["id"] == key), None)
    require(item or change, "해당 분석의 요구사항 번호를 확인하세요.")
    modules = (item or change)["modules"]
    questions = [q for q in data["questions"] if key in q["requirements"]]
    decisions = [
        d
        for d in ds
        if d.get("link", {}).get("study") == data["id"] and key in d["link"]["requirements"]
    ]
    board = dashboard.build_model(root, b, ds)
    linked = []
    unlinked = []
    for task in board["tasks"]:
        ref = task.get("basis", {})
        if not ref and task["module"] in modules and areas.of_task(b, task) == data["area"]:
            unlinked.append(task["id"])
        if ref.get("study") != data["id"] or key not in ref["requirements"] + ref["retired"]:
            continue
        runs = []
        for row in task["history"]:
            run = {
                k: row.get(k)
                for k in (
                    "id",
                    "state",
                    "changed",
                    "verification",
                    "checked",
                    "auto",
                    "decisions",
                    "error",
                    "started",
                    "ended",
                    "handoff_from",
                    "resumed",
                    "version",
                )
            }
            run["basis"] = row.get("basis")
            run["decisionChanged"] = row.get("decisions") != task["decisions"]
            run["report"] = row.get("report")
            runs.append(run)
        reviews = [
            {k: r.get(k) for k in ("id", "state", "review_scope", "files", "stale", "current", "report")}
            for r in board["reviews"]
            if task["id"] in (r.get("review_tasks") or [])
        ]
        linked.append(
            {
                "task": task["id"],
                "module": task["module"],
                "feature": task["feature"],
                "files": [task["module"] + "/" + f for f in task["files"]],
                "activeDecisions": task["decisions"],
                "state": task["state"],
                "pending": task["pendingQuestions"],
                "runs": runs,
                "reviews": reviews,
            }
        )
    missing = [m for m in modules if not any(t["module"] == m for t in linked)]
    stale = not study.current(root, b, study.find(b, key=data["id"]), own=True, fresh=True)
    return {
        "study": data["id"],
        "version": data["to"],
        "requirement": key,
        "current": item,
        "change": change,
        "questions": questions,
        "decisions": decisions,
        "tasks": linked,
        "unlinked": unlinked,
        "unassigned": missing,
        "uncertain": bool(unlinked or missing or not modules or (item or {}).get("uncertain")),
        "stale": stale,
    }


def read(root, body):
    require(isinstance(body, dict), "조회할 항목을 확인하세요.")
    op = body.get("op")
    fields = {
        "plan": {"modules", "title"},
        "impact": {"question", "answer", "source"},
        "trace": {"requirement"},
    }
    require(
        isinstance(op, str) and op in fields and set(body) <= {"op", "study", "area"} | fields[op],
        "조회 범위를 확인하세요.",
    )
    with records.transaction(root) as (b, ds):
        return {"plan": assignment, "impact": impact, "trace": trace}[op](root, b, ds, body)


def record(root, b, ds, body):
    from . import coordinator

    action = body.get("action")
    allowed = {
        "assignStudy": {"title", "modules"},
        "answerQuestion": {"question", "answer", "source", "replaces", "acceptUnknown"},
    }
    require(
        action in allowed
        and set(body) <= {"action", "nonce", "area", "study", "confirmed", "stamp"} | allowed[action],
        "저장할 범위를 확인하세요.",
    )
    if action == "assignStudy":
        answer = assignment(root, b, ds, body, commit=True)
    else:
        answer = confirm(root, b, ds, body)
    area = study.find(b, key=body["study"])["area"]
    coordinator.append(tickets.book(b), "system", answer["message"], answer["tasks"], area=area)
    return answer
