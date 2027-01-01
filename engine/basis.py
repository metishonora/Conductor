"""Bind a ticket to an immutable subset of a specification. No model-selected file access."""

from __future__ import annotations

from . import areas, records, requirements, study
from .common import encode, require, tag


def select(data, module, focus=()):
    """Expand only named dependencies. A second ticket in a module may have a narrower scope."""
    owner = next((m for m in data["modules"] if m["name"] == module), None)
    require(owner, "분석에 있는 모듈만 선택하세요.")
    require(
        isinstance(focus, (list, tuple))
        and all(isinstance(k, str) for k in focus)
        and len(set(focus)) == len(focus)
        and set(focus) <= set(owner["requirements"]),
        "이 모듈에 속한 요구사항을 중복 없이 선택하세요.",
    )
    table = {r["id"]: r for r in data["requirements"]}
    selected = set(focus or owner["requirements"]) | set(data["common"]) | set(owner["role"])
    if focus:
        tokens = set(
            requirements.TOKEN.findall(" ".join(" ".join(table[key]["texts"]) for key in selected))
        )
        for key in owner["input"] + owner["output"]:
            if table[key]["signal"] in tokens:
                selected.add(key)
    for key in owner["dependencies"]:
        if any(x["consumer"] == module and x["input"] in selected for x in table[key]["via"]):
            selected.add(key)
    questions = [
        q
        for q in data["questions"]
        if module in q["modules"] and selected.intersection(q["requirements"])
    ]
    retired = [
        r["id"]
        for r in data["changes"]
        if r["kind"] in ("struck", "deleted") and module in r["modules"] and not focus
    ]
    return {
        "study": data["id"],
        "version": data["to"],
        "focus": sorted(focus),
        "requirements": [key for key in table if key in selected],
        "questions": [q["id"] for q in questions],
        "required": [q["id"] for q in questions if q["required"]],
        "retired": retired,
    }


def applies(decision, task):
    link = decision.get("link")
    if not link:
        return task["id"] in decision["tasks"]
    ref = task.get("basis", {})
    return (
        link["study"] == ref.get("study")
        and task["module"] in link["modules"]
        and link["question"] in ref["questions"]
        and bool(set(link["requirements"]).intersection(ref["requirements"]))
    )


def pending(ds, task):
    required = task.get("basis", {}).get("required", [])
    if not required:
        return []
    answered = {d["link"]["question"] for d in records.current_decisions(ds, task) if d.get("link")}
    return [key for key in required if key not in answered]


def stale(root, b, task):
    ref = task.get("basis")
    if not ref:
        return False
    row = study.find(b, key=ref["study"], area=areas.of_task(b, task))
    return not row or not study.current(root, b, row, own=True)


def link(sid, question):
    return {
        "study": sid,
        "question": question["id"],
        "modules": question["modules"],
        "requirements": question["requirements"],
    }


def verify(data, tasks, ds):
    """Validate persisted links before filtering. A missing target cannot silently reduce impact."""
    for task in tasks:
        ref = task.get("basis")
        if ref and ref["study"] == data["id"]:
            require(
                ref == select(data, task["module"], ref["focus"]), "작업의 사양 연결이 변경되었습니다."
            )
    questions = {q["id"]: q for q in data["questions"]}
    for d in ds:
        saved = d.get("link")
        if saved and saved["study"] == data["id"]:
            q = questions.get(saved["question"])
            require(
                q and saved == link(data["id"], q), "결정의 모듈 또는 요구사항 연결이 변경되었습니다."
            )


def assert_ready(root, b, ds, task):
    ref = task.get("basis")
    if not ref:
        return None
    data = study.load(root, b, ref["study"], area=areas.of_task(b, task), verify=True)
    verify(data, [task], ds)
    require(not pending(ds, task), "필수 사양 질의에 대한 답변을 먼저 확정하세요.")
    return data


def question_display(data, key):
    question = next((q for q in data["questions"] if q["id"] == key), None)
    require(question, "분석과 필수 질의 연결을 확인하세요.")
    links = set(question["requirements"])
    pages = sorted(
        {e["page"] for row in data["requirements"] if row["id"] in links for e in row["evidence"]}
    )
    refs = ", ".join(str(p) for p in pages)
    scope = ", ".join(question["modules"])
    title = question["question"]
    for module in question["modules"]:
        title = title.removeprefix(module + " · ")
    return f"{key} · {title}", f"{data['title']} v{data['to']} · {refs}쪽 · 답변 대상 {scope}"


