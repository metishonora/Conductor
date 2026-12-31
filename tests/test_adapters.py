import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_workflow import cli

from engine import agents, dashboard, records, runner
from engine.common import Problem, atomic, read_text
from engine.settings import Settings, template


class WireTests(unittest.TestCase):
    def test_failed_event_is_not_an_empty_review(self):
        with self.assertRaises(Problem):
            agents.parse_output('{"type":"turn.failed"}', "codex", None)
        with self.assertRaises(Problem):
            agents.parse_output('{"type":"result","is_error":true}', "claude", None)
        with self.assertRaises(Problem):
            agents.parse_output('{"type":"thread.started","thread_id":"t"}', "codex", None)
        with self.assertRaises(Problem):
            agents.parse_output("not JSON", "codex", None)

    def test_unknown_observed_settings(self):
        msg = {"type": "result", "result": "{}", "session_id": "abcde", "is_error": False}
        sid, response, observed = agents.parse_output(json.dumps(msg), "claude", None)
        self.assertEqual(sid, "abcde")
        self.assertEqual(response, {})
        self.assertEqual(observed, {"model": None, "effort": None})

    def test_review_citations_must_exist(self):
        finding = {
            "file": "x.c",
            "line": 3,
            "severity": "Major",
            "issue": "조건",
            "impact": "영향",
            "recommendation": "권장",
        }
        report = {"summary": "예시", "findings": [finding], "uncertain": [], "unverified": []}
        with self.assertRaises(Problem):
            agents.validate(report, True, {"x.c": {"text": "one line"}})
        with self.assertRaises(Problem):
            agents.validate(report, True, {"other.c": {"text": "1\n2\n3"}})
        agents.validate(report, True, {"x.c": {"text": "1\n2\n3"}})


@unittest.skipUnless(shutil.which("node"), "Requires Node for the synthetic CLI")
class ProcessTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "승인된 시험"
        cli(self.root, "init", "DemoCLI", "--sample")
        program = Path(__file__).with_name("fixture.mjs").resolve().as_posix()
        node = Path(shutil.which("node")).resolve().as_posix()
        config = (
            template("demo")
            .replace("demo-sol", "fixture-codex")
            .replace("demo-sonnet", "fixture-claude")
        )
        for key, value in [("node", node), ("codex", program), ("claude", program)]:
            config = config.replace(key + " = ''", key + " = '" + value + "'")
        config = config.replace("approved = false", "approved = true")
        atomic(self.root / "config.toml", config)

    def test_end_to_end_cli_synthetic_executables(self):
        cli(self.root, "--live", "coordinator")
        self.assertIn("실사용", cli(self.root, "run", "F01", expect=2))
        cli(self.root, "--live", "run", "F01", "--task", "T01", "--effort", "low")
        cli(self.root, "--live", "run", "F01", "--task", "T02", "--model", "sonnet")
        before = records.sessions(self.root)
        cli(self.root, "--live", "run", "F01", "--task", "T02", "--model", "sonnet", "--redo")
        cli(self.root, "--live", "run", "F01", "--task", "T01", "--redo")
        cli(self.root, "--live", "review", "F01", "--model", "sonnet")
        b, ds = records.load(self.root)
        self.assertEqual(len(b["runs"]), 7)
        self.assertEqual(
            [r["role"] for r in b["runs"]],
            [
                "implementation",
                "review",
                "implementation",
                "review",
                "implementation",
                "implementation",
                "review",
            ],
        )
        self.assertEqual(
            [r["changed"] for r in b["runs"][:3:2]], [["SignalRx/SignalRx.c"], ["LightCtrl/LightCtrl.c"]]
        )
        self.assertEqual(
            [r["requested"]["effort"] for r in b["runs"] if r.get("task") == "T01"], ["low", "medium"]
        )
        self.assertEqual([r["resumed"] for r in b["runs"]], [False, False, False, False, True, True, False])
        self.assertEqual(b["runs"][0]["observed"], {"model": None, "effort": None})
        self.assertEqual(b["runs"][2]["observed"], {"model": "fixture-claude", "effort": None})
        after = records.sessions(self.root)
        self.assertEqual(
            {k: v["id"] for k, v in before.items()}, {k: v["id"] for k, v in after.items()}
        )
        self.assertEqual(len(after), 2)
        self.assertEqual(len(dashboard.build_model(self.root, b, ds)["reviews"]), 3)

    def test_approval_gate_and_no_shell_shims(self):
        config = self.root / "config.toml"
        original = read_text(config)
        atomic(config, original.replace("approved = true", "approved = false"))
        with patch("subprocess.Popen") as execute:
            with self.assertRaises(Problem):
                runner.run(self.root, "F01", live=True)
            execute.assert_not_called()
        exe = self.root / "untrusted.cmd"
        atomic(exe, "echo test")
        atomic(
            config,
            original.replace(
                Path(__file__).with_name("fixture.mjs").resolve().as_posix(), exe.as_posix()
            ),
        )
        with self.assertRaises(Problem):
            Settings(self.root).command("codex")
