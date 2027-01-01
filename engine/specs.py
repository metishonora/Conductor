"""Find what changed between two versions of a specification. No model is involved.

Documents sit in the workspace's specs folder, named like "Charge 4.1.5.pdf". A local tool turns a
PDF into text, and struck out words into ~~words~~. The same document always gives the same list.
"""

from __future__ import annotations

import bisect
import difflib
import hashlib
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path

from . import areas, links
from .common import Problem, atomic, decode, digest, encode, read_text, require

FORMAT = 3  # Raise when the comparison below changes, so that stored results are rebuilt.
SIZE = 200 * 1024 * 1024
SIDE = 6000
EDGE = 3
GAP = 2
BUDGET = 24000
HEADING = re.compile(r"^(?:\d+(?:\.\d+)+\.?|\d+\.|제\s*\d+\s*장|[A-Z](?:\.\d+)+)\s+[^\W\d_].{0,90}$")
CITED = re.compile(r"변경\s*((?:\d+\s*,\s*)*\d+)")


STRUCK = re.compile(r"~~.*?~~")


def live(value):
    """The wording that still counts. A strikethrough deletes a requirement."""
    return re.sub(r"\s+", "", STRUCK.sub("", value))


def is_heading(line):
    return HEADING.match(line.replace("~~", ""))


def folder(root):
    return root / "specs"


def plain(name):
    return re.sub(r"[\s_-]+", "", name).casefold()


def called(file, version):
    """A file name that tells the version, also where only the folder does."""
    return file.name if version in file.name else f"{version}/{file.name}"


def order(value):
    return tuple(int(n) for n in re.findall(r"\d+", value))


def documents(root, title):
    """Version to file. Text placed next to a PDF wins, so a person can supply a better reading."""
    found = {}
    for name, version, file in links.documents(root):
        if plain(name) != plain(title):
            continue
        if version not in found or found[version].suffix.lower() == ".pdf" != file.suffix.lower():
            found[version] = file
    return found


def pair(root, title, release):
    """The document of this release and the newest one before it."""
    found = documents(root, title)
    older = sorted((v for v in found if order(v) < order(release)), key=order)
    return found.get(release), (older[-1] if older else None), found


@lru_cache(maxsize=256)
def _hash(name, size, modified, changed, identity):
    value = hashlib.sha256()
    with open(name, "rb") as file:
        for block in iter(lambda: file.read(1 << 20), b""):
            value.update(block)
    return value.hexdigest()


def fingerprint(file, *, fresh=False):
    info = file.stat()
    require(file.is_file() and not file.is_symlink(), "사양 파일 경로를 확인하세요.")
    require(info.st_size <= SIZE, f"{file.name} 파일이 너무 큽니다.")
    calculate = _hash.__wrapped__ if fresh else _hash
    return calculate(str(file), info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_ino)


def pages(raw):
    result = [
        [re.sub(r"\s+", " ", line).strip() for line in page.split("\n")] for page in raw.split("\f")
    ]
    if len(result) > 1 and not any(result[-1]):
        result.pop()
    return result


def shape_of(line):
    # Spacing around a page number varies within one document.
    return re.sub(r"\d+", "#", re.sub(r"\s+", "", line))


def running(book):
    """Lines repeated at the edge of most pages: the same text, or a number that follows the page."""
    seen = {}
    for number, page in enumerate(book, 1):
        for line in {x for x in page[:EDGE] + page[-EDGE:]}:
            digits = re.findall(r"\d+", line)
            shift = min((abs(int(d) - number), int(d) - number) for d in digits)[1] if digits else None
            seen.setdefault(line, set()).add(number)
            if shift is not None:
                seen.setdefault((shape_of(line), shift), set()).add(number)
    need = max(4, 0.6 * len(book))
    return {k for k, found in seen.items() if len(found) >= need}


def lines(raw):
    """Every line with its page. Drop running headers, footers and table of contents page numbers."""
    book = pages(raw)
    blank = [n for n, page in enumerate(book, 1) if not any(page)]
    book = [[x for x in page if x] for page in book]
    often = running(book)
    rows = []
    for number, page in enumerate(book, 1):
        for at, line in enumerate(page):
            shape = shape_of(line)
            # Some tools print the header or footer amid the page. A bare number there is content.
            edge = at < EDGE or at >= len(page) - EDGE
            if (edge or shape != "#") and (
                (line in often and (edge or len(line) > 6))
                or any((shape, int(d) - number) in often for d in re.findall(r"\d+", line))
            ):
                continue
            rows.append((re.sub(r"[\s.·…]{3,}\d+$", "", line), number))
    return rows, len(book), blank


