"""Where this computer keeps the documents. An in-house AI fills in connect.toml; this checks it.

Conductor cannot know a company's folders. So the place is data, the answer to a wrong place is a
short code, and the same check works for a person, for an AI on that computer, and for the screen.
"""

from __future__ import annotations

import re
import subprocess
import sys
import time
from pathlib import Path

try:
    import tomllib
except ImportError:
    from .vendor import tomli as tomllib

from .common import BASE, Problem, atomic, read_text, require

FILE = "connect.toml"
GUIDE = "CONNECT.md"
# Used while nothing is written: a folder per version, or the version in the file name.
DEFAULT = ("specs/{version}/{name}.pdf", "specs/{name} {version}.pdf")
LIMIT = 5000
KEEP = 3.0  # Seconds. A folder elsewhere may be a slow network drive, and the page asks often.
HOLE = re.compile(r"\{([^{}]*)\}")
_seen = {}


def load(root):
    file = root / FILE
    if not file.is_file():
        return {}
    try:
        data = tomllib.loads(read_text(file))
    except (ValueError, RecursionError) as exc:
        raise Problem(f"{FILE} 형식 오류입니다. TOML 문법을 확인하세요.") from exc
    require(
        set(data) <= {"spec"} and isinstance(data.get("spec", {}), dict),
        f"{FILE}에는 [spec]만 적을 수 있습니다.",
    )
    spec = data.get("spec", {})
    require(
        set(spec) <= {"path"} and isinstance(spec.get("path", ""), str),
        f"{FILE}의 [spec]에는 path만 적으세요.",
    )
    return data


def patterns(root):
    path = load(root).get("spec", {}).get("path", "").strip()
    return (path,) if path else DEFAULT


def split(root, pattern):
    """The fixed folder to begin in, and one expression for each name below it."""
    holes = HOLE.findall(pattern)
    require(
        set(holes) == {"name", "version"} and "{" not in HOLE.sub("", pattern),
        "경로에는 {name}과 {version}을 모두 적으세요. 다른 이름은 쓸 수 없습니다.",
    )
    path = Path(pattern.replace("\\", "/"))
    parts = list(path.parts[1:] if path.is_absolute() else path.parts)
    base = Path(path.anchor) if path.is_absolute() else root
    require(".." not in parts, "경로에 ..을 쓰지 말고 전체 경로를 적으세요.")
    while parts and "{" not in parts[0] and "*" not in parts[0]:
        base = base / parts.pop(0)
    used, found = set(), []
    for i, part in enumerate(parts):
        last = i == len(parts) - 1
        ending = ""
        if last and part.lower().endswith(".pdf"):  # A text file beside a PDF is a better reading.
            part, ending = part[:-4], r"\.(?:pdf|txt|md)"
        text = ""
        for piece in re.split(r"(\{name\}|\{version\}|\*|[\s_-]+)", part):
            if piece in ("{name}", "{version}"):
                key = piece[1:-1]
                shape = r".+?" if key == "name" else r"\d+(?:\.\d+)+"
                lead = "[vV]?" if key == "version" else ""
                text += lead + (f"(?P={key})" if key in used else f"(?P<{key}>{shape})")
                used.add(key)
            elif piece == "*":
                text += ".*?"
            else:
                text += r"[\s_-]*" if piece and not piece.strip(" \t_-") else re.escape(piece)
        found.append((text + ending, last))
    return base, found


def walk(base, parts, got):
    """Follow the pattern down. Names found in a folder above count for the names below."""
    (text, last), rest = parts[0], parts[1:]
    for key, value in got.items():
        text = text.replace(f"(?P={key})", re.escape(value))
    shape = re.compile(text, re.IGNORECASE)
    try:
        entries = sorted(base.iterdir())[:LIMIT]
    except OSError:
        return
    for entry in entries:
        match = None if entry.name.startswith(".") else shape.fullmatch(entry.name)
        if not match or entry.is_symlink():
            continue
        now = {**got, **match.groupdict()}
        if last and entry.is_file():
            yield now["name"], now["version"], entry
        elif not last and entry.is_dir():
            yield from walk(entry, rest, now)


