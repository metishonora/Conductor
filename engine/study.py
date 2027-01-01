"""Versioned, content-addressed specification analyses kept in the local workspace."""

from __future__ import annotations

import html
import re
import shutil

from . import analyst, areas, guides, links, pdf, records, requirements, specs
from .common import (
    BASE,
    Problem,
    atomic,
    decode,
    digest,
    encode,
    label,
    lock,
    now,
    read_text,
    require,
    tag,
)
from .settings import Settings

FORMAT = 1


def source(root, board, area, *, version=None, fresh=False):
    title = areas.title(board, area)
    version = version or board.get("release", "")
    require(
        title and re.fullmatch(r"\d+(?:\.\d+)+", version), "코디네이터와 숫자 사양 버전을 확인하세요."
    )
    current, previous, found = specs.pair(root, title, version)
    require(current, f"{links.example(root, title, version)} 자리에 사양이나 판독본을 넣으세요.")
    files = [found.get(previous), current]
    doc = {
        "area": area,
        "title": title,
        "from": previous,
        "to": version,
        "sources": [
            {
                "name": specs.called(file, v),
                "type": file.suffix.lower()[1:],
                "sha256": specs.fingerprint(file, fresh=fresh),
            }
            if file
            else None
            for file, v in zip(files, (previous, version))
        ],
    }
    # A corrected text file can be selected over a PDF. Replacing the underlying
    # PDF must still invalidate the earlier reading.
    for file, meta in zip(files, doc["sources"]):
        if file and file.suffix.lower() != ".pdf":
            twin = file.with_suffix(".pdf")
            if twin.is_file():
                meta["pdfSha256"] = specs.fingerprint(twin, fresh=fresh)
    return doc, {
        "old": files[0],
        "new": files[1],
        "id": digest(doc),
        "cache": specs.folder(root) / ".cache",
    }


def current(root, board, row, *, own=False, fresh=False):
    """Whether the analysis matches the files of the project's version, or of its own version.

    A thread keeps the version that it was made for, so a newer release does not make it wrong.
    """
    version = row["to"] if own else None
    try:
        return source(root, board, row["area"], version=version, fresh=fresh)[1]["id"] == row["document"]
    except (Problem, OSError):
        return False


def find(board, *, key=None, area=None):
    if key is not None:
        tag(key)
    return next(
        (
            v
            for v in reversed(board.get("studies", []))
            if (key is None or key == v["id"]) and (not area or area == v["area"])
        ),
        None,
    )


def location(root, key, ext=".json"):
    file = root / "studies" / (tag(key) + ext)
    require(file.resolve() == file and not file.is_symlink(), "사양 분석 보관 경로를 확인하세요.")
    return file


def load(root, board, key, *, area=None, verify=False):
    row = find(board, key=key, area=area)
    require(row, "분석 번호와 코디네이터를 확인하세요.")
    if verify:
        require(
            current(root, board, row, own=True, fresh=True),
            "분석 이후 사양 또는 버전이 바뀌었습니다. 다시 분석하세요.",
        )
    file = location(root, key)
    require(file.is_file() and file.stat().st_size <= 32 * 1024 * 1024, "저장된 사양 분석을 확인하세요.")
    data = decode(read_text(file))
    require(
        isinstance(data, dict)
        and data.get("id") == key
        and digest(data) == row["checksum"]
        and data["area"] == row["area"]
        and data["document"] == row["document"],
        "분석 기록이 변경되었습니다. 원본과 대조하세요.",
    )
    return data


def status(root, board):
    result = {}
    for row in reversed(board.get("studies", [])):
        if row["area"] not in result:
            result[row["area"]] = {
                **{k: row[k] for k in ("id", "from", "to", "counts", "mode", "created")},
                "stale": not current(root, board, row),
            }
    return result


def sample(root):
    records.init(root, "Beacon", "demo")
    shutil.copytree(BASE / "examples/study/text", root / "specs", dirs_exist_ok=True)
    with records.transaction(root) as (board, _):
        board["release"] = "2.0"
        area = areas.save(board, {"title": "Beacon"})
        records.save(root, board)
    return area


