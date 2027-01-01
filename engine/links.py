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

from .common import BASE, Problem, atomic, digest, read_text, relative, require, tag

FILE = "connect.toml"
GUIDE = "CONNECT.md"
# Used while nothing is written: a folder per version, or the version in the file name.
DEFAULT = ("specs/{version}/{name}.pdf", "specs/{name} {version}.pdf")
LIMIT = 5000
KEEP = 3.0  # Seconds. A folder elsewhere may be a slow network drive, and the page asks often.
HOLE = re.compile(r"\{([^{}]*)\}")
FOLDER = "connect"  # Adapters live here and nowhere else, so a person knows what may be started.
SCRIPTS = ("build", "sil", "t32")
WRITERS = ("tc", "t32")  # What an AI writes from a guide and examples.
NAMES = {"tc": "TC", "build": "빌드", "sil": "SIL", "t32": "T32"}
KEYS = {
    "spec": {"path"},
    "tc": {"guide", "examples", "file"},
    "build": {"script", "minutes"},
    "sil": {"script", "minutes"},
    "t32": {"script", "minutes", "guide", "examples", "file"},
}
BIG = 20 * 1024 * 1024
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
        set(data) <= {*KEYS, "references"} and all(isinstance(v, dict) for v in data.values()),
        f"{FILE}에는 {', '.join(KEYS)}, references만 적을 수 있습니다.",
    )
    for name, part in data.items():
        if name == "references":
            for key, row in part.items():
                tag(key)
                require(
                    isinstance(row, dict)
                    and set(row) <= {"title", "path"}
                    and all(isinstance(v, str) for v in row.values()),
                    f"{FILE}의 [references.{key}]에는 title과 path만 적으세요.",
                )
            continue
        require(set(part) <= KEYS[name], f"{FILE}의 [{name}]에는 {', '.join(sorted(KEYS[name]))}만 적으세요.")
        for key, value in part.items():
            good = (
                type(value) is int and 1 <= value <= 1440
                if key == "minutes"
                else isinstance(value, list) and len(value) <= 12 and all(isinstance(v, str) for v in value)
                if key == "examples"
                else isinstance(value, str)
            )
            require(good, f"{FILE}의 [{name}] {key} 값을 확인하세요.")
    return data


def has(data, kind):
    """Connected means that somebody filled it in. Whether it works is for check() to say."""
    part = data.get(kind, {})
    return bool((part.get("guide") or part.get("examples")) if kind == "tc" else part.get("script"))


def connected(data):
    return [k for k in ("tc", *SCRIPTS) if has(data, k)]


def script(root, data, kind):
    """The adapter of one kind and a fingerprint of everything of ours that it can run."""
    name = data.get(kind, {}).get("script", "").strip().replace("\\", "/")
    base = root / FOLDER
    require(name, f"[{kind}] script가 비어 있습니다.")
    require(
        name.startswith(FOLDER + "/") and name.endswith(".py"),
        f"[{kind}] script는 {FOLDER} 폴더의 .py 파일이어야 합니다.",
    )
    relative(name)
    file = root / name
    require(file.is_file() and file.resolve() == file, f"{name} 파일이 없습니다.")
    others = {data.get(k, {}).get("script", "").strip().replace("\\", "/") for k in SCRIPTS} - {name}
    shared = [
        f
        for f in sorted(base.rglob("*.py"))
        if f != file and f.is_file() and f.relative_to(root).as_posix() not in others
    ]
    texts = {f.relative_to(root).as_posix(): read_text(f) for f in [file, *shared]}
    return file, digest(texts), texts


def place(root, value):
    path = Path(value.strip().replace("\\", "/"))
    return path if path.is_absolute() else root / path


