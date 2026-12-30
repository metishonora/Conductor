"""Plan proposals carry no capabilities. Registration never puts a task on the queue."""

from __future__ import annotations

import os
import re
from pathlib import Path

from . import records, tickets
from .common import Problem, label, relative, require, tag

TASK_FIELDS = {"module", "role", "stage", "goal", "accept", "source", "files", "context", "question"}
CONTRACT = {
    "title": "기능 이름",
    "tasks": [
        {
            "module": "모듈명",
            "goal": "목표",
            "accept": "완료 조건",
            "source": "근거",
            "files": ["모듈 내 대상 파일"],
            "context": [],
            "question": "확정할 질문 또는 빈 문자열",
            "role": "analysis | implementation | summary",
            "stage": 5,
        }
    ],
}
EXTENSIONS = {
    ".c",
    ".h",
    ".cpp",
    ".hpp",
    ".arxml",
    ".toml",
    ".puml",
    ".plantuml",
    ".yaml",
    ".yml",
    ".md",
    ".txt",
    ".json",
    ".xml",
    ".csv",
    ".py",
    ".cmm",
    ".ini",
    ".s",
    ".inc",
}


def schema():
    def obj(fields):
        return {
            "type": "object",
            "properties": fields,
            "required": list(fields),
            "additionalProperties": False,
        }

    fields = {k: {"type": "string"} for k in ("module", "goal", "accept", "source", "question")}
    fields.update(role={"type": "string", "enum": list(records.WORK_ROLES)}, stage={"type": "integer"})
    for k in ("files", "context"):
        fields[k] = {"type": "array", "items": {"type": "string"}}
    return {
        "anyOf": [
            {"type": "null"},
            obj({"title": {"type": "string"}, "tasks": {"type": "array", "items": obj(fields)}}),
        ]
    }


def scope(b, ids):
    if not ids:
        return None
    modules = {t["module"] for t in b["tasks"] if t["id"] in ids}
    require(modules, "지정한 모듈을 확인하세요.")
    return modules


def catalog(root, allowed=None, foreign=()):
    """Bounded, filename-only inventory. Do not follow hidden, linked or external paths."""
    work = root / "work"
    require(work.resolve() == work and work.is_dir(), "작업 폴더를 확인하세요.")
    result = {}
    remaining = 300
    scanned = 0
    truncated = False
    for folder in sorted(work.iterdir(), key=lambda p: p.name.casefold()):
        if folder.name.casefold() in foreign or (allowed is not None and folder.name not in allowed):
            continue
        try:
            tag(folder.name)
            if not folder.is_dir() or folder.is_symlink() or folder.resolve() != folder:
                continue
        except (Problem, OSError, RuntimeError):
            continue
        if len(result) >= 60 or remaining <= 0 or scanned >= 2500:
            truncated = True
            break
        files = result[folder.name] = []
        for current, dirs, names in os.walk(folder):
            base = Path(current)
            dirs[:] = sorted(
                d
                for d in dirs
                if not d.startswith(".")
                and d not in ("node_modules", "__pycache__")
                and not (base / d).is_symlink()
                and (base / d).resolve() == base / d
                and len((base / d).relative_to(folder).parts) <= 8
            )
            scanned += 1 + len(names)
            for name in sorted(names):
                path = base / name
                if remaining <= 0:
                    break
                if path.suffix.casefold() not in EXTENSIONS:
                    continue
                try:
                    value = relative(path.relative_to(folder).as_posix())
                    if (
                        path.is_symlink()
                        or not path.is_file()
                        or path.resolve() != path
                        or path.stat().st_nlink != 1
                    ):
                        continue
                except (Problem, OSError, RuntimeError):
                    continue
                files.append(value)
                remaining -= 1
            if remaining <= 0 or scanned >= 2500:
                truncated = True
                break
    return {"modules": result, "truncated": truncated}


