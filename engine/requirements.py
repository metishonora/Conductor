"""Build an evidence index. Keep original page coordinates separate from interpretation."""

from __future__ import annotations

import re
from collections import defaultdict

from . import specs
from .common import digest, label, require, tag

COMMON = "*"
KINDS = {
    "role": "역할",
    "input": "입력",
    "output": "출력",
    "state": "상태 전이",
    "rule": "요구사항",
    "note": "참고",
    "figure": "그림",
}
CHANGE = {
    "added": "추가",
    "modified": "변경",
    "deleted": "삭제",
    "struck": "취소선 삭제",
    "figure": "그림 변경",
    "same": "유지",
    "unknown": "비교 불가",
}
LABELS = {
    **{k: k for k in KINDS},
    **{v: k for k, v in KINDS.items()},
    "상태": "state",
    "전이": "state",
    "규칙": "rule",
    "출력값": "output",
    "입력값": "input",
    "transition": "state",
    "requirement": "rule",
    "기능": "role",
    "비고": "note",
}
IDENT = r"[A-Za-z][A-Za-z0-9_-]{0,60}"
SECTION = re.compile(
    r"^(?:#{1,6}\s*)?(?:\d+(?:\.\d+)*\.?\s+)?"
    r"(?:(?:SW[- ]?C|Module|모듈)(?:\s*[:：]\s*|\s+)(" + IDENT + r")\b|(공통|Common)(?:\s|$))",
    re.IGNORECASE,
)
HEADING = re.compile(r"^(?:#{1,6}\s*)?\d+(?:\.\d+)*\.?\s+(" + IDENT + r")(?:\s|$)")
NUMBER = re.compile(r"^\[?([A-Za-z][\w-]*[-_]\d[\w-]*|[A-Z]{2,}\d{2,})\]?(?=\s|[:|：])", re.ASCII)
FIELD = re.compile(
    r"^(" + "|".join(sorted(LABELS, key=len, reverse=True)) + r")(?=\s|[:|：])", re.IGNORECASE
)
UNRESOLVED = re.compile(
    r"\b(?:TBD|TBC|FIXME)\b|미정|미확정|확인\s*필요|추후\s*(?:결정|정의)|\?{2,}", re.IGNORECASE
)
TOKEN = re.compile(r"(?<![A-Za-z0-9_])[A-Za-z_][A-Za-z_0-9]*(?![A-Za-z0-9_])")
DECORATION = re.compile(
    r"^(?:ID\s+KIND\s+DEFINITION|Component index|Index\s+\w+\s+[\d -]+|"
    r"SYNTHETIC DATA / NOT FOR VEHICLE USE \d+ / \d+|BEACON / FUNCTIONAL SPECIFICATION REV [\d.]+)$",
    re.IGNORECASE,
)
MAX_ROWS = 30000
MAX_CHARS = 3_000_000


def active(value):
    return re.sub(r"\s+", " ", specs.STRUCK.sub("", value)).strip()


def indexed(raw, version):
    """Number only real, non-empty lines. Never use a model-supplied page number or quote."""
    if raw is None:
        return []
    require(
        len(raw) <= MAX_CHARS and "\0" not in raw and raw.count("\f") <= 5000,
        "사양의 길이, 쪽 수와 텍스트 형식을 확인하세요.",
    )
    result = []
    for page, lines in enumerate(specs.pages(raw), 1):
        for line, quote in enumerate(lines, 1):
            if not quote:
                continue
            require(len(quote) <= 6000 and len(result) < MAX_ROWS, "사양의 줄 수나 길이를 확인하세요.")
            result.append({"version": version, "page": page, "line": line, "quote": quote})
    return result


def unpack(text):
    value = text.strip(" \t|")
    key = NUMBER.match(value)
    if key:
        value = value[key.end() :].lstrip(" \t:：|")
    label_match = FIELD.match(value)
    kind = LABELS[label_match[1].lower()] if label_match else None
    if kind:
        value = value[label_match.end() :].lstrip(" \t:：|")
    return key[1] if key else "", kind, value.strip()