def teaching(root, data, kind):
    """The guide and the example files for a writer. Missing ones are a problem, not a gap."""
    part = data.get(kind, {})
    found = {"guide": [], "examples": []}
    for key, values in (("guide", [part.get("guide", "")]), ("examples", part.get("examples", []))):
        for value in values:
            if not value.strip():
                continue
            file = place(root, value)
            require(file.is_file() and file.stat().st_size <= BIG, f"{file.name} 파일을 찾지 못했습니다.")
            found[key].append(file)
    return found


def output(data, kind, module):
    """Where the writer puts its result, such as {module}_tc.yaml. Empty leaves the name to the guide."""
    name = data.get(kind, {}).get("file", "").strip().replace("\\", "/")
    if not name:
        return ""
    require(
        set(HOLE.findall(name)) <= {"module"} and "{" not in HOLE.sub("", name),
        f"[{kind}] file에는 {{module}}만 쓸 수 있습니다.",
    )
    return relative(name.replace("{module}", module))


def references(root, data, title, release):
    """Files of each database that belong to this document and version, as (key, title, [file])."""
    from . import specs

    result = []
    for key, row in data.get("references", {}).items():
        pattern = row.get("path", "").strip()
        if not pattern:
            continue
        rows = files(root, pattern, need=())
        if "{version}" in pattern:
            rows = [r for r in rows if r[1] == release]
        if "{name}" in pattern:
            rows = [r for r in rows if specs.plain(r[0]) == specs.plain(title)]
        best = {}
        for _, _, file in rows:  # A text file beside a PDF is a better reading of it.
            old = best.get(file.stem)
            if not old or old.suffix.lower() == ".pdf":
                best[file.stem] = file
        result.append((key, row.get("title", "").strip() or key, [best[k] for k in sorted(best)][:12]))
    return result


def patterns(root):
    path = load(root).get("spec", {}).get("path", "").strip()
    return (path,) if path else DEFAULT


def split(root, pattern, need=("name", "version")):
    """The fixed folder to begin in, and one expression for each name below it."""
    holes = HOLE.findall(pattern)
    require(
        set(need) <= set(holes) <= {"name", "version"} and "{" not in HOLE.sub("", pattern),
        "경로에는 {name}과 {version}을 모두 적으세요. 다른 이름은 쓸 수 없습니다."
        if need
        else "경로에는 {name}과 {version}만 쓸 수 있습니다.",
    )
    path = Path(pattern.replace("\\", "/"))
    parts = list(path.parts[1:] if path.is_absolute() else path.parts)
    base = Path(path.anchor) if path.is_absolute() else root
    require(".." not in parts, "경로에 ..을 쓰지 말고 전체 경로를 적으세요.")
    while len(parts) > 1 and "{" not in parts[0] and "*" not in parts[0]:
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
            yield now.get("name", ""), now.get("version", ""), entry
        elif not last and entry.is_dir():
            yield from walk(entry, rest, now)


def files(root, pattern, need=("name", "version")):
    base, parts = split(root, pattern, need)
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


def check_spec(root, titles, release):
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


def check_references(root, data, titles, release):
    from . import sources

    rows = []
    for key, row in data.get("references", {}).items():
        code, name = "REF-" + key.upper(), row.get("title", "").strip() or key
        pattern = row.get("path", "").strip()
        if not pattern:
            rows.append(("-", code, name + " · 연결하지 않음"))
            continue
        try:
            every = files(root, pattern, need=())
            if not every:
                rows.append(("X", code + "-EMPTY", f"{name} · 경로 모양에 맞는 파일이 없습니다. · {pattern}"))
                continue
            bad = None
            for title in titles or ("",):
                found = references(root, {"references": {key: row}}, title, release)[0][2]
                if not found and (release or "{version}" not in pattern):
                    bad = ("X", code + "-VERSION", f"{name} · {title} {release}에 맞는 파일이 없습니다.")
                for file in found:
                    if file.suffix.lower() != ".pdf":  # A PDF is read once, when a thread needs it.
                        sources.text(root, file, None)
            rows.append(bad or ("O", code, f"{name} · 파일 {len(every)}개"))
        except (Problem, OSError) as exc:
            rows.append(("X", code + "-READ", f"{name} · {exc if isinstance(exc, Problem) else '읽을 수 없습니다.'}"))
    return rows


