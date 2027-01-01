"""One coordinator per specification document. All documents share one version."""

from __future__ import annotations

from . import guides
from .common import label, require, tag
from .planning import next_id


def book(b):
    return b.get("areas", [])


def check(b, key):
    require(key is None or any(a["id"] == key for a in book(b)), "코디네이터를 확인하세요.")
    return key


def of_feature(b, feature):
    return next((f.get("area") for f in b["features"] if f["id"] == feature), None)


def of_task(b, task):
    return of_feature(b, task["feature"])


def title(b, key):
    return next((a["title"] for a in book(b) if a["id"] == key), None)


def describe(b, key):
    """What the coordinator is responsible for, in the words of the specification."""
    name = title(b, key)
    if not name:
        return None
    release = b.get("release", "")
    return {"name": name, "spec": (name + " " + release).strip()}


def foreign(b, key):
    """Modules that already belong to another coordinator. A folder has one owner."""
    return {
        t["module"].casefold(): owner
        for t in b["tasks"]
        for owner in [of_task(b, t)]
        if owner is not None and key is not None and owner != key
    }


def own(b, key, names):
    taken = foreign(b, key)
    clash = next((n for n in names if n.casefold() in taken), None)
    require(
        clash is None, f"{clash} 모듈은 {title(b, taken.get((clash or '').casefold()))}에 속해 있습니다."
    )


def save(b, body):
    name = label(body.get("title"), "코디네이터 이름", 60)
    key = body.get("area")
    rows = b.setdefault("areas", [])
    check(b, key)
    require(
        all(a["id"] == key or a["title"].casefold() != name.casefold() for a in rows),
        "같은 이름의 코디네이터가 있습니다.",
    )
    adopt = body.get("features") or []
    free = {f["id"] for f in b["features"] if f.get("area") is None}
    require(
        isinstance(adopt, list) and all(isinstance(x, str) for x in adopt) and set(adopt) <= free,
        "옮길 작업을 확인하세요.",
    )
    if key is None:
        key = next_id("A", {a["id"].casefold() for a in rows})
        rows.append({"id": key, "title": name})
    else:
        next(a for a in rows if a["id"] == key)["title"] = name
    own(b, key, [t["module"] for t in b["tasks"] if t["feature"] in adopt])
    for f in b["features"]:
        if f["id"] in adopt:
            f["area"] = key
    return key


def remove(root, b, key):
    require(key is not None, "지울 코디네이터를 선택하세요.")
    check(b, key)
    require(
        not any(f.get("area") == key for f in b["features"]),
        "스레드가 있는 코디네이터는 지울 수 없습니다.",
    )
    require(
        not any(r["area"] == key for r in b.get("studies", [])), "분석 기록이 있는 코디네이터입니다."
    )
    require(
        not any(m.get("area") == key for m in b.get("desk", {}).get("messages", [])),
        "대화가 있는 코디네이터는 지울 수 없습니다.",
    )
    b["areas"] = [a for a in book(b) if a["id"] != key]
    guides.path(root, key).unlink(missing_ok=True)


def validate(b):
    rows = b.get("areas", [])
    require(isinstance(rows, list) and all(isinstance(a, dict) for a in rows), "코디네이터 목록 오류")
    keys = [tag(a.get("id")) for a in rows]
    require(len(keys) == len(set(keys)), "코디네이터 번호가 중복됩니다.")
    for a in rows:
        label(a.get("title"), "코디네이터 이름", 60)
    studies = b.get("studies", [])
    require(isinstance(studies, list), "분석 목록 오류")
    seen = set()
    for row in studies:
        require(isinstance(row, dict) and row.get("area") in keys, "분석의 코디네이터를 확인하세요.")
        key = tag(row.get("id"))
        require(
            key not in seen
            and isinstance(row.get("counts"), dict)
            and all(
                isinstance(row.get(k), str) and len(row[k]) == 64
                for k in ("checksum", "request", "document")
            )
            and row.get("mode") in ("local", "model")
            and all(k in row for k in ("from", "to", "created")),
            "분석 기록 형식 오류",
        )
        seen.add(key)
    require(isinstance(b.get("release", ""), str) and len(b.get("release", "")) <= 40, "사양 버전 오류")
    for f in b["features"]:
        check(b, f.get("area"))
        require(isinstance(f.get("release", ""), str), "사양 버전 오류")
