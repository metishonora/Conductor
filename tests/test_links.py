"""Company folders differ, so the place of a specification is data that is checked."""

import contextlib
import io
import tempfile
import unittest
from pathlib import Path

import conductor

from engine import areas, links, records, specs, study
from engine.common import BASE, Problem, atomic, read_text


class LinkTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.top = Path(temp.name).resolve()
        self.root = self.top / "작업"
        records.init(self.root, "Beacon", "demo")
        links._seen.clear()

    def area(self, title="Beacon", release="2.0"):
        with records.transaction(self.root) as (b, _):
            b["release"] = release
            key = areas.save(b, {"title": title})
            records.save(self.root, b)
        return key

    def put(self, *names, base=None):
        for name in names:
            version = "2.0" if "2.0" in name else "1.0"
            text = read_text(BASE / f"examples/study/text/Beacon {version}.txt")
            atomic((base or self.top) / name, text)

    def connect(self, path):
        atomic(self.root / links.FILE, f"[spec]\npath = '{path}'\n")
        links._seen.clear()

    def run_check(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = conductor.main(["-w", str(self.root), "connect"])
        return code, [x.split(" · ")[0] for x in out.getvalue().splitlines() if x[:2] in ("O ", "X ")]

    def test_a_folder_for_each_version_needs_no_setting(self):
        self.put("specs/1.0/beacon.txt", "specs/2.0/beacon.txt", base=self.root)
        area = self.area()
        b, _ = records.load(self.root)
        place = specs.locate(self.root, b, area)
        self.assertEqual((place["from"], place["to"]), ("1.0", "2.0"))
        data = study.run(self.root, area)
        self.assertEqual([s["name"] for s in data["sources"]], ["1.0/beacon.txt", "2.0/beacon.txt"])
        self.assertEqual(self.run_check(), (0, ["O SPEC", "O SPEC-VERSIONS", "O SPEC-NAME"]))

    def test_shapes_outside_the_workspace(self):
        for pattern, name in (
            ("spec/{version}/{name}.pdf", "spec/V/beacon.txt"),
            ("rel/{version}*/{name}_spec.pdf", "rel/vV_release/Beacon-spec.txt"),
            ("docs/{name}/{version}/{name}_{version}.pdf", "docs/beacon/V/beacon V.txt"),
        ):
            self.put(name.replace("V", "1.0"), name.replace("V", "2.0"))
            self.connect(f"{self.top}/{pattern}")
            found = specs.documents(self.root, "Beacon")
            self.assertEqual(sorted(found), ["1.0", "2.0"], pattern)
            before = sorted(self.top.rglob("*"))
            area = self.area() if not records.load(self.root)[0].get("release") else "A01"
            study.run(self.root, area)
            outside = [p for p in sorted(self.top.rglob("*")) if self.root not in p.parents]
            self.assertEqual(outside, [p for p in before if self.root not in p.parents])

    def test_codes_lead_to_the_fix(self):
        self.area()
        self.assertEqual(self.run_check(), (1, ["X SPEC-EMPTY"]))
        for path, code in (
            ("spec/{name}.pdf", "SPEC-FORMAT"),
            ("../spec/{version}/{name}.pdf", "SPEC-FORMAT"),
            (f"{self.top}/none/{{version}}/{{name}}.pdf", "SPEC-FOLDER"),
        ):
            self.connect(path)
            self.assertEqual(self.run_check(), (1, ["X " + code]))
        self.put("spec/2.0/other.txt")
        self.connect(f"{self.top}/spec/{{version}}/{{name}}.pdf")
        self.assertEqual(self.run_check(), (1, ["O SPEC", "X SPEC-VERSIONS", "X SPEC-NAME"]))
        row = specs.status(self.root, records.load(self.root)[0])["A01"]
        self.assertEqual(row["state"], "missing")
        self.assertIn("connect", row["ask"])
        self.assertTrue(row["want"].endswith("spec/2.0/Beacon.pdf"))
        atomic(self.root / links.FILE, "[spec]\npath = 3\n")
        with self.assertRaises(Problem):
            links.load(self.root)

    def test_the_guide_reaches_an_older_workspace_and_edits_stay(self):
        (self.root / links.GUIDE).unlink()
        atomic(self.root / links.FILE, "# mine\n")
        self.run_check()
        self.assertIn("SPEC-FOLDER", read_text(self.root / links.GUIDE))
        self.assertEqual(read_text(self.root / links.FILE), "# mine\n")


if __name__ == "__main__":
    unittest.main()
