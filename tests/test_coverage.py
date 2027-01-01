"""Each changed passage or requirement is counted once, and reading a diff changes nothing."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import test_recovery
from test_console import Workspace

from engine import agents, coverage, records, study
from engine.common import Problem
from engine.desk import Desk

DRAFT, NAME = test_recovery.DRAFT, test_recovery.NAME


def change(key, before=(), after=(), modules=("SignalRx",), kind="modified"):
    def refs(lines):
        return [{"page": 1, "quote": x} for x in lines]

    return {
        "id": key,
        "kind": kind,
        "modules": list(modules),
        "before": refs(before),
        "after": refs(after),
    }


def passage(old, new, n=1, kind="modified"):
    return {"n": n, "kind": kind, "page": 1, "old": old, "new": new}


class Match(unittest.TestCase):
    def match(self, item, *changes):
        return coverage.match([item], {"changes": list(changes)})

    def test_only_fully_explained_passages_leave_the_list(self):
        rx = change("RX-1", ["limit 500 ms"], ["limit 400 ms"])
        self.assertEqual(self.match(passage("limit 500 ms", "limit 400 ms"), rx), {1: ["RX-1"]})
        self.assertEqual(self.match(passage("limit 500 ms", "limit 400 ms\nnew table row"), rx), {})
        self.assertEqual(self.match(passage("same", "same"), rx), {})

    def test_a_module_heading_is_not_a_change_of_its_own(self):
        rx = change("RX-1", [], ["limit 400 ms"], kind="added")
        found = self.match(passage("", "3.2 SignalRx 수신\nlimit 400 ms"), rx)
        self.assertEqual(found, {1: ["RX-1"]})

    def test_changes_without_a_module_and_cut_passages_stay(self):
        free = change("X-1", ["a 1"], ["a 2"], modules=())
        self.assertEqual(self.match(passage("a 1", "a 2"), free), {})
        long = "x" * coverage.specs.SIDE
        self.assertEqual(self.match(passage("", long), change("X-2", [], [long])), {})

    def test_figures_match_by_page(self):
        figure = change("FIG-1", [""], [""], kind="figure")
        self.assertEqual(self.match(passage("", "", kind="figure"), figure), {1: ["FIG-1"]})


class Modules(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.area = study.sample(self.root)
        self.desk = Desk(self.root)

    def test_counts_and_setting_a_module_aside(self):
        place = self.desk.spec({"area": self.area})
        study.run(self.root, self.area)
        place = self.desk.spec({"area": self.area})
        left = self.desk.state()["specs"][self.area]["left"]
        named = [m for m, v in place["modules"].items() if v["left"] and not v["skipped"]]
        loose = [i for i in place["items"] if not i.get("requirements")]
        self.assertEqual(left, len(named) + len(loose))
        off = named[0]
        self.desk.action(
            {
                "nonce": "n-skip",
                "action": "skipChanges",
                "area": self.area,
                "id": place["id"],
                "modules": [off],
                "off": True,
            }
        )
        after = self.desk.spec({"area": self.area})
        self.assertTrue(after["modules"][off]["skipped"])
        self.assertEqual(self.desk.state()["specs"][self.area]["left"], left - 1)


class Changed(Workspace):
    worker = test_recovery.Recovery.worker

    def test_diff_survives_a_later_run_and_reads_only(self):
        self.file.write_bytes(b"/* first */\r\n")
        run = self.worker()
        before, _ = records.load(self.root)
        view = self.desk.changes({"run": run["id"]})
        self.assertEqual([f["file"] for f in view["files"]], [NAME])
        self.assertIn("-/* first */", view["files"][0]["diff"])
        self.assertIn("+/* synthetic draft", view["files"][0]["diff"])
        self.assertEqual(records.load(self.root)[0], before)
        self.worker(lambda folder: (folder / "SignalRx.c").write_bytes(b"/* later */\r\n"))
        self.assertEqual(self.desk.changes({"run": run["id"]}), view)
        self.assertEqual(self.file.read_bytes(), b"/* later */\r\n")

    def test_a_file_edited_by_hand_is_reported_not_guessed(self):
        run = self.worker()
        self.file.write_bytes(DRAFT + b"/* by hand */")
        view = self.desk.changes({"run": run["id"]})
        self.assertEqual((view["files"], view["lost"]), ([], [NAME]))
        for body in ({"run": "W9999"}, {"run": "../x"}, {}):
            with self.assertRaises(Problem):
                self.desk.changes(body)


class Checked(Workspace):
    worker = test_recovery.Recovery.worker

    def check(self, run, **kwargs):
        body = {"build": None, "sil": None, "note": "", **kwargs}
        return self.submit("check", ["T01"], run=run["id"], **body)

    def test_a_persons_result_decides_until_the_code_changes(self):
        run = self.worker()
        self.assertEqual(self.state("T01")["state"], "done")
        self.check(run, build="passed", sil="failed", note="case 3")
        self.assertEqual(self.state("T01")["state"], "test_failed")
        row = self.load()["runs"][-1]
        self.assertEqual(row["verification"], "unverified")  # The report stays as it was.
        self.assertEqual(records.verdict(row), "failed")
        self.check(run, build="passed", sil="passed")
        self.assertEqual((self.state("T01")["state"], records.verdict(self.load()["runs"][-1])), ("done", "passed"))
        self.check(run)
        self.assertNotIn("checked", self.load()["runs"][-1])
        self.check(run, sil="passed")
        later = self.worker(lambda folder: (folder / "SignalRx.c").write_bytes(b"/* later */"))
        self.assertNotIn("checked", self.load()["runs"][-1])
        for wrong, fields in ((run, {"sil": "passed"}), (later, {"sil": "maybe"})):
            with self.assertRaises(Problem):
                self.check(wrong, **fields)
        self.file.write_bytes(b"/* by hand */")
        with self.assertRaises(Problem):
            self.check(later, sil="passed")

    def test_the_next_run_hears_about_the_failure(self):
        run = self.worker()
        self.check(run, sil="failed", note="case 3")
        seen = {}
        with patch.object(agents, "worker_input", wraps=agents.worker_input) as made:
            made.side_effect = lambda *a: seen.setdefault("p", real(*a))
            real = made._mock_wraps
            self.worker()
        self.assertEqual(seen["p"]["previous_run"]["user_check"]["note"], "case 3")


if __name__ == "__main__":
    unittest.main()