def section(text):
    hit = SECTION.match(text)
    if hit:
        return tag(hit[1]) if hit[1] else COMMON
    hit = HEADING.match(text)
    if hit and re.search(r"[a-z][A-Z]|_", hit[1]):
        return tag(hit[1])
    return None


def discover(rows):
    """A conservative local pass for labelled tables, SW-C sections and numbered requirements."""
    facts, owners, unmapped = [], {}, []
    owner = None
    for n, row in enumerate(rows, 1):
        text = active(row["quote"])
        if not text or DECORATION.fullmatch(text):
            continue
        heading = section(text)
        if heading:
            owner = heading
            owners[row["page"]] = owner
            continue
        if re.match(r"^(?:\d+\.)+\s+(?:개요|이력|목차|수정 이력|참고문헌|부록|History)\b", text):
            owner = None
            continue
        key, kind, body = unpack(text)
        if not owner or not body or "~~" in text:
            unmapped.append(n)
            continue
        if not kind and ("->" in body or "→" in body):
            kind = "state"
        if not kind and (
            key
            or re.search(
                r"\b(?:shall|must)\b|(?:한다|된다|둔다|한다면|끈다|받는다)\.?$", body, re.IGNORECASE
            )
        ):
            kind = "rule"
        if not kind:
            unmapped.append(n)
            continue
        signal = ""
        if kind in ("input", "output"):
            hit = TOKEN.match(body)
            if hit:
                signal = hit[0]
        facts.append({"module": owner, "kind": kind, "lines": [n], "signal": signal, "summary": ""})
        owners.setdefault(row["page"], owner)
    return facts, owners, unmapped


def validate_model(rows, model):
    """A model may group and interpret lines. Only the indexed document supplies facts and IDs."""
    require(isinstance(model, dict) and set(model) == {"facts", "questions"}, "사양 분석 응답 형식 오류")
    for key in ("facts", "questions"):
        require(isinstance(model[key], list) and len(model[key]) <= MAX_ROWS, "사양 분석 결과 수 오류")
    used = set()
    for item in model["facts"] + model["questions"]:
        require(isinstance(item, dict), "사양 분석 항목 형식 오류")
        lines = item.get("lines")
        require(
            isinstance(lines, list)
            and 1 <= len(lines) <= 16
            and all(type(n) is int and 1 <= n <= len(rows) for n in lines)
            and len(set(lines)) == len(lines),
            "사양 분석의 근거 줄을 확인하세요.",
        )
        require(
            all(
                active(rows[n - 1]["quote"]) and "~~" not in active(rows[n - 1]["quote"]) for n in lines
            ),
            "삭제된 문구나 불확실한 취소선을 근거로 쓸 수 없습니다.",
        )
    for fact in model["facts"]:
        require(
            set(fact) == {"module", "kind", "lines", "signal", "summary"}, "사양 분석 항목 형식 오류"
        )
        owner, kind, signal = fact["module"], fact["kind"], fact["signal"]
        require(isinstance(kind, str) and kind in KINDS and kind != "figure", "사양 분석 분류 오류")
        if owner != COMMON:
            tag(owner)
        text = " ".join(active(rows[n - 1]["quote"]) for n in fact["lines"])
        require(
            isinstance(signal, str)
            and (not signal or (kind in ("input", "output") and signal in TOKEN.findall(text))),
            "근거에 없는 인터페이스 이름입니다.",
        )
        if fact["summary"] != "":
            label(fact["summary"], "해석", 500)
        require(not used.intersection(fact["lines"]), "같은 근거 줄이 중복 배정됐습니다.")
        used.update(fact["lines"])
    for q in model["questions"]:
        require(
            set(q) == {"lines", "question", "reason", "required"} and type(q["required"]) is bool,
            "질의 후보 형식 오류",
        )
        label(q["question"], "질의", 600)
        label(q["reason"], "질의 근거", 600)
    return used


