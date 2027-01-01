"""Turn company files into text that every CLI can read, and lay them beside a worker."""

from __future__ import annotations

import re
import shutil
import zipfile
from xml.etree import ElementTree

from . import areas, links, pdf, specs
from .common import Problem, require

FOLDER = "_reference"
SHEETS = (".xlsx", ".xlsm")
MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
LINK = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"


def plain(file):
    raw = file.read_bytes()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", errors="strict")
    require(b"\0" not in raw, f"{file.name} · 글자로 읽을 수 없는 형식입니다.")
    for code in ("utf-8-sig", "cp949"):
        try:
            return raw.decode(code)
        except UnicodeError:
            continue
    raise Problem(f"{file.name} · 글자로 읽을 수 없는 형식입니다.")


def sheet(file):
    """Cells of every sheet, tab separated. Values as stored, so a formula shows its last result."""
    with zipfile.ZipFile(file) as book:
        require(sum(i.file_size for i in book.infolist()) <= 10 * links.BIG, f"{file.name} · 너무 큽니다.")

        def tree(name):
            raw = book.read(name)
            require(b"<!DOCTYPE" not in raw and b"<!ENTITY" not in raw, f"{file.name} · 형식을 확인하세요.")
            return ElementTree.fromstring(raw)

        def words(node):  # Phonetic hints sit beside the text in rPh and are not part of it.
            runs = [node.find(MAIN + "t"), *(r.find(MAIN + "t") for r in node.findall(MAIN + "r"))]
            return "".join(t.text or "" for t in runs if t is not None)

        shared = []
        if "xl/sharedStrings.xml" in book.namelist():
            shared = [words(si) for si in tree("xl/sharedStrings.xml").findall(MAIN + "si")]
        where = {r.get("Id"): r.get("Target") for r in tree("xl/_rels/workbook.xml.rels")}
        lines = []
        for entry in tree("xl/workbook.xml").iter(MAIN + "sheet"):
            target = where[entry.get(LINK)]
            path = target.lstrip("/") if target.startswith("/") else "xl/" + target
            lines.append(f"## {entry.get('name')}")
            for row in tree(path).iter(MAIN + "row"):
                cells = {}
                for at, cell in enumerate(row.findall(MAIN + "c")):
                    letters = re.match(r"[A-Z]+", cell.get("r", ""))
                    column = at
                    if letters:
                        column = 0
                        for char in letters[0]:
                            column = column * 26 + ord(char) - 64
                        column -= 1
                    value = cell.find(MAIN + "v")
                    text = value.text or "" if value is not None else ""
                    if cell.get("t") == "s" and text:
                        text = shared[int(text)]
                    elif cell.get("t") == "inlineStr" and cell.find(MAIN + "is") is not None:
                        text = words(cell.find(MAIN + "is"))
                    cells[column] = re.sub(r"\s+", " ", text)
                if any(cells.values()):
                    lines.append("\t".join(cells.get(i, "") for i in range(max(cells) + 1)).rstrip())
    return "\n".join(lines) + "\n"


def text(root, file, tool):
    """A file as text. The reading of a PDF is kept, because drawing it takes long."""
    require(file.stat().st_size <= links.BIG, f"{file.name} · 20 MB를 넘습니다.")
    kind = file.suffix.lower()
    if kind == ".pdf":
        place = {"old": None, "new": file, "cache": specs.folder(root) / ".cache"}
        reader = pdf.Reader()
        while True:
            raw, _, progress = specs.read_pair(place, tool, reader)
            if not progress:
                return raw[1]
    if kind in SHEETS:
        try:
            return sheet(file)
        except (zipfile.BadZipFile, ElementTree.ParseError, KeyError, IndexError, ValueError) as exc:
            raise Problem(f"{file.name} · 표를 읽을 수 없습니다.") from exc
    return plain(file)


def name_of(file):
    return file.name if file.suffix.lower() not in (".pdf", *SHEETS) else file.name + ".txt"


def provide(root, b, task, folder, tool):
    """Copy what belongs to this task's document and version. Returns what the worker is told."""
    data = links.load(root)
    if not data.get("references"):
        return []
    feature = next(f for f in b["features"] if f["id"] == task["feature"])
    release = feature.get("release") or b.get("release", "")
    found = links.references(root, data, areas.title(b, feature.get("area")) or "", release)
    told = []
    for key, title, files in found:
        if not files:
            told.append({"title": title, "file": None})  # Said aloud, so that nobody guesses a value.
        for file in files:
            dest = folder / FOLDER / key / name_of(file)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(text(root, file, tool), encoding="utf-8")
            told.append({"title": title, "file": dest.relative_to(folder).as_posix()})
    return told


def remove(folder):
    """A file still open on Windows may stay. It is not part of the result, and the stage goes later."""
    if (folder / FOLDER).is_dir():
        shutil.rmtree(folder / FOLDER, ignore_errors=True)
