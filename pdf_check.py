"""Check the installed pdfcraft-cli against two synthetic specifications. Prints only O or X.

python pdf_check.py                     (finds pdfcraft-cli on PATH)
python pdf_check.py "C:\\Tools\\pdfcraft-cli.exe"
"""

from __future__ import annotations

import sys
import tempfile
import time
from pathlib import Path

from engine import pdf, specs
from engine.common import Problem

KEEP = "This line stays the same in both versions."


def book(pages):
    """A minimal PDF. A line is text, how it is crossed out, and whether it is Korean."""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Type /Font /Subtype /Type0 /BaseFont /HYGoThic-Medium /Encoding /UniKS-UCS2-H"
        b" /DescendantFonts [5 0 R] >>",
        b"<< /Type /Font /Subtype /CIDFontType0 /BaseFont /HYGoThic-Medium /DW 1000 /CIDSystemInfo"
        b" << /Registry (Adobe) /Ordering (Korea1) /Supplement 1 >> /FontDescriptor 6 0 R >>",
        b"<< /Type /FontDescriptor /FontName /HYGoThic-Medium /Flags 4 /FontBBox [-6 -145 1003 880]"
        b" /ItalicAngle 0 /Ascent 880 /Descent -120 /CapHeight 700 /StemV 80 >>",
    ]
    kids = []
    for lines, box in pages:
        ops = []
        for i, (text, crossed, korean) in enumerate(lines):
            y = 760 - i * 24
            shown = f"/F2 11 Tf <{text.encode('utf-16-be').hex()}>" if korean else f"/F1 11 Tf ({text})"
            ops.append(f"0 g BT {shown.split(' Tf ')[0]} Tf 60 {y} Td {shown.split(' Tf ')[1]} Tj ET")
            if crossed:
                start, end = crossed
                ops.append(f"0.85 0 0 RG 0.8 w {start} {y + 3.6} m {end} {y + 3.6} l S")
        ops.append(f"0 G 1 w 100 300 {box} 60 re S")
        body = "\n".join(ops).encode("ascii")
        objects.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(body), body))
        objects.append(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents %d 0 R"
            b" /Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> >>" % len(objects)
        )
        kids.append(b"%d 0 R" % len(objects))
    objects[1] = b"<< /Type /Pages /Count %d /Kids [%s] >>" % (len(kids), b" ".join(kids))
    out, places = b"%PDF-1.4\n", []
    for i, value in enumerate(objects, 1):
        places.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (i, value)
    start = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % p for p in places)
    return out + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        start,
    )


def sample(new):
    latin = lambda text, crossed=None: (text, crossed, False)  # noqa: E731
    return book(
        [
            (
                [
                    latin("1.1 Port lamp"),
                    latin("The lamp blinks green while charging.", (60, 243) if new else None),
                    latin(KEEP),
                    latin("The value of T4 is HIGH and the bar is flat."),
                ],
                200,
            ),
            ([latin("2.1 Port door"), latin(KEEP), latin("The door opens when the car is parked.")], 260 if new else 200),
            (
                [
                    latin("3.1 Korean text"),
                    ("고장이 나면 적색으로 점등한다.", (60, 60 + 11 * 16) if new else None, True),
                ],
                200,
            ),
        ]
    )


def main(argv):
    tool = argv[0] if argv else "pdfcraft-cli"
    failed = []

    def show(number, name, passed):
        print(f"{number} {'O' if passed else 'X'} {name}", flush=True)
        if not passed:
            failed.append(number)

    with tempfile.TemporaryDirectory(prefix="conductor 사양 ") as tmp:
        old, new = Path(tmp) / "시험 1.0.pdf", Path(tmp) / "시험 1.1.pdf"
        old.write_bytes(sample(False))
        new.write_bytes(sample(True))
        try:
            pages = pdf.words(tool, new)
            show("S1", "글자와 위치", len(pages) == 3 and not any(p["unsure"] for p in pages[:2]))
            started = time.monotonic()
            width, height, _ = pdf.pixels(pdf.draw(tool, new, 1, pdf.DPI, ".pam"))
            spent = time.monotonic() - started
            show("S2", f"쪽 그리기 ({spent:.1f}초)", width > 900 and height > 1300)
            show("S3", "원본 쪽 보기", pdf.picture(tool, new, 1).startswith("data:image/png"))
            reader, reading = pdf.Reader(), None
            while reading is None:
                _, reading = reader.step("check", tool, old, new)
        except Problem as exc:
            # These messages hold only the tool's name, the synthetic file and an exit code.
            print("X", exc)
            return 1
    data = specs.compare(*reading["texts"])
    data = specs.add_drawings(data, reading, reading["texts"][1])
    found = {(i["kind"], i["page"]) for i in data["items"]}
    show("S4", "취소선", ("struck", 1) in found)
    show("S5", "바뀐 그림", ("figure", 2) in found)
    show("S6", "한글 취소선", ("struck", 3) in found)
    show("S7", "없는 변경을 만들지 않음", found <= {("struck", 1), ("figure", 2), ("struck", 3)})
    print("PDF OK" if not failed else "PDF X · " + ", ".join(failed))
    return 1 if failed else 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main(sys.argv[1:]))