def anchors(a, b):
    """Longest increasing run of lines that occur once on each side. Splits long documents."""
    once = [{k for k, n in Counter(side).items() if n == 1} for side in (a, b)]
    where = {k: i for i, k in enumerate(b) if k in once[1]}
    both = [(i, where[k]) for i, k in enumerate(a) if k in once[0] and k in where]
    tails, ends, back = [], [], []
    for at, (_, j) in enumerate(both):
        slot = bisect.bisect_left(tails, j)
        tails[slot : slot + 1] = [j]
        ends[slot : slot + 1] = [at]
        back.append(ends[slot - 1] if slot else None)
    chain, at = [], ends[-1] if ends else None
    while at is not None:
        chain.append(both[at])
        at = back[at]
    return chain[::-1]


def edits(a, b):
    """Changed ranges, matched between anchors so that repeated table cells stay in their section."""
    result = []
    i = j = 0
    for x, y in anchors(a, b) + [(len(a), len(b))]:
        if a[i:x] != b[j:y]:
            matcher = difflib.SequenceMatcher(None, a[i:x], b[j:y], autojunk=x - i > 3000)
            for kind, a1, a2, b1, b2 in matcher.get_opcodes():
                if kind != "equal":
                    result.append((a1 + i, a2 + i, b1 + j, b2 + j))
        i, j = x + 1, y + 1
    return result


def squeeze(value):
    return re.sub(r"\s+", "", value)


def compare(old, new):
    a, before, _ = lines(old)
    b, after, blank = lines(new)
    keys = [[re.sub(r"\s+", "", x) for x, _ in side] for side in (a, b)]
    blocks = []
    for a1, a2, b1, b2 in edits(*keys):
        starts = [is_heading(rows[at][0]) for rows, at, end in ((a, a1, a2), (b, b1, b2)) if at < end]
        # A few unchanged lines between two edits belong to the same change, such as table cells.
        if (
            blocks
            and a1 - blocks[-1][1] <= GAP
            and b1 - blocks[-1][3] <= GAP
            and not any(starts)
            and not any(is_heading(x) for x, _ in b[blocks[-1][3] : b1])
        ):
            blocks[-1][1], blocks[-1][3] = a2, b2
        elif a1 < a2 and b1 < b2:
            blocks.append([a1, a2, b1, b2])
        else:
            # A run of new or deleted sections is one change per section.
            rows, first, last = (b, b1, b2) if b1 < b2 else (a, a1, a2)
            cuts = [first] + [i for i in range(first + 1, last) if is_heading(rows[i][0])] + [last]
            for x, y in zip(cuts, cuts[1:]):  # noqa: RUF007 - Python 3.9
                blocks.append([a1, a1, x, y] if b1 < b2 else [x, y, b1, b1])
    items = []
    for a1, a2, b1, b2 in blocks:
        was, now = [x for x, _ in a[a1:a2]], [x for x, _ in b[b1:b2]]
        before_text, now_text = "\n".join(was), "\n".join(now)
        if live(before_text) == live(now_text):
            continue  # Only line breaks moved, or words struck out earlier are gone.
        crossed = "~~" in now_text and not live(now_text)
        crossed = crossed or squeeze(before_text) == squeeze(now_text.replace("~~", ""))
        side, at = (b, b1) if b2 > b1 else (a, a1)
        head = next((x for x, _ in reversed(side[: at + 1]) if is_heading(x)), "")
        items.append(
            {
                "n": len(items) + 1,
                "kind": "struck"
                if crossed
                else "added"
                if not live(before_text)
                else "removed"
                if not now
                else "changed",
                "heading": head,
                "old_page": a[a1][1] if was else None,
                "page": b[b1][1] if now else None,
                "old": "\n".join(was)[:SIDE],
                "new": "\n".join(now)[:SIDE],
                "before": "\n".join(x for x, _ in side[max(0, at - 2) : at])[:300],
            }
        )
    return {"items": items, "pages": [before, after], "blank": blank}


def add_drawings(data, reading, new):
    """Pages whose words stayed the same while the drawing changed."""
    heads = {}
    for line, number in lines(new)[0]:
        if is_heading(line):
            heads[number] = line
    for old_page, page in reading["drawn"]:
        near = [heads[n] for n in range(page, 0, -1) if n in heads]
        data["items"].append(
            {
                "n": len(data["items"]) + 1,
                "kind": "figure",
                "heading": near[0] if near else "",
                "old_page": old_page,
                "page": page,
                "old": "",
                "new": "",
                "before": "",
            }
        )
    data["drawings"] = {k: reading[k] for k in ("checked", "unchecked")}
    data["unsure"] = reading["unsure"][1]
    return data