def group(rows, model=None):
    facts, owners, unmapped = discover(rows)
    if model is not None:
        used = validate_model(rows, model)
        source = "\n".join(active(r["quote"]) for r in rows)
        modules = set(TOKEN.findall(source))
        for fact in model["facts"]:
            require(fact["module"] == COMMON or fact["module"] in modules, "문서에 없는 모듈명입니다.")
        classified = {n: entry for entry in model["facts"] for n in entry["lines"]}
        for fact in facts:
            if fact["lines"][0] in used:
                match = classified[fact["lines"][0]]
                require(
                    match["module"] == fact["module"]
                    and (match["kind"] == fact["kind"] or fact["kind"] == "rule")
                    and (not fact["signal"] or match["signal"] == fact["signal"]),
                    "원문의 모듈·분류·신호와 분석 결과가 다릅니다.",
                )
        facts = [f for f in facts if f["lines"][0] not in used] + model["facts"]
        unmapped = [n for n in unmapped if n not in used]
    table, mapping = {}, {}
    for fact in sorted(facts, key=lambda f: min(f["lines"])):
        refs = [rows[n - 1] for n in fact["lines"]]
        parts = [unpack(active(r["quote"])) for r in refs]
        keys = {key for key, _, _ in parts if key}
        require(len(keys) <= 1, "서로 다른 요구사항 번호를 한 항목에 합칠 수 없습니다.")
        module, kind = fact["module"], fact["kind"]
        text = " ".join(part[2] for part in parts).strip()
        require(text and len(text) <= 6000, "요구사항 본문을 확인하세요.")
        explicit = next(iter(keys), None)
        key = tag(explicit) if explicit else "U" + digest([module, kind, text])[:14]
        line = table.setdefault(
            key,
            {
                "id": key,
                "numbered": bool(explicit),
                "module": module,
                "kind": kind,
                "signal": fact["signal"],
                "texts": [],
                "evidence": [],
                "summary": fact["summary"],
            },
        )
        require(
            line["module"] == module and line["kind"] == kind and line["signal"] == fact["signal"],
            "동일한 요구사항 번호의 모듈·분류·신호가 다릅니다. 번호를 확인하세요.",
        )
        if text not in line["texts"]:
            line["texts"].append(text)
        line["evidence"].extend(refs)
        for n, ref in zip(fact["lines"], refs):
            mapping[n] = key
            owners.setdefault(ref["page"], module)
    return table, owners, mapping, [rows[n - 1] for n in unmapped]


def dependencies(items, modules):
    """Link a rule only through a named output it references. Ambiguous producers stay unknown."""
    ins, outs = defaultdict(list), defaultdict(list)
    for row in items:
        if row["kind"] in ("input", "output") and row["signal"] and row["module"] != COMMON:
            (ins if row["kind"] == "input" else outs)[row["signal"]].append(row)
    links, ambiguous = [], []
    for name, targets in ins.items():
        sources = outs[name]
        if len(sources) > 1:
            ambiguous.append(name)
        if len(sources) != 1:
            continue
        src = sources[0]
        for dest in targets:
            if src["module"] != dest["module"]:
                links.append(
                    {
                        "signal": name,
                        "producer": src["module"],
                        "consumer": dest["module"],
                        "output": src["id"],
                        "input": dest["id"],
                    }
                )
    for row in items:
        direct = list(modules) if row["module"] == COMMON else [row["module"]]
        tokens = set(TOKEN.findall(" ".join(row["texts"])))
        via = [link for link in links if link["producer"] == row["module"] and link["signal"] in tokens]
        row["via"] = via
        row["modules"] = list(dict.fromkeys([*direct, *(link["consumer"] for link in via)]))
        row["uncertain"] = bool(tokens.intersection(ambiguous)) or (
            row["kind"] in ("input", "output") and not row["signal"]
        )
    return links, ambiguous


