"""Find what changed between two versions of a specification. No model is involved.

Documents sit in the workspace's specs folder, named like "Charge 4.1.5.pdf". A local tool turns a
PDF into text with a form feed between pages. The same document always gives the same list.
"""

from __future__ import annotations

import bisect
import difflib
import hashlib
import re
import shutil
import subprocess
import tempfile
import threading
from collections import Counter
from functools import lru_cache
from pathlib import Path

from . import areas
from .common import Problem, atomic, decode, digest, encode, read_text, require

FORMAT = 1  # Raise when the comparison below changes, so that stored results are rebuilt.
TIMEOUT = 180
SIZE = 200 * 1024 * 1024
SIDE = 6000
EDGE = 3
GAP = 2
BUDGET = 24000
NAME = re.compile(r"^(.*?)[\s_-]*[vV]?(\d+(?:\.\d+)+)\.(pdf|txt|md)$", re.IGNORECASE)
HEADING = re.compile(r"^(?:\d+(?:\.\d+)+\.?|\d+\.|제\s*\d+\s*장|[A-Z](?:\.\d+)+)\s+[^\W\d_].{0,90}$")
CITED = re.compile(r"변경\s*((?:\d+\s*,\s*)*\d+)")
LOCK = threading.Lock()


def folder(root):
    return root / "specs"


def plain(name):
    return re.sub(r"[\s_-]+", "", name).casefold()


def order(value):
    return tuple(int(n) for n in re.findall(r"\d+", value))


def documents(root, title):
    """Version to file. Text placed next to a PDF wins, so a person can supply a better reading."""
    found = {}
    base = folder(root)
    if not base.is_dir() or base.is_symlink():
        return found
    for file in sorted(base.iterdir()):
        match = NAME.match(file.name)
        if not match or plain(match[1]) != plain(title) or file.is_symlink() or not file.is_file():
            continue
        if match[2] not in found or found[match[2]].suffix.lower() == ".pdf":
            found[match[2]] = file
    return found


def pair(root, title, release):
    """The document of this release and the newest one before it."""
    found = documents(root, title)
    older = sorted((v for v in found if order(v) < order(release)), key=order)
    return found.get(release), (older[-1] if older else None), found


@lru_cache(maxsize=256)
def _hash(name, size, modified):
    value = hashlib.sha256()
    with open(name, "rb") as file:
        for block in iter(lambda: file.read(1 << 20), b""):
            value.update(block)
    return value.hexdigest()


def fingerprint(file):
    info = file.stat()
    require(info.st_size <= SIZE, f"{file.name} 파일이 너무 큽니다.")
    return _hash(str(file), info.st_size, info.st_mtime_ns)