def check_writer(root, data, kind):
    try:
        found = teaching(root, data, kind)
        where = output(data, kind, "Module")
    except Problem as exc:
        return [("X", kind.upper() + "-FILE", str(exc))]
    if not found["guide"]:
        return [("X", kind.upper() + "-GUIDE", "지침 문서를 guide에 적으세요.")]
    if not found["examples"]:
        return [("X", kind.upper() + "-EXAMPLE", "형식을 보여 줄 예시 파일을 examples에 적으세요.")]
    return [("O", kind.upper(), f"지침 1개, 예시 {len(found['examples'])}개" + (f" · {where}" if where else ""))]


def check(root, titles=(), release=""):
    """Rows of (O, X or -, code, words). Codes carry nothing from the documents."""
    try:
        data = load(root)
    except Problem as exc:
        return [("X", "FORMAT", str(exc))]
    rows = check_spec(root, titles, release) + check_references(root, data, titles, release)
    rows += check_writer(root, data, "tc") if has(data, "tc") else [("-", "TC", "연결하지 않음")]
    for kind in SCRIPTS:
        code = kind.upper()
        if not has(data, kind):
            rows.append(("-", code, "연결하지 않음"))
            continue
        if kind == "t32":
            rows += [r for r in check_writer(root, data, kind) if r[0] == "X"]
        try:
            file, _, texts = script(root, data, kind)
            for name, text in texts.items():
                compile(text, name, "exec")
            rows.append(("O", code, file.name))
        except Problem as exc:
            rows.append(("X", code + "-SCRIPT", str(exc)))
        except (SyntaxError, ValueError):
            rows.append(("X", code + "-SCRIPT", "스크립트의 Python 문법을 확인하세요."))
    return rows


def prepare(root):
    """Put the settings and the guide beside the records. Only the guide follows a new Conductor."""
    for name in (FILE, GUIDE):
        text = read_text(BASE / "templates" / name).replace("{{BASE}}", str(BASE))
        if not (root / name).exists() or (name == GUIDE and read_text(root / name) != text):
            atomic(root / name, text)
    (root / FOLDER).mkdir(exist_ok=True)


def line(root):
    words = [sys.executable, str(BASE / "conductor.py"), "-w", str(root), "connect"]
    return subprocess.list2cmdline(words)


def request(root, trouble=""):
    """What the person gives to the in-house AI. Nothing else needs explaining."""
    return (
        (trouble or "사내 자료와 스크립트를 Conductor에 연결해 줘.") + "\n\n"
        f"1. 이 명령을 실행해.\n{line(root)}\n"
        f"2. {root / GUIDE}를 읽고 그대로 따라 줘.\n"
        "3. 명령을 다시 실행해 X가 없으면 무엇을 연결했는지 짧게 알려 줘."
    )


def status(root):
    """The check with what it needs to know about this workspace."""
    from . import areas, records

    with records.transaction(root) as (b, _):
        titles = [a["title"] for a in areas.book(b)]
        release = b.get("release", "")
        prepare(root)
    return check(root, titles, release)


def command(root, kind=None):
    rows = status(root)
    if kind:  # Run an adapter once, so that the AI that wrote it can see its own mistakes.
        from . import verify

        rows = [r for r in rows if r[1].startswith(kind.upper())]
        if not any(r[0] == "X" for r in rows):
            rows.append(verify.rehearse(root, kind))
    for state, code, words in rows:
        print(f"{state} {code} · {words}")
    bad = any(state == "X" for state, _, _ in rows)
    print("안내 · " + str(root / GUIDE))
    print("고칠 파일 · " + str(root / FILE))
    print("고칠 항목이 있습니다." if bad else "X가 없습니다.")
    return 1 if bad else 0