def choose(root, area=None, register=None):
    with records.transaction(root) as (board, _):
        if register:
            title, version = register
            require(
                re.fullmatch(r"\d+(?:\.\d+)+", label(version, "버전", 40)),
                "숫자 사양 버전을 입력하세요.",
            )
            require(
                not board.get("release") or board["release"] == version,
                "작업 공간 버전이 다릅니다. 화면에서 공통 버전을 먼저 선택하세요.",
            )
            area = next((a["id"] for a in areas.book(board) if a["title"] == title), None)
            area = area or areas.save(board, {"title": title})
            board["release"] = version
            source(root, board, area)
            records.save(root, board)
        if not area and len(areas.book(board)) == 1:
            area = areas.book(board)[0]["id"]
        require(area, "분석할 코디네이터 번호를 --area로 지정하세요.")
        return areas.check(board, area)


def run(root, area, *, live=False, options=None):
    """Release the board lock during PDF rendering or model inference. Never retry a paid call."""
    with lock(root / ".locks" / ("study-" + tag(area) + ".lock"), wait=False) as acquired:
        require(acquired, "이 사양을 이미 분석하고 있습니다.")
        with records.transaction(root) as (board, _):
            doc, place = source(root, board, area, fresh=True)
            config = Settings(root)
            require(
                live or not options, "모델 설정을 사용하려면 승인된 작업 공간에서 --live를 지정하세요."
            )
            profile = guide = None
            if live:
                require(board["mode"] == "cli", "모의 작업 공간에서는 모델을 호출하지 않습니다.")
                profile = config.resolve("analysis", overrides=options)
                config.preflight(board["mode"], True, profile)
                guide = guides.compose(root, "analysis", area)
            tool = config.pdf if board["mode"] == "cli" else None
            request = digest([FORMAT, specs.FORMAT, doc, profile, guide, tool])
            saved = next(
                (r for r in reversed(board.get("studies", [])) if r["request"] == request), None
            )
            if saved:
                data = load(root, board, saved["id"], area=area)
                if find(board, area=area) != saved:
                    board["studies"].remove(saved)
                    board["studies"].append(saved)
                    records.save(root, board)
                return data
        reader = pdf.Reader()
        while True:
            raw, reading, progress = specs.read_pair(place, tool, reader)
            if not progress:
                break
        versions = [doc["from"], doc["to"]]
        model = observed = None
        if profile:
            assert_ready(root, place, area, profile, guide, options)
            model, observed = analyst.analyze(config, profile, raw, versions, guide)
        result = requirements.compile_study(raw, versions, reading, model)
        body = {
            **doc,
            "format": FORMAT,
            "document": place["id"],
            "mode": "model" if profile else "local",
            "requested": profile,
            "observed": observed,
            "request": request,
            **result,
        }
        key = "S" + digest(body)[:20]
        data = {"id": key, **body}
        content = encode(data) + "\n"
        require(len(content.encode()) <= 32 * 1024 * 1024, "분석 자료가 너무 큽니다. 문서를 나누세요.")
        row = {k: data[k] for k in ("id", "area", "from", "to", "mode", "document", "request")}
        row.update(
            created=now(),
            checksum=digest(data),
            counts={k: len(data[k]) for k in ("modules", "requirements", "questions", "changes")},
        )
        with records.transaction(root) as (board, _):
            require(
                current(root, board, row, fresh=True), "분석 중 사양이 바뀌었습니다. 다시 분석하세요."
            )
            if profile:
                guard_profile(root, board, area, profile, guide, options)
            atomic(location(root, key), content)
            atomic(location(root, key, ".md"), markdown(data))
            board.setdefault("studies", []).append(row)
            records.save(root, board)
        return data


def guard_profile(root, board, area, profile, guide, options):
    config = Settings(root)
    config.preflight(board["mode"], True, profile)
    require(
        config.resolve("analysis", overrides=options) == profile
        and guides.compose(root, "analysis", area) == guide,
        "사양 분석 중 설정이나 지침이 달라졌습니다.",
    )