def proposal_path(value, module, catalog):
    """Repair model formatting only when the catalog confirms the target."""
    label(value, "파일명", 300)
    path = value.replace("\\", "/")
    if path.startswith("./"):
        path = path[2:]
    try:
        relative(path)
    except Problem:
        raise Problem("제안에 잘못된 파일 경로가 있어요. 모듈별 파일 목록에서 다시 선택해 달라고 요청하세요.") from None

    names = catalog.get("modules", {}).get(module, [])
    candidates = [path]
    for prefix in (module + "/", "work/" + module + "/"):
        if path.startswith(prefix):
            candidates.append(path[len(prefix):])
    matches = [item for item in candidates if item in names]
    if len(matches) == 1:
        return matches[0]
    require(not matches, "같은 이름의 파일이 여러 위치에 있어요. 모듈 내 상대 경로를 지정하세요.")
    # Explicitly requested new files still use the strict, module-relative syntax.
    require(path == value and len(candidates) == 1, "파일 목록과 일치하지 않아요. 모듈 내 상대 경로를 지정하세요.")
    return value


def validate(plan, allowed=None, *, catalog=None):
    require(
        isinstance(plan, dict)
        and set(plan) == {"title", "tasks"}
        and isinstance(plan["tasks"], list)
        and 1 <= len(plan["tasks"]) <= 20,
        "기능 이름과 1~20개 작업을 입력하세요.",
    )
    tasks = []
    for raw in plan["tasks"]:
        require(
            isinstance(raw, dict) and set(raw) <= TASK_FIELDS,
            "작업 형식을 확인하세요. 번호는 등록할 때 부여됩니다.",
        )
        if catalog is not None:
            raw = dict(raw)
            module = tag(raw.get("module"))
            for key in ("files", "context"):
                if isinstance(raw.get(key), list):
                    raw[key] = [proposal_path(p, module, catalog) for p in raw[key]]
        task = records.normalize(dict(raw, id="T00"), "F00")
        require(
            allowed is None or task["module"] in allowed,
            "선택한 대화 범위의 모듈만 등록할 수 있습니다.",
        )
        require(
            len(task["files"]) + len(task["context"]) <= 50, "작업당 파일은 50개 이하로 나눠 주세요."
        )
        tasks.append({k: v for k, v in task.items() if k in TASK_FIELDS})
    return {"title": label(plan["title"], "기능 이름", 150), "tasks": tasks}


def next_id(prefix, existing):
    n = 1
    while f"{prefix}{n:02d}".casefold() in existing:
        n += 1
    key = f"{prefix}{n:02d}"
    existing.add(key.casefold())
    return key


def message(b, key):
    row = next((m for m in tickets.book(b)["messages"] if m["id"] == key), None)
    require(
        row
        and row["role"] == "coordinator"
        and row["state"] == "done"
        and (row.get("proposal") or {}).get("action") == "plan",
        "작업 제안을 확인하세요.",
    )
    require(not row.get("resolution"), "이미 처리한 제안입니다. 작업 현황을 확인하세요.")
    return row


def commit(root, b, body):
    parent = body.get("proposal")
    msg = message(b, parent) if parent is not None else None
    require(body.get("confirmed") is True, "작업 내용을 확인한 뒤 등록하세요.")
    if body["action"] == "discardPlan":
        require(msg, "버릴 제안을 선택하세요.")
        msg["resolution"] = {"state": "discarded"}
        return None, []
    plan = validate(body.get("plan"), scope(b, msg["tasks"]) if msg else None)
    from . import areas

    area = areas.check(b, msg.get("area") if msg else body.get("area"))
    areas.own(b, area, [t["module"] for t in plan["tasks"]])
    feature = next_id("F", {f["id"].casefold() for f in b["features"]})
    existing = {t["id"].casefold() for t in b["tasks"]}
    for task in plan["tasks"]:
        task["id"] = next_id("T", existing)
    records.add_plan(root, b, dict(plan, id=feature))
    b["features"][-1]["requires_files"] = True
    if area is not None:
        b["features"][-1]["area"] = area
    ids = [t["id"] for t in plan["tasks"]]
    if msg:
        msg["resolution"] = {"state": "registered", "feature": feature, "tasks": ids}
    return feature, ids


def intent(text):
    return bool(
        re.search(
            r"새\s*(작업|기능|티켓|모듈)|(?:작업|티켓|기능|계획)(?:을|를|으로)?\s*(?:등록|추가|만들|만드|생성|나눠|나누|분할|쪼개|짜)|(?:등록|추가|생성|계획)(?:해|하자|하겠|하고|해줘)|(?:티켓|작업)으로|\b(?:plan|create|register)\b",
            text,
            re.IGNORECASE,
        )
    )