def locate(root, b, area, release=None):
    title = areas.title(b, area)
    release = b.get("release", "") if release is None else release
    if not title or not release:
        return None
    new, before, found = pair(root, title, release)
    if not new or not before:
        return {"to": release, "from": before, "new": new, "old": None, "path": None}
    old = found[before]
    key = digest(
        [FORMAT, called(old, before), fingerprint(old), called(new, release), fingerprint(new)]
    )[:24]
    return {
        "to": release,
        "from": before,
        "new": new,
        "old": old,
        "id": key,
        "cache": folder(root) / ".cache",
        "path": folder(root) / ".cache" / (key + ".json"),
    }


@lru_cache(maxsize=64)
def _load(name, modified):
    return decode(read_text(Path(name)))


def result(place):
    if not place or not place["path"] or not place["path"].is_file():
        return None
    return _load(str(place["path"]), place["path"].stat().st_mtime_ns)


def kept_reading(cache, key):
    """A finished reading of exactly these two files, or None when it is missing or damaged."""
    file = cache / (key + ".pages.json")
    try:
        saved = decode(read_text(file))
        return saved["reading"] if saved["checksum"] == digest(saved["reading"]) else None
    except (OSError, ValueError, KeyError, TypeError, Problem):
        return None


def read_pair(place, tool, reader):
    """Read the current document with an optional baseline. Never synthesize a missing version."""
    files = [place["old"], place["new"]]
    pdfs = [f for f in files if f and f.suffix.lower() == ".pdf"]
    reading = None
    raw = [None if not f or f in pdfs else read_text(f) for f in files]
    if pdfs:
        require(
            tool, f"연습 모드에서는 PDF를 읽지 않아요. {pdfs[0].stem}.txt를 함께 넣어 주세요."
        )
        # The comparison and the analysis need the same slow reading. Draw the pages once.
        cache = place["cache"]

        def seal():
            return [f and [f.name, fingerprint(f, fresh=True)] for f in files]

        names = seal()
        key = digest([FORMAT, tool, names])[:24]
        reading = kept_reading(cache, key)
        if not reading:
            progress, reading = reader.step(key, tool, *files)
            if progress:
                return None, None, progress
            require(seal() == names, "판독 중 사양이 바뀌었습니다. 다시 읽으세요.")
            saved = {"checksum": digest(reading), "reading": reading}
            atomic(cache / (key + ".pages.json"), encode(saved) + "\n")
        raw = [x if y is None else y for x, y in zip(raw, reading["texts"])]
    for file, value in zip(files, raw):
        if file is None:
            continue
        require(
            len(squeeze(value)) >= 20,
            f"{file.name}에서 글자를 찾지 못했습니다. 그림으로만 된 문서인지 확인하세요.",
        )
    return raw, reading, None


def build(root, b, area, tool, reader):
    """Read both documents outside a record transaction. Returns progress while pages remain."""
    place = locate(root, b, area)
    require(place, "사양 버전을 먼저 적으세요.")
    title = areas.title(b, area)
    require(place["new"], f"{links.example(root, title, place['to'])} 자리에 사양을 넣어 주세요.")
    require(place["old"], f"비교할 이전 버전의 {title} PDF를 작업 폴더의 specs에 넣어 주세요.")
    if result(place):
        return place, result(place), None
    raw, reading, progress = read_pair(place, tool, reader)
    if progress:
        return place, None, progress
    require(locate(root, b, area) == place, "판독 중 사양이 바뀌었습니다. 다시 읽으세요.")
    for side, version, value in zip(("old", "new"), (place["from"], place["to"]), raw):
        if place[side].suffix.lower() == ".pdf":
            atomic(place["cache"] / f"{title} {version}.read.txt", value)
    data = compare(*raw)
    if reading:
        add_drawings(data, reading, raw[1])
    atomic(place["path"], encode(data) + "\n")
    return place, result(place), None


def numbers(value):
    return [int(n) for group in CITED.findall(value) for n in re.findall(r"\d+", group)]


def assigned(b, area, release):
    """Change number to the threads whose basis names it."""
    owners = {}
    for t in b["tasks"]:
        feature = next(f for f in b["features"] if f["id"] == t["feature"])
        if feature.get("area") == area and feature.get("release", "") == release:
            for n in numbers(t["source"]):
                owners.setdefault(n, []).append(t["id"])
    return owners