def assert_ready(root, place, area, profile, guide, options):
    with records.transaction(root) as (board, _):
        require(
            source(root, board, area, fresh=True)[1]["id"] == place["id"],
            "판독 중 사양이 바뀌었습니다. 다시 분석하세요.",
        )
        guard_profile(root, board, area, profile, guide, options)


def cite(ref):
    return f"v{ref['version']} · {ref['page']}쪽" + (f" {ref['line']}행" if ref["line"] else "")


def safe(text):
    return re.sub(r"([\\*_\[\]`~|])", r"\\\1", html.escape(str(text).replace("\n", " "))).strip()


def markdown(data, *, selected=None):
    selected = set(selected) if selected is not None else None
    table = {r["id"]: r for r in data["requirements"]}
    source_text = " → ".join(safe(f["name"]) for f in data["sources"] if f)
    lines = [f"# {safe(data['title'])} · 사양 분석", "", source_text + " · " + data["id"], ""]
    previous = data["from"]
    if not previous:
        lines += ["**비교 불가** · 이전 버전이 없습니다.", ""]
    if data["requested"]:
        lines += [
            f"분석 모델 {safe(data['requested']['model'])} · {safe(data['requested']['effort'])}",
            "",
        ]
    else:
        lines += ["로컬 판독 · 모델 호출 없음", ""]
    lines += ["## 담당자 질의", ""]
    for q in data["questions"]:
        if selected is not None and q["id"] not in selected:
            continue
        scope = ", ".join(q["modules"]) or "영향 미확인"
        kind = "필수" if q["required"] else "참고"
        lines += [
            f"### {q['id']} · {kind} · {scope}",
            "",
            safe(q["question"]),
            "",
            safe(q["reason"]),
            "",
        ]
        for key in q["requirements"]:
            for ref in table[key]["evidence"]:
                lines.append(f"- {key} · {cite(ref)} · {safe(ref['quote']) or '그림 확인'}")
        lines.append("")
    if selected is not None:
        require(selected and selected <= {q["id"] for q in data["questions"]}, "질의 번호를 확인하세요.")
        return "\n".join(lines)
    if not data["questions"]:
        lines += ["추출된 질의 없음", ""]
    if not data["modules"]:
        lines += ["**영향 미확인** · 모듈을 식별하지 못했습니다.", ""]
    lines += ["## 판독 범위", ""]
    for i, file in enumerate(data["sources"]):
        if not file:
            continue
        lines.append(f"- {safe(file['name'])} · {data['pages'][i]}쪽")
        for field, title in (("blank", "빈 쪽 또는 판독 불가"), ("unsure", "위치·취소선 확인 필요")):
            if data[field][i]:
                lines.append(f"- {title} · " + ", ".join(map(str, data[field][i])))
    if data["drawings"]["unchecked"]:
        lines.append(
            "- 그림 비교 미실시 · 현재 " + ", ".join(map(str, data["drawings"]["unchecked"])) + "쪽"
        )
    if data["ambiguousSignals"]:
        lines.append("- 영향 미확인 · " + ", ".join(data["ambiguousSignals"]))
    lines += ["", "## 공통 규칙", ""]
    for key in data["common"]:
        lines += fact_lines(table[key])
    for module in data["modules"]:
        lines += ["", "## " + module["name"], ""]
        missing = [requirements.KINDS[k] for k in ("role", "input", "output", "state") if not module[k]]
        if missing:
            lines += ["미확인 · " + ", ".join(missing), ""]
        for key in module["requirements"]:
            lines += fact_lines(table[key])
        if module["dependencies"]:
            lines += ["", "연관 요구사항 · " + ", ".join(module["dependencies"])]
    lines += ["", "## 인터페이스", ""]
    for link in data["interfaces"]:
        lines.append(
            f"- {link['producer']} → {link['consumer']} · {safe(link['signal'])} · "
            f"{link['output']} → {link['input']}"
        )
    if not data["interfaces"]:
        lines.append("확인된 연결 없음")
    if previous:
        lines += ["", "## 변경점", ""]
        for item in data["changes"]:
            lines.append(
                f"- {requirements.CHANGE[item['kind']]} · {item['id']} · "
                + (", ".join(item["modules"]) or "영향 미확인")
            )
            for ref in item["before"] + item["after"]:
                lines.append(f"  - {cite(ref)} · {safe(ref['quote']) or '그림 확인'}")
        if not data["changes"]:
            lines.append("확인된 변경 없음")
    if any(data["unassigned"]):
        lines += ["", "## 분류하지 못한 원문", ""]
        for group in data["unassigned"]:
            lines.extend(f"- {cite(r)} · {safe(r['quote'])}" for r in group)
    return "\n".join(lines).rstrip() + "\n"


