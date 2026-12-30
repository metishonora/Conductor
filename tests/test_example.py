"""Independently check the illustrative C defect. Does not change the distributed example."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from engine.common import BASE


@unittest.skipUnless(shutil.which("clang"), "Requires a C compiler for the synthetic boundary check")
class BoundaryExample(unittest.TestCase):
    def test_demonstration_boundary_and_candidate_fix(self):
        sample = BASE / "examples/work/SignalRx/SignalRx.c"
        source = sample.read_text(encoding="utf-8")
        harness = """
#include <stdio.h>
int main(void) {
    printf("%d %d %d", (int)signal_expired(499U), (int)signal_expired(500U), (int)signal_expired(501U));
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "test.c"
            exe = Path(tmp) / "test.exe"
            for version, expected in [
                (source, "0 0 1"),
                (source.replace("> 500U", ">= 500U"), "0 1 1"),
            ]:
                src.write_text(version + harness, encoding="utf-8")
                subprocess.run(
                    ["clang", "-std=c11", "-Wall", "-Wextra", "-Werror", str(src), "-o", str(exe)],
                    check=True,
                    timeout=15,
                )
                self.assertEqual(subprocess.check_output([str(exe)], timeout=5).decode(), expected)