def changes(old, current, rows, reading, owners, versions):
    """The old version supplies history only. Never treat removed wording as current input."""
    crossed = {}
    for ref in rows:
        if not active(ref["quote"]) and "~~" in ref["quote"]:
            key = unpack(ref["quote"].replace("~~", ""))[0]
            if key:
                crossed[key] = ref
    before, after = versions
    items = []
    for key, value in current.items():
        prior = old.get(key)
        if not before:
            change = "unknown"
        elif not prior:
            change = "added"
        elif any(prior[k] != value[k] for k in ("module", "kind", "signal", "texts")):
            change = "modified"
        else:
            change = "same"
        value["change"] = change
        if change in ("modified", "added"):
            items.append(
                {
                    "id": key,
                    "kind": change,
                    "module": value["module"],
                    "before": prior["evidence"] if prior else [],
                    "after": value["evidence"],
                }
            )
    for key, prior in old.items():
        if key not in current:
            items.append(
                {
                    "id": key,
                    "kind": "struck" if key in crossed else "deleted",
                    "module": prior["module"],
                    "before": prior["evidence"],
                    "after": [crossed[key]] if key in crossed else [],
                }
            )
    for a, b in (reading or {}).get("drawn", []):
        row = next(
            (
                v
                for v in current.values()
                if v["kind"] == "figure" and any(ref["page"] == b for ref in v["evidence"])
            ),
            None,
        )
        if not row:
            key = "FIG-" + str(b)
            require(key not in current, "도면 번호가 요구사항 번호와 겹칩니다.")
            current[key] = row = {
                "id": key,
                "numbered": False,
                "module": owners.get(b),
                "kind": "figure",
                "signal": "",
                "texts": ["그림 원본 확인 필요"],
                "summary": "",
                "evidence": [{"version": after, "page": b, "line": None, "quote": ""}],
            }
        row["change"] = "figure"
        items.append(
            {
                "id": row["id"],
                "kind": "figure",
                "module": row["module"],
                "before": [{"version": before, "page": a, "line": None, "quote": ""}],
                "after": row["evidence"],
            }
        )
    return items


def candidates(table, mapping, model, unsure, drawings):
    questions = []
    seen = set()

    def add(ids, question, reason, required, origin):
        keys = list(dict.fromkeys(ids))
        if (tuple(keys), question) in seen:
            return
        seen.add((tuple(keys), question))
        modules = list(dict.fromkeys(m for key in keys for m in table[key]["modules"] if m))
        questions.append(
            {
                "id": f"Q{len(questions) + 1:03d}",
                "question": question,
                "reason": reason,
                "requirements": keys,
                "modules": modules,
                "required": required,
                "origin": origin,
                "uncertain": not modules or any(table[key]["uncertain"] for key in keys),
            }
        )

    for key, row in table.items():
        subject = row["module"] if row["module"] != COMMON else "공통"
        title = (
            f"{subject or '대상 미확인'} · {key}" if row["numbered"] else str(subject or "대상 미확인")
        )
        if len(row["texts"]) > 1:
            options = list(
                dict.fromkeys(
                    re.findall(
                        r"\d+(?:\.\d+)?\s*(?:ms|mV|s|V|%|km/h)(?![A-Za-z])", " ".join(row["texts"])
                    )
                )
            )
            choice = " / ".join(options[:5])
            add(
                [key],
                f"{title}에 적용할 기준은 무엇인가요?" + (f" ({choice})" if choice else ""),
                "같은 요구사항 번호에 서로 다른 정의가 있습니다.",
                True,
                "conflict",
            )
        elif UNRESOLVED.search(row["texts"][0]):
            unit = re.search(
                r"(?:TBD|TBC|미정)\s*(ms|s|mV|V|km/h|%)(?![A-Za-z])", row["texts"][0], re.IGNORECASE
            )
            prompt = (
                f"{title}에 적용할 값은 몇 {unit[1]}인가요?"
                if unit
                else f"{title}의 미정 조건을 확정해 주세요."
            )
            add(
                [key],
                prompt,
                row["texts"][0][:500],
                row["kind"] != "note",
                "missing",
            )
        if row["kind"] == "figure" and (
            row["change"] == "figure" or any(ref["page"] in drawings for ref in row["evidence"])
        ):
            changed = row["change"] == "figure"
            add(
                [key],
                f"{title} 그림의 유효한 전이 방향과 조건을 확인해 주세요.",
                "그림 변경을 감지했습니다."
                if changed
                else "텍스트만으로 그림의 내용을 확인할 수 없습니다.",
                True,
                "figure",
            )
        if row["uncertain"]:
            add(
                [key],
                f"{title}의 송신·수신 관계를 확인해 주세요.",
                "신호의 송신 모듈을 한 곳으로 특정할 수 없습니다.",
                True,
                "scope",
            )
    for page in unsure:
        keys = [k for k, v in table.items() if any(r["page"] == page for r in v["evidence"])]
        if keys:
            add(
                keys,
                f"{page}쪽에서 유효한 문구와 삭제된 문구를 확인해 주세요.",
                "위치 또는 취소선 판독이 불확실합니다.",
                True,
                "uncertain",
            )
    for q in (model or {}).get("questions", []):
        require(all(n in mapping for n in q["lines"]), "질의에 연결할 현행 요구사항이 없습니다.")
        add([mapping[n] for n in q["lines"]], q["question"], q["reason"], q["required"], "model")
    return questions