def fact_lines(item):
    text = " / ".join(safe(t) for t in item["texts"])
    refs = ", ".join(cite(r) for r in item["evidence"])
    result = [f"- {requirements.KINDS[item['kind']]} · {item['id']} · {text} ({refs})"]
    if item["summary"]:
        result.append("  - 해석 · " + safe(item["summary"]))
    return result


def inspect(root, body):
    """Local-only API. Inference is an explicit --live CLI operation, never a polling side effect."""
    require(
        isinstance(body, dict) and set(body) <= {"area", "op", "id", "questions"},
        "사양 분석 요청 형식 오류",
    )
    area = tag(body.get("area"))
    op = body.get("op")
    if op == "read":
        require(set(body) == {"area", "op"}, "분석 항목을 확인하세요.")
        return run(root, area)
    require(op in ("get", "questions"), "사양 분석 동작을 확인하세요.")
    with records.transaction(root) as (board, _):
        areas.check(board, area)
        row = find(board, key=body.get("id"), area=area)
        require(row, "먼저 사양을 분석하세요.")
        data = load(root, board, row["id"], area=area)
        stale = not current(root, board, row)
    if op == "questions":
        require(not stale, "사양이 변경되었습니다. 현재 분석에서 질의를 선택하세요.")
        selected = body.get("questions")
        require(
            isinstance(selected, list) and all(isinstance(i, str) for i in selected),
            "질의 목록을 확인하세요.",
        )
        return {"id": data["id"], "stale": stale, "markdown": markdown(data, selected=selected)}
    return {**data, "stale": stale}


def context(root, board, area, modules=None, *, task_ids=None, decisions=()):
    """A bounded view for one coordinator. Leave historical and unrelated quotes on disk."""
    if not area:
        return None
    bindings = [
        task["basis"]
        for task in board["tasks"]
        if task_ids and task["id"] in task_ids and task.get("basis")
    ]
    pinned = {ref["study"] for ref in bindings}
    if len(pinned) > 1:
        return {"stale": True, "mixed": True}
    row = find(board, area=area, key=next(iter(pinned), None))
    if not row:
        return None
    if not current(root, board, row, own=bool(pinned)):
        return {"id": row["id"], "stale": True}
    data = load(root, board, row["id"], area=area)
    from . import basis

    basis.verify(data, board["tasks"], decisions)
    selected = set(modules) if modules is not None else {m["name"] for m in data["modules"]}
    items = [r for r in data["requirements"] if selected.intersection(r["modules"])]
    questions = [q for q in data["questions"] if selected.intersection(q["modules"])]
    if bindings:
        allowed = {key for ref in bindings for key in ref["requirements"]}
        items = [r for r in items if r["id"] in allowed]
        questions = [q for q in questions if allowed.intersection(q["requirements"])]
    answers = {
        d["link"]["question"]: {k: d[k] for k in ("id", "answer", "source")}
        for d in decisions
        if d.get("link", {}).get("study") == row["id"]
    }
    focused = {
        "id": data["id"],
        "to": data["to"],
        "from": data["from"],
        "stale": False,
        "modules": [m["name"] for m in data["modules"] if m["name"] in selected],
        "comparison": data["comparison"],
        "unassigned": len(data["unassigned"][1]),
        "requirements": [],
        "questions": [],
    }
    remaining = specs.BUDGET
    for q in questions:
        if q["id"] in answers:
            q = {**q, "decision": answers[q["id"]]}
        size = len(encode(q))
        if size <= remaining:
            focused["questions"].append(q)
            remaining -= size
    for item in items:
        ref = item["evidence"][0]
        brief = {k: item[k] for k in ("id", "module", "kind", "change", "texts", "summary")}
        brief["page"] = ref["page"]
        size = len(encode(brief))
        if size <= remaining:
            focused["requirements"].append(brief)
            remaining -= size
    focused["omitted"] = (
        len(items) + len(questions) - len(focused["requirements"]) - len(focused["questions"])
    )
    return focused


