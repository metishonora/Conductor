"""CLI for local assignment, one-time confirmations, and evidence review."""

from __future__ import annotations

import sys

from . import links, records, requirements, study, traceability
from .common import atomic, encode, relative, require, tag


def arguments(commands):
    assign = commands.add_parser("assign", help="선택한 모듈의 분석 결과를 구현 작업에 연결")
    assign.add_argument("--sample", action="store_true", help="새 모의 폴더에 Beacon 모듈 5개 등록")
    assign.add_argument(
        "--file", action="append", default=[], metavar="MODULE/FILE", help="수정할 파일. 여러 번 가능"
    )
    assign.add_argument(
        "--context", action="append", default=[], metavar="MODULE/FILE", help="읽기 전용 파일"
    )
    assign.add_argument(
        "--focus", action="append", default=[], metavar="MODULE/REQ", help="범위를 좁힐 요구사항"
    )
    assign.add_argument("--title", help="기능 이름")
    answer = commands.add_parser("answer", help="사양 질의의 영향과 근거 확인 후 확정")
    answer.add_argument("question")
    answer.add_argument("--answer", help="확인한 답변. 생략하면 대화형 입력")
    answer.add_argument("--source", help="확정 근거")
    answer.add_argument("--replaces", help="변경할 이전 결정 번호")
    answer.add_argument(
        "--accept-unknown", action="store_true", help="영향 미확인 항목을 남겨두고 확인 범위만 적용"
    )
    trace = commands.add_parser("trace", help="요구사항별 원문, 질의, 결정, 작업과 실행 근거")
    trace.add_argument("requirement")
    for cmd in (assign, answer, trace):
        cmd.add_argument("--study", help="분석 번호. 생략하면 해당 코디네이터의 최근 분석")
        cmd.add_argument("--area", help="코디네이터 번호")
        cmd.add_argument("--json", action="store_true", help="전체 결과 JSON. 대화형 입력 생략")
    for cmd in (assign, answer):
        cmd.add_argument("--confirm", metavar="STAMP", help="앞서 확인한 내용과 동일한 미리보기 번호")


def sample(root):
    area = study.sample(root)
    data = study.run(root, area)
    modules = []
    for item in data["modules"]:
        name = item["name"]
        file = name + ".c"
        atomic(root / "work" / name / file, "/* Synthetic fixture only. No control implementation. */\n")
        modules.append({"module": name, "files": [file]})
    with records.transaction(root) as (b, ds):
        body = {"study": data["id"], "modules": modules, "action": "assignStudy"}
        preview = traceability.assignment(root, b, ds, body)
        result = traceability.record(root, b, ds, {**body, "confirmed": True, "stamp": preview["stamp"]})
        records.save(root, b)
    return {**result, "study": data["id"], "area": area}


def target(root, args):
    with records.transaction(root) as (b, _):
        rows = b.get("studies", [])
        require(
            args.study or args.area or len({r["area"] for r in rows}) <= 1,
            "분석 번호 --study 또는 코디네이터 --area를 지정하세요.",
        )
        row = study.find(b, key=args.study, area=args.area)
        require(row, "먼저 study로 사양을 분석하세요.")
        return row["id"]


def choices(args):
    groups = {}
    for key, values in (("files", args.file), ("context", args.context), ("focus", args.focus)):
        for raw in values:
            name, sep, value = raw.partition("/")
            require(sep, "모듈명/파일 또는 모듈명/요구사항 형식으로 지정하세요.")
            tag(name)
            selected = groups.setdefault(name, {"module": name, "files": [], "context": [], "focus": []})
            selected[key].append(tag(value) if key == "focus" else relative(value))
    return list(groups.values())