def convert(file, command):
    """Run the configured tool without a shell. Its messages may quote the document, so drop them."""
    exe = command[0]
    if not Path(exe).is_absolute():
        exe = shutil.which(exe)
    require(
        exe and Path(exe).is_absolute() and Path(exe).is_file(),
        f"{command[0]} 명령을 찾지 못했습니다. config.toml의 [spec] command를 확인하세요.",
    )
    require(
        Path(exe).suffix.lower() not in {".bat", ".cmd", ".ps1"},
        "[spec] command에는 셸 래퍼 대신 실행 파일을 지정하세요.",
    )
    with tempfile.TemporaryDirectory(prefix="conductor-spec-") as tmp:
        try:
            done = subprocess.run(
                [exe] + [part.replace("{pdf}", str(file)) for part in command[1:]],
                cwd=tmp,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=TIMEOUT,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise Problem(f"{file.name}을 읽는 데 너무 오래 걸립니다.") from exc
        except OSError as exc:
            raise Problem(f"{command[0]} 명령을 실행하지 못했습니다.") from exc
    require(done.returncode == 0, f"{file.name}을 읽지 못했습니다. {command[0]} 종료 코드 {done.returncode}")
    return done.stdout.decode("utf-8-sig", errors="replace")


def text(root, file, command):
    if file.suffix.lower() != ".pdf":
        return read_text(file)
    saved = folder(root) / ".cache" / (digest([fingerprint(file), command])[:24] + ".txt")
    if not saved.is_file():
        require(
            command,
            f"연습 모드에서는 PDF를 읽지 않아요. {file.stem}.txt를 함께 넣어 주세요.",
        )
        atomic(saved, convert(file, command))
    # Universal newlines would keep form feeds, which separate the pages.
    return read_text(saved)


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


def compare(old, new):
    a, before, _ = lines(old)
    b, after, blank = lines(new)
    keys = [[re.sub(r"\s+", "", x) for x, _ in side] for side in (a, b)]
    blocks = []
    for a1, a2, b1, b2 in edits(*keys):
        starts = [HEADING.match(rows[at][0]) for rows, at, end in ((a, a1, a2), (b, b1, b2)) if at < end]
        # A few unchanged lines between two edits belong to the same change, such as table cells.
        if (
            blocks
            and a1 - blocks[-1][1] <= GAP
            and b1 - blocks[-1][3] <= GAP
            and not any(starts)
            and not any(HEADING.match(x) for x, _ in b[blocks[-1][3] : b1])
        ):
            blocks[-1][1], blocks[-1][3] = a2, b2
        elif a1 < a2 and b1 < b2:
            blocks.append([a1, a2, b1, b2])
        else:
            # A run of new or deleted sections is one change per section.
            rows, first, last = (b, b1, b2) if b1 < b2 else (a, a1, a2)
            cuts = [first] + [i for i in range(first + 1, last) if HEADING.match(rows[i][0])] + [last]
            for x, y in zip(cuts, cuts[1:]):
                blocks.append([a1, a1, x, y] if b1 < b2 else [x, y, b1, b1])
    items = []
    for a1, a2, b1, b2 in blocks:
        was, now = [x for x, _ in a[a1:a2]], [x for x, _ in b[b1:b2]]
        if re.sub(r"\s+", "", "".join(was)) == re.sub(r"\s+", "", "".join(now)):
            continue  # Only the line breaks moved.
        side, at = (b, b1) if b2 > b1 else (a, a1)
        head = next((x for x, _ in reversed(side[: at + 1]) if HEADING.match(x)), "")
        items.append(
            {
                "n": len(items) + 1,
                "kind": "added" if not was else "removed" if not now else "changed",
                "heading": head,
                "old_page": a[a1][1] if was else None,
                "page": b[b1][1] if now else None,
                "old": "\n".join(was)[:SIDE],
                "new": "\n".join(now)[:SIDE],
                "before": "\n".join(x for x, _ in side[max(0, at - 2) : at])[:300],
            }
        )
    return {"items": items, "pages": [before, after], "blank": blank}


def locate(root, b, area, release=None):
    title = areas.title(b, area)
    release = b.get("release", "") if release is None else release
    if not title or not release:
        return None
    new, before, found = pair(root, title, release)
    if not new or not before:
        return {"to": release, "from": before, "new": new, "old": None, "path": None}
    old = found[before]
    key = digest([FORMAT, fingerprint(old), fingerprint(new)])[:24]
    return {
        "to": release,
        "from": before,
        "new": new,
        "old": old,
        "id": key,
        "path": folder(root) / ".cache" / (key + ".json"),
    }


@lru_cache(maxsize=64)
def _load(name, modified):
    return decode(read_text(Path(name)))


def result(place):
    if not place or not place["path"] or not place["path"].is_file():
        return None
    return _load(str(place["path"]), place["path"].stat().st_mtime_ns)


def build(root, b, area, command):
    """Read both documents. Call this outside a record transaction, because a PDF takes seconds."""
    place = locate(root, b, area)
    require(place, "사양 버전을 먼저 적으세요.")
    title = areas.title(b, area)
    require(place["new"], f"작업 폴더의 specs에 {title} {place['to']}.pdf를 넣어 주세요.")
    require(place["old"], f"비교할 이전 버전의 {title} PDF를 작업 폴더의 specs에 넣어 주세요.")
    with LOCK:
        if not result(place):
            raw = [text(root, place[k], command) for k in ("old", "new")]
            for file, value in zip((place["old"], place["new"]), raw):
                require(
                    len(re.sub(r"\s", "", value)) >= 20,
                    f"{file.name}에서 글자를 찾지 못했습니다. 그림으로만 된 문서인지 확인하세요.",
                )
            atomic(place["path"], encode(compare(*raw)) + "\n")
    return place, result(place)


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


def skipped(b, area, key):
    note = next((a.get("skipped") for a in areas.book(b) if a["id"] == area), None) or {}
    return note.get("items", []) if note.get("id") == key else []


def skip(root, b, area, key, picked, off):
    areas.check(b, area)
    place = locate(root, b, area) if area else None
    data = result(place)
    require(data and place["id"] == key, "변경점을 다시 확인하세요.")
    known = {i["n"] for i in data["items"]}
    require(isinstance(picked, list) and picked and set(picked) <= known, "변경 번호를 확인하세요.")
    now = set(skipped(b, area, key))
    now = now | set(picked) if off else now - set(picked)
    next(a for a in areas.book(b) if a["id"] == area)["skipped"] = {"id": key, "items": sorted(now)}


def status(root, b):
    """Counts only. The document text never goes into the state that the page polls."""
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
            done = set(assigned(b, area["id"], place["to"])) | set(
                skipped(b, area["id"], place["id"])
            )
            row.update(
                state="read",
                total=len(data["items"]),
                left=sum(i["n"] not in done for i in data["items"]),
            )
        else:
            row["state"] = "unread" if place["old"] else "alone" if place["new"] else "missing"
        summary[area["id"]] = row
    return summary


def view(b, area, place, data):
    owners = assigned(b, area, place["to"])
    off = skipped(b, area, place["id"])
    return {
        "id": place["id"],
        "from": place["from"],
        "to": place["to"],
        "pages": data["pages"],
        "blank": data["blank"],
        "items": [
            {**i, "tasks": owners.get(i["n"], []), "skipped": i["n"] in off} for i in data["items"]
        ],
    }


def for_coordinator(root, b, area, request):
    """The changes asked about, otherwise those nobody has taken yet, within a size limit."""
    place = locate(root, b, area) if area else None
    data = result(place)
    if not data:
        return None
    rows = view(b, area, place, data)["items"]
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
    }


def for_task(root, b, task):
    """The exact wording of the changes that a thread's basis names."""
    feature = next(f for f in b["features"] if f["id"] == task["feature"])
    wanted = set(numbers(task["source"]))
    if not wanted or not feature.get("area") or not feature.get("release"):
        return None
    data = result(locate(root, b, feature["area"], feature["release"]))
    return [i for i in data["items"] if i["n"] in wanted] if data else None