def arguments(commands):
    cli = commands.add_parser("study", help="사양 분석, 변경점 및 담당자 질의 확인")
    selection = cli.add_mutually_exclusive_group()
    selection.add_argument("--area", help="코디네이터 번호")
    selection.add_argument(
        "--register", nargs=2, metavar=("TITLE", "VERSION"), help="사양 이름과 버전 등록"
    )
    selection.add_argument("--sample", action="store_true", help="빈 모의 폴더에 합성 사양 준비")
    selection.add_argument("--show", help="기존 분석 번호")
    cli.add_argument("--model", help="승인된 사내 분석 모델 별칭")
    cli.add_argument("--effort", help="이번 분석 강도")
    cli.add_argument("--questions", nargs="+", help="선택한 질의만 인쇄")
    cli.add_argument("--json", action="store_true", help="구조화된 전체 결과")


def command(root, args, options):
    if args.show:
        require(not args.live and not options, "저장한 분석은 --live와 모델 설정 없이 열 수 있습니다.")
        with records.transaction(root) as (board, _):
            data = load(root, board, args.show)
            stale = not current(root, board, find(board, key=args.show), fresh=True)
    else:
        require(
            not args.sample or (not args.live and not options), "합성 사양은 오프라인으로만 실행합니다."
        )
        area = sample(root) if args.sample else choose(root, args.area, args.register)
        data = run(root, area, live=args.live, options=options)
        stale = False
    if args.questions:
        require(not stale and not args.json, "현재 사양의 질의만 Markdown으로 선택하세요.")
        print(markdown(data, selected=args.questions))
    elif args.json:
        print(encode({**data, "stale": stale}))
    else:
        if stale:
            print("이전 분석 · 현재 사양과 일치하지 않습니다.")
        print(markdown(data))
        print("저장 위치 · " + str(location(root, data["id"], ".md")))
    return 0


def explain(data, text, mentioned):
    if data["stale"]:
        return "사양이 바뀌었어요. 다시 분석한 뒤 확인하세요."
    names = [m for m in data["modules"] if mentioned(m)] or data["modules"]
    lines = [f"v{data['to']} · " + (f"v{data['from']} 대비" if data["from"] else "비교 불가")]
    if "질의" in text or "질문" in text:
        for q in data["questions"]:
            if set(names).intersection(q["modules"]):
                decision = q.get("decision")
                state = decision["id"] + " 확정 · " + decision["answer"] if decision else q["question"]
                lines.append(q["id"] + " · " + state)
    else:
        request = [r["id"] for r in data["requirements"] if mentioned(r["id"])]
        kinds = {"role", "input", "output", "state"} if len(names) == 1 else {"role"}
        for item in data["requirements"]:
            if request:
                if item["id"] not in request:
                    continue
            elif item["module"] not in names or (
                item["change"] in ("same", "unknown") if "변경" in text else item["kind"] not in kinds
            ):
                continue
            kind = requirements.KINDS[item["kind"]]
            if len(names) > 1 or item["module"] not in names:
                kind = f"{item['module']} · " + kind
            lines.append(
                f"{kind} · "
                + (item["summary"] or " / ".join(item["texts"]))[:160]
                + f" ({item['id']}, {item['page']}쪽)"
            )
    if len(lines) == 1:
        lines.append("해당 범위에서 확인한 항목이 없어요.")
    if len(lines) > 10 or data["omitted"]:
        lines = lines[:10] + ["일부 항목만 표시했어요. 원문과 분석 기록을 확인하세요."]
    elif data["unassigned"] and len(names) != 1:
        lines.append(f"미분류 원문 {data['unassigned']}건이 있어요.")
    return "\n".join(lines)[:1950]