def split(changes, catalog):
    """Offline example: give each change to the module that its own words name."""
    groups = {}
    for item in changes:
        words = " ".join((item["heading"], item["old"], item["new"])).casefold()
        module = next((m for m in catalog if m.casefold() in words and catalog[m]), None)
        if module:
            groups.setdefault(module, []).append(item)
    if not groups:
        return None
    tasks = []
    for module, items in groups.items():
        marks = ", ".join(str(i["n"]) for i in items)
        places = ", ".join("p." + str(i["page"] or i["old_page"]) for i in items)
        tasks.append(
            {
                "module": module,
                "goal": (items[0]["heading"] or module) + " 변경 반영",
                "files": catalog[module][:1],
                "accept": "바뀐 사양 문구와 결과가 일치하는지 확인하고 근거를 적는다.",
                "source": f"변경 {marks} · {places}",
                "question": "",
            }
        )
    left = [str(i["n"]) for i in changes if all(i not in g for g in groups.values())]
    return {
        "reply": f"{len(tasks)}개 작업으로 나눴어요."
        + (f" 변경 {', '.join(left)}은 담당 모듈을 찾지 못했어요." if left else ""),
        "action": "plan",
        "tasks": [],
        "plan": {"title": "사양 변경 반영", "tasks": tasks},
    }


def suggest(packet):
    """Deterministic offline examples. Never infer a specification or a threshold."""
    text = packet["request"]
    catalog = packet.get("catalog", {}).get("modules", {})
    names = [
        m
        for m in catalog
        if re.search(r"(?<![a-z0-9_-])" + re.escape(m) + r"(?![a-z0-9_-])", text, re.IGNORECASE)
    ]
    explicit = re.search(r"(?:새\s*)?모듈\s*([a-zA-Z][\w-]*)", text, re.ASCII)
    if explicit and explicit[1] not in names:
        names.append(explicit[1])
    if not names and packet.get("scoped") and len(catalog) == 1:
        names = list(catalog)
    ask = {
        "action": "none",
        "tasks": [],
        "reply": "어느 모듈에서 무엇을 바꿀까요? 대상 파일과 완료 조건을 함께 알려주세요.",
    }
    changes = (packet.get("spec_changes") or {}).get("items", [])
    if changes and not names and re.search(r"변경", text):
        return split(changes, catalog) or ask
    if not names:
        return ask
    goal = re.sub(
        r"(?:새\s*)?(?:작업|티켓|기능|계획)(?:을|를|으로)?\s*(?:등록|추가|만들|생성|나눠|짜).*?$",
        "",
        text,
    ).strip(" ,·.?!")
    detail = goal
    for name in names:
        detail = re.sub(re.escape(name) + r"(?:와|과|에서|에|의)?", "", detail, flags=re.IGNORECASE)
    if len(detail.strip(" ,·.?!")) < 2:
        return ask
    tasks = []
    for module in names:
        files = catalog.get(module, [])
        selected = [f for f in files if f.casefold() in text.casefold()]
        if not selected and len(names) == 1:
            selected = re.findall(
                r"[A-Za-z0-9_/-]+\.(?:c|h|cpp|arxml|toml|puml|yaml|yml|md|txt)(?![A-Za-z0-9_])",
                text,
                re.IGNORECASE,
            )
        if not selected:
            selected = [f for f in files if f.casefold() == module.casefold() + ".c"] or (
                files if len(files) == 1 else []
            )
        if not selected:
            return dict(ask, reply=module + "에서 사용할 파일 이름과 완료 조건을 알려주세요.")
        question = (
            "확정되지 않은 조건의 기준값은 무엇인가요?"
            if re.search(r"미정|불명확|확인 필요|미확정", text)
            else ""
        )
        tasks.append(
            {
                "module": module,
                "goal": goal,
                "files": selected,
                "accept": "요청한 동작과 변경 근거를 확인하고 검증 결과와 미확인 항목을 구분한다.",
                "source": "사용자 요청 · 코디네이터 대화",
                "question": question,
            }
        )
    return {
        "reply": f"{len(tasks)}개 작업으로 나눴어요. 목표와 완료 조건을 확인하세요.",
        "action": "plan",
        "tasks": [],
        "plan": {"title": goal[:150], "tasks": tasks},
    }