def describe(view):
    from .coordinator import STATES

    verification = {"unverified": "미검증", "passed": "검증 통과", "failed": "검증 실패"}
    result = [view["study"]]
    if "requirement" in view:
        result.append(
            view["requirement"] + " · v" + view["version"] + (" · 이전 판독" if view["stale"] else "")
        )
        item = view["current"]
        if item:
            result += [study.cite(ref) + " · " + ref["quote"] for ref in item["evidence"]]
        if view["change"]:
            result.append(requirements.CHANGE[view["change"]["kind"]])
            if not item:
                result += [study.cite(ref) + " · " + ref["quote"] for ref in view["change"]["after"]]
            result += [study.cite(ref) + " · " + ref["quote"] for ref in view["change"]["before"]]
        for q in view["questions"]:
            result.append(f"{q['id']} · {q['question']}")
        for d in view["decisions"]:
            result.append(
                f"{d['id']} · {d['answer']} · {d['source']}"
                + (f" · {d['replaces']} 대체" if d["replaces"] else "")
            )
    elif "question" in view:
        q = view["question"]
        result += [f"{q['id']} · {q['question']}", q["reason"], "대상 모듈 · " + ", ".join(q["modules"])]
        result += [
            study.cite(ref) + " · " + ref["quote"]
            for item in view["evidence"]
            for ref in item["evidence"]
        ]
        old = view["previous"]
        if old:
            result.append(f"이전 결정 · {old['id']} · {old['answer']} · {old['source']}")
        if view.get("answer"):
            result.append("확정할 답변 · " + view["answer"] + " · " + view["source"])
    else:
        result.append(view["title"])
    for t in view["tasks"]:
        if "task" not in t:
            result.append(
                f"{t['module']} · {', '.join(t['files'])} · 요구사항 {len(t['basis']['requirements'])}건"
            )
            result.append("  근거 · " + t["source"])
            if t["basis"]["focus"]:
                result.append("  지정 범위 · " + ", ".join(t["basis"]["focus"]))
            if t["context"]:
                result.append("  읽기 전용 · " + ", ".join(t["context"]))
            if t["missing"]:
                result.append("  준비할 파일 · " + ", ".join(t["missing"]))
            if t["pending"]:
                result.append("  답변 필요 · " + ", ".join(t["pending"]))
            if t["decisions"]:
                result.append("  적용 결정 · " + ", ".join(t["decisions"]))
            continue
        result.append(
            f"{t['feature']} / {t['task']} · {t['module']} · {STATES[t['state']]} · {', '.join(t['files'])}"
        )
        if t.get("queued"):
            result.append("  대기 중 · " + ", ".join(t["queued"]))
        if t.get("pending"):
            result.append("  답변 필요 · " + ", ".join(t["pending"]))
        for run in t.get("runs") or ([t["latest"]] if t.get("latest") else []):
            result.append(
                f"  {run['id']} · {STATES[run['state']]} · {verification[run['verification']]} · 결정 "
                + (", ".join(run["decisions"]) or "없음")
            )
            for field, title in (("auto", "자동 검증"), ("checked", "직접 확인")):
                checks = run.get(field)
                if not checks:
                    continue
                seen = {"passed": "통과", "failed": "실패"}
                found = [
                    f"{links.NAMES[key]} {seen[checks[key]]}"
                    for key in links.SCRIPTS
                    if checks.get(key)
                ]
                if checks.get("left"):
                    found.append(f"남은 확인 {checks['left']}건")
                result.append(f"  {title} · " + ", ".join(found))
            if run.get("changed"):
                result.append("  변경 · " + ", ".join(run["changed"]))
            if run.get("report"):
                result.append("  작업자 보고 · " + run["report"]["evidence"])
            elif run.get("error"):
                result.append("  " + run["error"])
        for review in t.get("reviews", []):
            result.append(
                f"  {review['id']} · 코드 리뷰 · {STATES[review['state']]}"
                + (" · 이전 파일" if review["stale"] else "")
            )
            if review.get("report"):
                report = review["report"]
                result.append("  " + report["summary"] + f" · 지적 {len(report['findings'])}건")
                if report["unverified"]:
                    result.append("  미검증 · " + ", ".join(report["unverified"]))
    if view.get("unassigned"):
        result.append("미배정 모듈 · " + ", ".join(view["unassigned"]))
    if view.get("uncertain"):
        result.append("영향 미확인 · " + (", ".join(view["unlinked"]) or "연결 근거 확인 필요"))
    if "stamp" in view and ("question" not in view or "answer" in view):
        result.append("미리보기 번호 · " + view["stamp"])
    return "\n".join(result)


def command(root, args):
    require(not args.live, "배정·결정·조회는 --live 없이 진행하세요.")
    if getattr(args, "sample", False):
        require(
            not (
                args.file
                or args.context
                or args.focus
                or args.title
                or args.confirm
                or args.area
                or args.study
            ),
            "합성 예시에는 별도 배정 옵션을 사용하지 않습니다.",
        )
        info = sample(root)
        print(encode(info) if args.json else f"{info['study']} · {info['message']}")
        return 0
    sid = target(root, args)
    interactive = sys.stdin.isatty() and not args.json and not getattr(args, "confirm", None)
    if args.action == "assign":
        query = {"op": "plan", "study": sid, "modules": choices(args)}
        if args.title:
            query["title"] = args.title
        action = "assignStudy"
    elif args.action == "answer":
        query = {"op": "impact", "study": sid, "question": args.question}
        if interactive and not (args.answer or args.source):
            preview = traceability.read(root, query)
            print(describe(preview))
            if preview["previous"] and not args.replaces:
                print("변경하려면 --replaces " + preview["previous"]["id"] + "를 지정하세요.")
                return 0
            args.answer = input("담당자 답변 (Enter로 취소)  ").strip()
            if not args.answer:
                return 0
            args.source = input("근거  ").strip()
        if args.answer or args.source:
            query.update(answer=args.answer, source=args.source)
        action = "answerQuestion"
    else:
        query = {"op": "trace", "study": sid, "requirement": args.requirement}
        view = traceability.read(root, query)
        print(encode(view) if args.json else describe(view))
        return 0
    view = traceability.read(root, query)
    if not args.confirm:
        print(encode(view) if args.json else describe(view))
        if not interactive:
            return 0
        if input("위 범위로 저장할까요? [y/N]  ").strip().lower() != "y":
            return 0
    body = {k: v for k, v in query.items() if k != "op"}
    body.update(action=action, confirmed=True, stamp=args.confirm or view["stamp"])
    if action == "answerQuestion":
        body.update(replaces=args.replaces, acceptUnknown=args.accept_unknown)
    with records.transaction(root) as (b, ds):
        result = traceability.record(root, b, ds, body)
        records.save(root, b)
    print(
        encode(result)
        if args.json
        else result["message"] + " · " + (", ".join(result["tasks"]) or "아직 미배정")
    )
    return 0