def packet(data, task, ds):
    """Carry cited facts only. History of superseded answers and whole documents stays on disk."""
    ref = task["basis"]
    module = task["module"]
    common, own, dependencies = [], [], []
    selected = set(ref["requirements"])
    for item in data["requirements"]:
        if item["id"] not in selected:
            continue
        entry = {
            k: item[k]
            for k in ("id", "module", "kind", "signal", "texts", "summary", "evidence", "change")
        }
        if item["module"] == requirements.COMMON:
            common.append(entry)
        elif item["module"] == module:
            own.append(entry)
        else:
            dependencies.append(entry)
    interfaces = [i for i in data["interfaces"] if i["consumer"] == module and i["input"] in selected]
    questions = {q["id"]: q for q in data["questions"] if q["id"] in ref["questions"]}
    answers = {
        d["link"]["question"]: d["id"] for d in records.current_decisions(ds, task) if d.get("link")
    }
    result = {
        "id": data["id"],
        "title": data["title"],
        "version": data["to"],
        "common": common,
        "requirements": own,
        "dependencies": dependencies,
        "interfaces": interfaces,
        "retired": [
            {"id": c["id"], "kind": c["kind"], "before": c["before"]}
            for c in data["changes"]
            if c["id"] in ref["retired"]
        ],
        "questions": [
            {
                **{k: q[k] for k in ("id", "question", "required")},
                "requirements": [key for key in q["requirements"] if key in selected],
                "decision": answers.get(q["id"]),
            }
            for q in questions.values()
        ],
    }
    require(
        len(encode(result).encode()) <= 256 * 1024,
        "모듈 사양이 256 KiB를 넘습니다. 요구사항을 나눠 배정하세요.",
    )
    return result


def check_board(b, ds):
    """Check references without requiring historical sources to stay on disk."""
    studies = {v["id"]: v for v in b.get("studies", [])}
    tasks = {t["id"]: t for t in b["tasks"]}
    for task in tasks.values():
        if "basis" not in task:
            continue
        ref = task["basis"]
        require(
            isinstance(ref, dict)
            and set(ref)
            == {"study", "version", "focus", "requirements", "questions", "required", "retired"}
            and ref["study"] in studies,
            "작업의 분석 번호를 확인하세요.",
        )
        row = studies[ref["study"]]
        feature = next(f for f in b["features"] if f["id"] == task["feature"])
        require(
            task["role"] == "implementation"
            and not task["question"]
            and row["area"] == feature.get("area")
            and row["to"] == ref["version"] == feature.get("release"),
            "작업과 분석의 코디네이터·버전이 다릅니다.",
        )
        for key in ("focus", "requirements", "questions", "required", "retired"):
            require(
                isinstance(ref[key], list)
                and all(tag(x) for x in ref[key])
                and len(ref[key]) == len(set(ref[key])),
                "사양 연결 목록을 확인하세요.",
            )
        require(
            ref["requirements"]
            and set(ref["required"]) <= set(ref["questions"])
            and set(ref["focus"]) <= set(ref["requirements"]),
            "연결된 필수 질의를 확인하세요.",
        )
    decisions = {}
    head = {}
    for d in ds:
        prior = decisions.get(d["replaces"])
        link = d.get("link")
        require(not prior or prior.get("link") == link, "다른 사양의 결정을 대체할 수 없습니다.")
        if "link" in d:
            require(
                isinstance(link, dict)
                and set(link) == {"study", "question", "modules", "requirements"}
                and link["study"] in studies
                and tag(link["question"])
                and all(
                    isinstance(link[k], list) and link[k] and all(tag(x) for x in link[k])
                    for k in ("modules", "requirements")
                ),
                "결정의 질의 연결을 확인하세요.",
            )
            key = (link["study"], link["question"])
            require(
                d["replaces"] == head.get(key) and all(applies(d, tasks[tid]) for tid in d["tasks"]),
                "결정의 적용 대상 또는 이전 결정이 다릅니다.",
            )
            head[key] = d["id"]
        decisions[d["id"]] = d
    for row in b["runs"]:
        if row.get("task") in tasks:
            task = tasks[row["task"]]
            require(row.get("basis") == task.get("basis"), "실행 당시 사양 근거를 확인하세요.")
            if task.get("basis"):
                require(
                    all(applies(decisions[key], task) for key in row["decisions"]),
                    "다른 작업의 결정이 연결됐습니다.",
                )


def display(root, b, ds, task, item, cache):
    """Project the next required question without copying the source document to the polling API."""
    if not task.get("basis"):
        return
    ref = task["basis"]
    waiting = pending(ds, task)
    item.update(pendingQuestions=waiting, sourceChanged=stale(root, b, task))
    if item["sourceChanged"]:
        item["problem"] = "사양이 바뀌었습니다. 현재 버전으로 다시 분석하세요."
    if waiting and not item["sourceChanged"]:
        if ref["study"] not in cache:
            cache[ref["study"]] = study.load(root, b, ref["study"])
        item["question"], item["source"] = question_display(cache[ref["study"]], waiting[0])
        item["answerTargets"] = [
            t["id"]
            for t in b["tasks"]
            if t.get("basis", {}).get("study") == ref["study"] and waiting[0] in t["basis"]["questions"]
        ]