def files(root, pattern):
    base, parts = split(root, pattern)
    inside = root in (base, *base.parents)
    key = (str(root), pattern)
    if not inside and key in _seen and time.monotonic() - _seen[key][0] < KEEP:
        return _seen[key][1]
    found = list(walk(base, parts, {})) if base.is_dir() and not base.is_symlink() else []
    if not inside:
        _seen[key] = (time.monotonic(), found)
    return found


def documents(root):
    """Every specification found, as (name, version, file)."""
    return [row for pattern in patterns(root) for row in files(root, pattern)]


def example(root, name, version):
    """The place where a missing document should go, in the words of this computer."""
    pattern = patterns(root)[0].replace("\\", "/")
    return pattern.replace("{name}", name).replace("{version}", version)


def check(root, titles=(), release=""):
    """Rows of (O or X, code, words). Codes carry nothing from the documents."""
    from . import specs

    try:
        wanted = patterns(root)
        bases = [split(root, p)[0] for p in wanted]
    except Problem as exc:
        return [("X", "SPEC-FORMAT", str(exc))]
    if not any(b.is_dir() for b in bases):
        return [("X", "SPEC-FOLDER", "사양 폴더를 찾지 못했습니다. · " + str(bases[0]))]
    found = documents(root)
    if not found:
        return [("X", "SPEC-EMPTY", "경로 모양에 맞는 파일이 없습니다. · " + " 또는 ".join(wanted))]
    versions = sorted({v for _, v, _ in found}, key=specs.order)
    names = sorted({n for n, _, _ in found}, key=str.casefold)
    rows = [
        ("O", "SPEC", f"문서 {len(names)}개, 버전 {len(versions)}개 · " + ", ".join(names[:12])),
        ("O", "SPEC-VERSIONS", ", ".join(versions[-12:])),
    ]
    if len(versions) < 2:
        rows[1] = ("X", "SPEC-VERSIONS", "비교하려면 버전이 두 개 이상 필요합니다. · " + versions[0])
    for title in titles:
        own = [v for n, v, _ in found if specs.plain(n) == specs.plain(title)]
        good = release in own if release else bool(own)
        rows.append(
            ("O", "SPEC-NAME", f"{title} {release}".strip())
            if good
            else ("X", "SPEC-NAME", f"{title} {release} 문서가 없습니다. 코디네이터 이름과 파일 이름을 맞추세요.")
        )
    return rows


def prepare(root):
    """Put the two files beside the records, without touching what somebody already wrote."""
    for name in (FILE, GUIDE):
        if not (root / name).exists():
            atomic(root / name, read_text(BASE / "templates" / name))


def line(root):
    words = [sys.executable, str(BASE / "conductor.py"), "-w", str(root), "connect"]
    return subprocess.list2cmdline(words)


def request(root):
    """What the person gives to the in-house AI. Nothing else needs explaining."""
    return (
        "사내 사양 폴더를 Conductor에 연결해 줘.\n\n"
        f"1. 이 명령을 실행해.\n{line(root)}\n"
        f"2. {root / GUIDE}를 읽고 그대로 따라 줘.\n"
        "3. 명령을 다시 실행해 모두 O가 나오면 무엇을 연결했는지 짧게 알려 줘."
    )


def command(root):
    from . import areas, records

    with records.transaction(root) as (b, _):
        titles = [a["title"] for a in areas.book(b)]
        release = b.get("release", "")
        prepare(root)
    rows = check(root, titles, release)
    for state, code, words in rows:
        print(f"{state} {code} · {words}")
    bad = any(state == "X" for state, _, _ in rows)
    print("안내 · " + str(root / GUIDE))
    print("고칠 파일 · " + str(root / FILE))
    print("연결되지 않은 항목이 있습니다." if bad else "모두 연결되었습니다.")
    return 1 if bad else 0