def compile_study(raw, versions, reading=None, model=None):
    old_rows, rows = [indexed(text, version) for text, version in zip(raw, versions)]
    prior = None
    if model is not None:
        require(
            isinstance(model, dict) and set(model) == {"prior", "facts", "questions"},
            "이전·현재 사양의 분석 응답 형식을 확인하세요.",
        )
        prior = {"facts": model["prior"], "questions": []}
        model = {k: model[k] for k in ("facts", "questions")}
    old, _, _, old_gaps = group(old_rows, prior)
    table, owners, mapping, gaps = group(rows, model)
    items = changes(old, table, rows, reading, owners, versions)
    names = list(dict.fromkeys(v["module"] for v in table.values() if v["module"] not in (COMMON, None)))
    require(len(names) == len({n.casefold() for n in names}), "모듈명의 대소문자를 통일하세요.")
    links, ambiguous = dependencies(table.values(), names)
    dependencies(old.values(), names)
    missing = defaultdict(list)
    for row in table.values():
        if row["module"] is None:
            row.update(modules=[], uncertain=True)
        if row["kind"] in ("input", "output") and not row["signal"]:
            missing[row["module"]].append(row["id"])
    modules = []
    for name in names:
        own = [r for r in table.values() if r["module"] == name]
        incoming = [
            r for r in table.values() if name in r["modules"] and r["module"] not in (COMMON, name)
        ]
        modules.append(
            {
                "name": name,
                "requirements": [r["id"] for r in own],
                **{
                    kind: [r["id"] for r in own if r["kind"] == kind]
                    for kind in ("role", "input", "output", "state")
                },
                "dependencies": [r["id"] for r in incoming],
                "changes": [
                    c["id"]
                    for c in items
                    if c["module"] in (COMMON, name)
                    or name in old.get(c["id"], {}).get("modules", [])
                    or any(r["id"] == c["id"] for r in incoming)
                ],
                "missingSignals": missing[name],
            }
        )
    for change in items:
        change["modules"] = [m["name"] for m in modules if change["id"] in m["changes"]]
    unsure = (reading or {}).get("unsure", [[], []])
    counts = [len(specs.pages(r)) if r is not None else 0 for r in raw]
    blank = [[n for n, page in enumerate(specs.pages(r), 1) if not any(page)] if r else [] for r in raw]
    unchecked = (reading or {}).get("unchecked", list(range(1, counts[1] + 1)))
    questions = candidates(table, mapping, model, unsure[1], unchecked)
    return {
        "comparison": "available" if raw[0] is not None else "unavailable",
        "pages": counts,
        "blank": blank,
        "unsure": unsure,
        "drawings": {"checked": (reading or {}).get("checked", 0), "unchecked": unchecked},
        "unassigned": [old_gaps, gaps],
        "ambiguousSignals": ambiguous,
        "modules": modules,
        "common": [r["id"] for r in table.values() if r["module"] == COMMON],
        "requirements": list(table.values()),
        "changes": items,
        "interfaces": links,
        "questions": questions,
    }