def note(b, area, key):
    """What the person set aside in this comparison. A new document starts from nothing."""
    saved = next((a.get("skipped") for a in areas.book(b) if a["id"] == area), None) or {}
    return saved if saved.get("id") == key else {}


def skipped(b, area, key):
    return note(b, area, key).get("items", [])


def skip_modules(root, b, area, key, picked, off):
    from . import coverage

    areas.check(b, area)
    place = locate(root, b, area) if area else None
    require(place and place.get("id") == key, "변경점을 다시 확인하세요.")
    found = coverage.modules(root, b, area)
    require(
        found and isinstance(picked, list) and picked and set(picked) <= set(found["modules"]),
        "모듈 이름을 확인하세요.",
    )
    saved = note(b, area, key)
    now = set(saved.get("modules", []))
    now = now | set(picked) if off else now - set(picked)
    next(a for a in areas.book(b) if a["id"] == area)["skipped"] = {
        "id": key,
        "items": saved.get("items", []),
        "modules": sorted(now),
    }


def skip(root, b, area, key, picked, off):
    areas.check(b, area)
    place = locate(root, b, area) if area else None
    data = result(place)
    require(data and place["id"] == key, "변경점을 다시 확인하세요.")
    known = {i["n"] for i in data["items"]}
    require(isinstance(picked, list) and picked and set(picked) <= known, "변경 번호를 확인하세요.")
    now = set(skipped(b, area, key))
    now = now | set(picked) if off else now - set(picked)
    next(a for a in areas.book(b) if a["id"] == area)["skipped"] = {
        **note(b, area, key),
        "id": key,
        "items": sorted(now),
    }


def status(root, b):
    """Counts only. The document text never goes into the state that the page polls."""
    from . import coverage

    summary = {}
    for area in areas.book(b):
        try:
            place = locate(root, b, area["id"])
        except (Problem, OSError):
            continue
        if not place:
            continue
        data = result(place)
        row = {"from": place["from"], "to": place["to"]}
        if data:
            items, found = settled(root, b, area["id"], place, data)
            row.update(state="read", total=len(items), left=coverage.remaining(items, found))
        else:
            row["state"] = "unread" if place["old"] else "alone" if place["new"] else "missing"
            if row["state"] == "missing":
                row["want"] = links.example(root, area["title"], place["to"])
                row["ask"] = links.request(root)
        summary[area["id"]] = row
    return summary


def settled(root, b, area, place, data):
    """Every change with the threads that took it, by number or through its requirements."""
    from . import coverage

    owners = assigned(b, area, place["to"])
    off = skipped(b, area, place["id"])
    items = [{**i, "tasks": owners.get(i["n"], []), "skipped": i["n"] in off} for i in data["items"]]
    found = coverage.modules(root, b, area, place, data["items"])
    return coverage.settle(items, found), found


def view(root, b, area, place, data):
    items, found = settled(root, b, area, place, data)
    return {
        "id": place["id"],
        "from": place["from"],
        "to": place["to"],
        "pages": data["pages"],
        "blank": data["blank"],
        "pdf": all(place[k].suffix.lower() == ".pdf" for k in ("old", "new")),
        "drawings": data.get("drawings"),
        "unsure": data.get("unsure", []),
        "items": items,
        "modules": found["modules"] if found else None,
    }


def for_coordinator(root, b, area, request):
    """The changes asked about, otherwise those nobody has taken yet, within a size limit."""
    place = locate(root, b, area) if area else None
    data = result(place)
    if not data:
        return None
    rows = view(root, b, area, place, data)["items"]
    wanted = set(numbers(request))
    rows = [i for i in rows if (i["n"] in wanted if wanted else not i["tasks"] and not i["skipped"])]
    items, room = [], BUDGET
    for i in rows:
        item = {k: i[k] for k in ("n", "kind", "heading", "old_page", "page", "before", "old", "new")}
        room -= len(encode(item))
        if room < 0:
            break
        items.append(item)
    return {
        "from": place["from"],
        "to": place["to"],
        "total": len(data["items"]),
        "items": items,
        "omitted": len(rows) - len(items),
        "unsure_pages": data.get("unsure", []),
    }


def for_task(root, b, task):
    """The exact wording of the changes that a thread's basis names."""
    feature = next(f for f in b["features"] if f["id"] == task["feature"])
    wanted = set(numbers(task["source"]))
    if not wanted or not feature.get("area") or not feature.get("release"):
        return None
    data = result(locate(root, b, feature["area"], feature["release"]))
    return [i for i in data["items"] if i["n"] in wanted] if data else None
