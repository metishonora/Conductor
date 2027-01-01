"""Read a PDF with pdfcraft-cli: its words, the lines struck through them, and changed drawings.

A strikethrough is a line drawn over text. Text extraction loses it and would report a deleted
requirement as valid. So every page is also drawn, and each text line is checked for such a line.
"""

from __future__ import annotations

import base64
import difflib
import itertools
import math
import re
import shutil
import subprocess
import threading
import time
import unicodedata
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .common import Problem, decode, encode, require
from .launch import scratch

DPI = 120
VIEW_DPI = 110
CELL = 8
STEP = 10  # Seconds of work in one request, so that the page can show progress.
INK = 50
TIMEOUT = 300
IMAGE = 40 * 1024 * 1024


def launch(tool, args, file):
    """Run the tool without a shell. Its messages may quote the document, so drop them."""
    exe = tool if Path(tool).is_absolute() else shutil.which(tool)
    require(
        exe and Path(exe).is_absolute() and Path(exe).is_file(),
        f"{Path(tool).name} 명령을 찾지 못했습니다. config.toml의 [spec] tool에 실행 파일 경로를 적으세요.",
    )
    require(
        Path(exe).suffix.lower() not in {".bat", ".cmd", ".ps1"},
        "[spec] tool에는 셸 래퍼 대신 실행 파일을 지정하세요.",
    )
    with scratch("conductor-pdf-") as tmp:
        try:
            done = subprocess.run(
                [exe, *args],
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
            raise Problem("PDF 도구를 실행하지 못했습니다. [spec] tool을 확인하세요.") from exc
    require(
        done.returncode == 0,
        f"{file.name}을 읽지 못했습니다. {Path(tool).name} {args[0]} 종료 코드 {done.returncode}",
    )
    return done.stdout


def draw(tool, file, number, dpi, suffix):
    with scratch("conductor-page-") as tmp:
        out = Path(tmp) / ("page" + suffix)
        launch(
            tool,
            ["render", str(file), "--page", str(number), "--dpi", str(dpi), "--out", str(out)],
            file,
        )
        require(
            out.is_file() and 0 < out.stat().st_size <= IMAGE,
            f"{file.name} {number}쪽을 그리지 못했습니다.",
        )
        return out.read_bytes()


def picture(tool, file, number):
    raw = draw(tool, file, number, VIEW_DPI, ".png")
    require(raw.startswith(b"\x89PNG"), "쪽 그림 형식을 읽지 못했습니다.")
    return "data:image/png;base64," + base64.b64encode(raw).decode("ascii")


def squeeze(value):
    return re.sub(r"\s+", "", value)


def words(tool, file):
    """Per page: positioned lines. A page whose positions miss some of its text is marked unsure."""
    raw = launch(tool, ["text", str(file)], file).decode("utf-8-sig", errors="replace")
    plain = raw.split("\f")
    if len(plain) > 1 and not plain[-1].strip():
        plain.pop()
    require(1 <= len(plain) <= 5000, "PDF 쪽 수를 확인하세요.")
    steps = [{"tool": "doc_open", "args": {"path": str(file)}}]
    steps += [
        {"tool": "text_lines", "args": {"doc": 1, "page": n}} for n in range(1, len(plain) + 1)
    ]
    with scratch("conductor-script-") as tmp:
        script = Path(tmp) / "steps.json"
        script.write_text(encode(steps), encoding="utf-8")
        found = decode(
            launch(tool, ["run", "--script", str(script), "--report"], file).decode(
                "utf-8-sig", errors="replace"
            )
        )
    try:
        require(found["ok"] is True, "글자 위치를 읽지 못했습니다.")
        listed = [step["result"][0]["lines"] for step in found["steps"][1:]]
        pages = [
            [
                {"text": str(x["text"]).strip(), "rect": [float(v) for v in x["rect"]]}
                for x in lines
                if str(x["text"]).strip()
            ]
            for lines in listed
        ]
        require(len(pages) == len(plain), "글자 위치를 읽지 못했습니다.")
        for lines in pages:
            for line in lines:
                box = line["rect"]
                require(
                    len(box) == 4 and all(math.isfinite(v) for v in box)
                    and box[0] <= box[2] and box[1] <= box[3],
                    "PDF의 글자 위치를 확인하세요.",
                )
    except (KeyError, IndexError, TypeError, ValueError, OverflowError) as exc:
        raise Problem("글자 위치 형식이 다릅니다. pdfcraft-cli 버전을 확인하세요.") from exc
    result = []
    for lines, text in zip(pages, plain):
        every = Counter(squeeze(text))
        placed = Counter(squeeze("".join(x["text"] for x in lines)))
        unsure = sum((every - placed).values()) > max(3, 0.03 * sum(every.values()))
        if unsure:
            lines = [{"text": x.strip(), "rect": None} for x in text.split("\n") if x.strip()]
        result.append({"lines": lines, "unsure": unsure})
    return result


def pixels(raw):
    head, _, body = raw.partition(b"ENDHDR\n")
    fields = dict(x.split(None, 1) for x in head.decode("ascii", "replace").splitlines()[1:] if " " in x)
    try:
        width, height, depth = (int(fields[k]) for k in ("WIDTH", "HEIGHT", "DEPTH"))
    except (KeyError, ValueError):
        width = height = depth = 0
    require(
        raw.startswith(b"P7") and depth == 4 and width and len(body) == width * height * depth,
        "쪽 그림 형식을 읽지 못했습니다. pdfcraft-cli 버전을 확인하세요.",
    )
    return width, height, body


def runs(image, rect, text):
    """Unbroken level strokes through the middle of a text line, as pixel ranges."""
    width, height, body = image
    scale = DPI / 72
    x0, y0, x1, y1 = (round(v * scale) for v in rect)
    x0, x1, y0, y1 = max(0, x0), min(width, x1), max(0, y0), min(height, y1)
    tall = y1 - y0
    if tall < 6 or x1 - x0 < 3 or (len(text) > 1 and tall > 4 * (x1 - x0)):
        return [], x0, x1
    seen = Counter()
    for y in range(y0, y1, 2):
        row = body[(y * width + x0) * 4 : (y * width + x1) * 4]
        seen.update(row[i : i + 3] for i in range(0, len(row), 12))
    paper = seen.most_common(1)[0][0]
    shortest = 0.4 * (x1 - x0) / (sum(map(weight, text)) or 1)
    rows = []
    for y in range(y0, y1):
        row = body[(y * width + x0) * 4 : (y * width + x1) * 4]
        rows.append(
            [
                abs(r - paper[0]) > INK or abs(g - paper[1]) > INK or abs(b - paper[2]) > INK
                for r, g, b in zip(row[0::4], row[1::4], row[2::4])
            ]
        )
    inked = [y for y, row in enumerate(rows) if any(row)]
    if not inked:
        return [], x0, x1
    top, deep = inked[0], inked[-1] + 1 - inked[0]
    band = rows[top + int(deep * 0.36) : top + int(deep * 0.72) + 1]
    found = []
    full = 0
    for row in band:
        begin = None
        for x, dark in enumerate([*row, False]):
            if dark and begin is None:
                begin = x
            elif not dark and begin is not None:
                if x - begin >= shortest:
                    found.append((x0 + begin, x0 + x))
                    full += x - begin > 0.9 * (x1 - x0)
                begin = None
    if full > 0.6 * len(band):
        return [], x0, x1  # A filled box, not a line.
    return found, x0, x1


def weight(char):
    """Roughly how wide a character is, in ems."""
    if unicodedata.east_asian_width(char) in "WF":
        return 1.0
    if char.isspace():
        return 0.27
    if char in "iljtfrI.,:;|'!()[]-":
        return 0.33
    return 0.85 if char in "mwMW" else 0.67 if char.isupper() else 0.55


def level(char):
    """The shape has a level stroke of its own, so a short stroke proves nothing."""
    code = ord(char) - 0xAC00
    if 0 <= code < 11172:
        return 8 <= code // 28 % 21 <= 19  # From ㅗ to ㅢ.
    return not char.isalnum() or char in "4AEFGHTefgtzㅡㅗㅜ"


def kind(char):
    if char.isdigit():
        return "digit"
    return "latin" if char.isascii() and char.isalpha() else "other" if char.isalpha() else char


def strike(text, found, x0, x1):
    """Wrap crossed text in ~~ ~~, and tell whether it is certain.

    Character positions are estimated from their widths.
    """
    text = text.replace("~~", "~ ~")
    if not found:
        return text, True
    size = len(text)
    em = (x1 - x0) / (sum(map(weight, text)) or 1)
    edges = [float(x0)]
    for char in text:
        edges.append(edges[-1] + em * weight(char))
    border = [
        i in (0, size) or kind(text[i - 1]) != kind(text[i]) for i in range(size + 1)
    ]

    def near(x):  # Estimates are off by a little, so prefer the edge of a word or number.
        return min(range(size + 1), key=lambda i: abs(edges[i] - x) + (0 if border[i] else 0.4 * em))

    crossed = [False] * size
    sure = True
    for a, b in found:
        i, j = near(a), near(b)
        part = text[i:j]
        if not any(map(str.isalnum, part)):
            continue
        if len(part) == 1 and part.isascii() and not level(part):
            cell = em * weight(part)
            enough = b - a >= (cell if size > 1 else 0.95 * cell - 1)
            if enough and size > 1:
                sure = sure and not part.isdigit()
                enough = False  # One crossed letter looks much like the letter itself.
        elif all(map(level, part)):
            enough = b - a >= 2.4 * em  # Strokes of two such letters may touch.
        elif len(part) == 2 and part.isascii() and part.isalpha() and not (border[i] and border[j]):
            # Two narrow joined glyphs inside a word can share a short horizontal stroke.
            enough = b - a >= em
        else:
            enough = b - a >= min(1.15 * em, 0.85 * (edges[j] - edges[i]))
        if enough:
            crossed[i:j] = [True] * (j - i)
            sure = sure and border[i] and border[j]
    for i in range(1, size - 1):  # Join words crossed by separate lines.
        if text[i].isspace() and crossed[i - 1] and crossed[i + 1]:
            crossed[i] = True
    out = ""
    for on, group in itertools.groupby(zip(crossed, text), key=lambda x: x[0]):
        piece = "".join(c for _, c in group)
        if on and piece.strip():
            lead = piece[: len(piece) - len(piece.lstrip())]
            piece = lead + "~~" + piece.strip() + "~~" + piece[len(piece.rstrip()) :]
        out += piece
    return out, sure


def mark(image, lines):
    """The lines with crossed text marked, and whether some of it needs a person's eye."""
    marked, doubt = [], False
    for line in lines:
        if line["rect"] is None:
            marked.append(line["text"].replace("~~", "~ ~"))
            continue
        found, x0, x1 = runs(image, line["rect"], line["text"])
        text, sure = strike(line["text"], found, x0, x1)
        marked.append(text)
        doubt = doubt or not sure
    return marked, doubt


def rows(lines, marked):
    """Pieces on one visual row, such as table cells, become one line."""
    result = []
    last = None
    for line, text in zip(lines, marked):
        box = line["rect"]
        if (
            last
            and box
            and abs((box[1] + box[3]) - (last[1] + last[3])) < 0.5 * (last[3] - last[1])
            and box[0] >= last[2] - 2
        ):
            result[-1] += " " + text
        else:
            result.append(text)
        last = box
    return re.sub(r"~~(\s*)~~", r"\1", "\n".join(result)) if result else ""


def cells(old, new, lines):
    """Grid cells outside the text that differ visibly, or None when the page size changed."""
    w, h, a = old
    if (w, h) != new[:2]:
        return None
    b = new[2]
    found = set()
    span = CELL * 4
    for y in range(h):
        at = y * w * 4
        if a[at : at + w * 4] == b[at : at + w * 4]:
            continue
        for x in range(0, w * 4, span):
            p, q = a[at + x : at + min(x + span, w * 4)], b[at + x : at + min(x + span, w * 4)]
            if p != q and max(abs(i - j) for i, j in zip(p, q)) > INK:
                found.add((y // CELL, x // span))
    scale = DPI / 72 / CELL
    for line in lines:
        if line["rect"]:
            x0, y0, x1, y1 = (v * scale for v in line["rect"])
            over = 1 + y1 - y0  # A strike often runs a little past its text.
            found = {
                c for c in found if not (y0 - 1 < c[0] < y1 + 1 and x0 - over < c[1] < x1 + over)
            }
    return found


def same_pages(old, new):
    """Pages with the same words, matched in order. Their drawings can be laid side by side."""
    def key(page):
        # A running header can have several separately positioned fragments.
        text = rows(page["lines"], [item["text"] for item in page["lines"]]).splitlines()
        edge = squeeze("".join(text[:2] + text[-2:]))
        return re.sub(r"\d+", "#", edge) + "|" + squeeze("".join(text[2:-2]))

    sides = [
        [key(page) for page in book]
        for book in (old, new)
    ]
    matcher = difflib.SequenceMatcher(None, *sides, autojunk=False)
    return [
        (i + k, j + k) for i, j, size in matcher.get_matching_blocks() for k in range(size)
    ]


class Reader:
    """Read two documents in slices. Leaving the screen stops it, and coming back continues."""

    def __init__(self):
        self.lock = threading.Lock()
        self.key = None
        self.job = None

    def step(self, key, tool, old, new):
        """Return progress, or the finished reading once every page was seen."""
        with self.lock:
            if self.key != key:
                self.job = self.open(tool, old, new)
                self.key = key
            job = self.job
            until = time.monotonic() + STEP
            with ThreadPoolExecutor(4) as pool:
                while job["left"] and time.monotonic() < until:
                    batch, rest = job["left"][:8], job["left"][8:]
                    for unit, value in zip(batch, pool.map(lambda u: self.look(job, u), batch)):
                        job["seen"][unit] = value
                    job["left"] = rest
            if job["left"]:
                return {"done": len(job["seen"]), "total": len(job["seen"]) + len(job["left"])}, None
            self.key = self.job = None
            return None, self.finish(job)

    @staticmethod
    def open(tool, old, new):
        books = [words(tool, file) if file and file.suffix.lower() == ".pdf" else None for file in (old, new)]
        same = same_pages(*books) if all(books) else []
        paired = [{p[side] for p in same} for side in (0, 1)]
        left = list(same)
        for side, book in enumerate(books):
            for n in range(len(book or [])):
                if n not in paired[side]:
                    left.append((n, None) if side == 0 else (None, n))
        return {"tool": tool, "files": (old, new), "books": books, "left": left, "seen": {}}

    @staticmethod
    def look(job, unit):
        images, marked = [], []
        for side, n in enumerate(unit):
            if n is None:
                images.append(None)
                marked.append(None)
                continue
            image = pixels(draw(job["tool"], job["files"][side], n + 1, DPI, ".pam"))
            images.append(image)
            page = job["books"][side][n]
            text, doubt = mark(image, page["lines"])
            page["unsure"] = page["unsure"] or doubt
            marked.append(text)
        grid = None
        if None not in unit:
            lines = job["books"][0][unit[0]]["lines"] + job["books"][1][unit[1]]["lines"]
            found = cells(*images, lines)
            grid = "size" if found is None else found
        return marked, grid

    @staticmethod
    def finish(job):
        texts, unsure = [], []
        for side, book in enumerate(job["books"]):
            if book is None:
                texts.append(None)
                unsure.append([])
                continue
            marks = {unit[side]: v[0][side] for unit, v in job["seen"].items() if unit[side] is not None}
            texts.append("\f".join(rows(p["lines"], marks[n]) + "\n" for n, p in enumerate(book)))
            unsure.append([n + 1 for n, p in enumerate(book) if p["unsure"]])
        pairs = {u: v[1] for u, v in job["seen"].items() if None not in u}
        counts = Counter(c for grid in pairs.values() if grid != "size" for c in grid)
        # Differences on most pages come from the page template, such as a version in the header.
        often = {c for c, n in counts.items() if len(pairs) >= 4 and n >= 0.5 * len(pairs)}
        drawn = [
            [u[0] + 1, u[1] + 1] for u, grid in sorted(pairs.items()) if grid == "size" or grid - often
        ]
        total = len(job["books"][1] or [])
        checked = {u[1] + 1 for u in pairs}
        return {
            "texts": texts,
            "unsure": unsure,
            "drawn": drawn,
            "checked": len(pairs),
            "unchecked": [n for n in range(1, total + 1) if n not in checked],
        }
