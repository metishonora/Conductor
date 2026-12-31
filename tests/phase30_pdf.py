"""Read both actual PDFs. --reference uses local development dependencies, never a model."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from phase30 import check, golden

from engine import pdf, records, study
from engine.common import BASE, atomic, read_text


def reference(tool, args, file):
    # Separate processes avoid sharing PDFium's native state between render workers.
    command = [sys.executable, "-B", str(BASE / "tests/pdf_reference.py"), *args]
    return subprocess.run(command, capture_output=True, check=True, timeout=60).stdout


def exercise(root, tool, *, local=False, handoff=False):
    records.init(root, "Beacon", "cli")
    shutil.copytree(BASE / "examples/study/pdf", root / "specs", dirs_exist_ok=True)
    config = root / "config.toml"
    if tool:
        check("'" not in tool)
        atomic(config, read_text(config).replace("tool = 'pdfcraft-cli'", f"tool = '{tool}'"))
    area = study.choose(root, register=("Beacon", "2.0"))
    with patch.object(pdf, "launch", side_effect=reference) if local else nullcontext():
        result = study.run(root, area)
        golden(result, drawn=True)
        yield "PDF1"
        check(all(f["type"] == "pdf" for f in result["sources"]))
        check(result["unsure"] == [[], []] and result["blank"] == [[], []])
        check(result["drawings"] == {"checked": 4, "unchecked": [2, 4, 7]})
        figure = next(c for c in result["changes"] if c["kind"] == "figure")
        check(figure["before"][0]["page"] == figure["after"][0]["page"] == 6)
        check(figure["modules"] == ["DoorLock"])
        check(
            pdf.picture(tool or "pdfcraft-cli", root / "specs/Beacon 2.0.pdf", 6).startswith(
                "data:image/png"
            )
        )
        yield "PDF2"
        if handoff:
            from phase31 import driver_trial

            original_config = read_text(config)
            try:
                driver_trial(root, result["id"])
            finally:
                atomic(config, original_config)
            yield "PDF-HANDOFF"
        (root / "specs/Beacon 1.0.pdf").unlink()
        only = study.run(root, area)
        check(only["comparison"] == "unavailable" and only["pages"] == [0, 7] and not only["changes"])
        check("RX-050" not in [q["id"] for q in only["requirements"]])
        yield "PDF3"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument("--reference", action="store_true")
    choice.add_argument("--tool", help="pdfcraft-cli executable")
    parser.add_argument("--handoff", action="store_true", help="Exercise local Node CLI fixtures")
    opts = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="conductor-pdf-test-") as tmp:
        for code in exercise(
            Path(tmp).resolve() / "한글 PDF", opts.tool, local=opts.reference, handoff=opts.handoff
        ):
            print(code, "O", flush=True)
