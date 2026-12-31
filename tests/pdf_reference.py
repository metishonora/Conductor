"""Test-only pdfcraft protocol reference using local PDFium pixels and pdfplumber words.

Only the two generated PDFs are accepted. Run via tests/phase30_pdf.py, never with project files.
"""

import json
import sys
from pathlib import Path


def source(value):
    path = Path(value)
    folder = Path(__file__).resolve().parents[1] / "examples/study/pdf"
    if (
        path.name not in ("Beacon 1.0.pdf", "Beacon 2.0.pdf")
        or path.read_bytes() != (folder / path.name).read_bytes()
    ):
        raise ValueError("synthetic fixture required")
    return path


def positioned(path):
    import pdfplumber

    with pdfplumber.open(path) as book:
        pages = []
        for page in book.pages:
            lines = []
            for word in page.extract_words():
                x, y, end, bottom = (float(word[k]) for k in ("x0", "top", "x1", "bottom"))
                if lines and abs(y - lines[-1]["rect"][1]) < 2.5 and 0 <= x - lines[-1]["rect"][2] < 10:
                    lines[-1]["text"] += " " + word["text"]
                    lines[-1]["rect"][2:] = [end, bottom]
                else:
                    lines.append({"text": word["text"], "rect": [x, y, end, bottom]})
            pages.append(lines)
        return pages


def main(args):
    if args[0] == "text":
        import pdfplumber

        with pdfplumber.open(source(args[1])) as pdf:
            sys.stdout.buffer.write("\f".join(page.extract_text() for page in pdf.pages).encode())
    elif args[0] == "run":
        steps = json.loads(Path(args[2]).read_text(encoding="utf-8"))
        pages = positioned(source(steps[0]["args"]["path"]))
        if [row["args"]["page"] for row in steps[1:]] != list(range(1, len(pages) + 1)):
            raise ValueError("wrong page sequence")
        print(
            json.dumps({"ok": True, "steps": [{}] + [{"result": [{"lines": rows}]} for rows in pages]})
        )
    elif args[0] == "render":
        import pypdfium2

        with pypdfium2.PdfDocument(source(args[1])) as doc:
            image = doc[int(args[3]) - 1].render(scale=int(args[5]) / 72).to_pil().convert("RGBA")
            target = Path(args[7])
            if target.suffix == ".png":
                image.save(target)
            else:
                header = f"P7\nWIDTH {image.width}\nHEIGHT {image.height}\nDEPTH 4\nMAXVAL 255\nENDHDR\n"
                target.write_bytes(header.encode() + image.tobytes())
    else:
        raise ValueError("unknown action")


if __name__ == "__main__":
    main(sys.argv[1:])
