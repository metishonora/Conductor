"""Exercise live subprocess events, privacy and report boundaries with synthetic data."""

import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from unittest import skipIf
from unittest.mock import patch

from test_console import Workspace, eventually
from test_workflow import cli

from engine import agents, process, progress, records, runner
from engine.common import Problem, atomic, encode, now, read_text
from engine.desk import Desk

PRIVATE = "PRIVATE-OUTPUT-NEVER-EXPORTED"


def line(kind, **fields):
    return (encode(dict(type=kind, **fields)) + "\n").encode()


class Events(Workspace):
    def test_safe_event_kinds_only(self):
        for event, expected in (
            (line("thread.started", thread_id=PRIVATE), None),
            (line("turn.started", model=PRIVATE), "turn_started"),
            (
                line("item.started", item={"type": "command_execution", "command": PRIVATE}),
                "command_started",
            ),
            (
                line("item.completed", item={"type": "command_execution", "exit_code": 1}),
                "command_failed",
            ),
            (
                line("item.completed", item={"type": "file_change", "changes": [PRIVATE]}),
                "file_change_finished",
            ),
            (
                line(
                    "item.completed",
                    item={"type": "agent_message", "text": PRIVATE, "phase": "commentary"},
                ),
                "message",
            ),
            (line("item.completed", item={"type": "agent_message", "text": PRIVATE}), None),
            (line("item.completed", item={"type": "reasoning", "text": PRIVATE}), None),
            (line("item.started", item={"type": "mcp_tool_call", "server": PRIVATE}), "tool_started"),
            (line("item.started", item={"type": []}), None),
            (b'{"type":"turn.started","type":"turn.completed"}', None),
            (b'{"type":{}}', None),
            (b"\xff", None),
            (b"null", None),
        ):
            with self.subTest(expected=expected):
                self.assertEqual(progress.classify(event), expected)

    def test_bounded_and_revalidated_on_read(self):
        row = {"id": "W0001", "started": now(), "progress_format": "codex-v1"}
        with progress.capture(self.root, row) as receive:
            for _ in range(100):
                receive(line("item.started", item={"type": "file_change", "path": PRIVATE}))
        events = progress.read(self.root, row)
        self.assertEqual(len(events), progress.LIMIT)
        self.assertEqual(events[-1]["seq"], 100)
        path = progress.file_for(self.root, row)
        self.assertNotIn(PRIVATE, read_text(path))
        self.assertFalse(progress.read(self.root, dict(row, started="earlier")))
        for invalid in ({"time": PRIVATE}, {"kind": PRIVATE}, {"raw": PRIVATE}, {"seq": 999}):
            data = {"started": row["started"], "events": events[:-1] + [dict(events[-1], **invalid)]}
            atomic(path, encode(data))
            self.assertEqual(progress.read(self.root, row), [])
        atomic(path, "{")
        self.assertEqual(progress.read(self.root, row), [])

    def test_missing_or_unwritable_event_file_never_repeats_the_request(self):
        with (
            patch.object(progress, "atomic", side_effect=PermissionError(PRIVATE)),
            patch.object(agents, "invoke", wraps=agents.invoke) as call,
        ):
            result = runner.run_one(self.root, "T01")
        self.assertEqual(call.call_count, 1)
        self.assertEqual(result["state"], "done")
        self.assertEqual(self.state("T01")["history"][0]["events"], [])
        self.assertNotIn(PRIVATE, encode(self.desk.state()))

    def test_parallel_visible_before_exit_stop_reopen_resume(self):
        runner.run_one(self.root, "T01", simulation={"blocked": True})
        self.desk.delay = 1.6
        with self.desk:
            self.submit("run", ["T01"], instruction="첫 번째 지시")
            self.submit("run", ["T02"], instruction="두 번째 지시")

            def active_pair():
                rows = [t["history"][0] for t in self.desk.state()["tasks"][:2] if t["history"]]
                return len(rows) == 2 and all(r["state"] == "running" and r["events"] for r in rows)

            eventually(active_pair)
            tasks = self.desk.state()["tasks"][:2]
            a, b = [t["history"][0] for t in tasks]
            self.assertNotEqual(a["id"], b["id"])
            for r, expected in ((a, "첫 번째 지시"), (b, "두 번째 지시")):
                self.assertEqual(r["instruction"], expected)
                self.assertEqual(r["events"][0]["kind"], "turn_started")
                self.assertIsNone(r["duration_ms"])
                self.assertLessEqual(r["queued_at"], r["started"])
                self.assertNotIn("report", r)
            self.submit("stop", run=a["id"])
            eventually(lambda: self.state("T01")["state"] == "stopped")
            eventually(self.idle)
            first = self.state("T01")["history"][0]
            second = self.state("T02")["history"][0]
            self.assertLess(
                max(first["started"], second["started"]), min(first["ended"], second["ended"])
            )
            self.assertEqual(second["state"], "done")
            self.assertEqual([e["kind"] for e in second["events"]], ["turn_started", "turn_finished"])
            self.assertGreater(second["duration_ms"], 0)
            self.assertNotIn("report", first)
            self.assertEqual([r["module"] for r in self.desk.state()["reviews"]], ["LightCtrl"])
        with Desk(self.root, delay=0.01) as desk:
            self.desk = desk
            self.assertEqual(desk.state()["tasks"][1]["history"][0], second)
            self.submit("run", ["T01"], instruction="재개")
            eventually(self.idle)
            resumed = self.state("T01")["history"][0]
            self.assertTrue(resumed["resumed"])
            self.assertEqual(resumed["handoff_from"], "W0001")
            self.assertEqual(resumed["events"][0]["seq"], 1)
            self.assertEqual(len(desk.state()["reviews"]), 2)
            for entry in records.sessions(self.root).values():
                self.assertNotIn(entry["id"], encode(desk.state()))

    def test_fresh_handoff_and_non_streaming_adapter_do_not_invent_progress(self):
        first = runner.run_one(self.root, "T01", simulation={"blocked": True})
        runner.run_one(self.root, "T01", overrides={"model": "sonnet"}, redo=True, fresh=True)
        row = self.state("T01")["history"][0]
        self.assertFalse(row["resumed"])
        self.assertEqual(row["handoff_from"], first["id"])
        self.assertEqual(row["events"], [])
        self.assertEqual(row["state"], "done")

    def test_both_pipes_drained_with_large_input_and_no_early_report(self):
        script = """
import json,sys,time
sys.stderr.buffer.write(b'x'*200000)
sys.stderr.flush()
print(json.dumps(dict(type='turn.started', raw='PRIVATE-OUTPUT-NEVER-EXPORTED')),flush=True)
sys.stdout.buffer.write(b' '*200000+b'\\n')
sys.stdout.flush()
data=sys.stdin.buffer.read()
assert len(data)==300000
time.sleep(0.5)
print('{"type":"turn.completed"}')
"""
        started = threading.Event()
        with ThreadPoolExecutor(1) as pool:
            request = pool.submit(
                process.invoke,
                [sys.executable, "-BS", "-c", script],
                self.root,
                "x" * 300000,
                5,
                process.stop_file(self.root, "W0001"),
                process.log_file(self.root, "W0001"),
                on_line=lambda raw: started.set() if progress.classify(raw) == "turn_started" else None,
            )
            self.assertTrue(started.wait(4))
            self.assertFalse(request.done())
            raw = request.result(timeout=6)
        self.assertEqual(json.loads(raw.splitlines()[-1])["type"], "turn.completed")

    def test_bad_final_output_does_not_publish_or_preserve_private_cli_output(self):
        before = self.file.read_bytes()

        def launch(exe, cwd, stdin, timeout, marker, log, **kwargs):
            script = """from pathlib import Path
Path('SignalRx.c').write_text('unvalidated')
print('{"type":"turn.started"}')
print('{"type":"item.completed","item":{"type":"reasoning","text":"PRIVATE-OUTPUT-NEVER-EXPORTED"}}')
print('{"type":"turn.completed"}')
"""
            return process.invoke(
                [sys.executable, "-BS", "-c", script], cwd, stdin, timeout, marker, log, **kwargs
            )

        with patch.object(agents, "invoke", side_effect=launch):
            result = runner.run_one(self.root, "T01", simulation={"fix": "fixture"})
        self.assertEqual(result["state"], "failed")
        self.assertEqual(self.file.read_bytes(), before)
        self.assertEqual(records.sessions(self.root), {})
        self.assertNotIn(PRIVATE, encode(self.desk.state()))
        self.assertNotIn(PRIVATE, read_text(self.root / "Conductor.html"))

    def test_stream_timeout_while_child_does_not_read_stdin(self):
        cmd = [sys.executable, "-BS", "-c", "import time;print('ok',flush=True);time.sleep(25)"]
        with self.assertRaisesRegex(Problem, "제한 시간"):
            process.invoke(
                cmd,
                self.root,
                "x" * 300000,
                0.5,
                process.stop_file(self.root, "W0001"),
                process.log_file(self.root, "W0001"),
                on_line=lambda line: None,
            )

    @skipIf(os.name == "nt", "POSIX process groups only")
    def test_timeout_after_wrapper_exited_with_a_child_holding_the_pipes(self):
        wrapper = """
import subprocess, sys
subprocess.Popen([sys.executable, "-BS", "-c", "import time; time.sleep(9)"])
"""
        started = time.monotonic()
        with self.assertRaisesRegex(Problem, "제한 시간"):
            process.invoke(
                [sys.executable, "-BS", "-c", wrapper],
                self.root,
                "",
                0.5,
                process.stop_file(self.root, "W0001"),
                process.log_file(self.root, "W0001"),
                on_line=lambda line: None,
            )
        self.assertLess(time.monotonic() - started, 5)

    def test_zsh_framing_skips_noise_and_must_validate_after_streaming(self):
        script = """
import sys
token=sys.argv[2]
print('{"type":"turn.failed"}')
print('conductor:'+token+':begin',end='')
print('{"type":"turn.started"}')
print('{"type":"turn.completed"}',end='')
if sys.argv[3]=='close':
    print('conductor:'+token+':end',end='')
print('{"type":"turn.failed"}')
"""

        def call(mode, events):
            # Stand in for the Zsh launcher. invoke inserts --frame and a random
            # token after argv[5]. The fixture emits adjacent, newline-free hooks.
            exe = [sys.executable, "-B", "-S", "-u", "-c", script, mode]
            with (
                patch.object(process, "is_bridge", return_value=True),
                patch.object(process, "native_argv", side_effect=lambda argv: argv),
            ):
                return process.invoke(
                    exe,
                    self.root,
                    "",
                    3,
                    process.stop_file(self.root, "W0001"),
                    process.log_file(self.root, "W0001"),
                    on_line=lambda data: events.append(progress.classify(data)),
                )

        events = []
        raw = call("close", events)
        self.assertEqual(events, ["turn_started", "turn_finished"])
        self.assertNotIn(b"turn.failed", raw)
        with self.assertRaisesRegex(process.ShellCheckError, "FRAME_END"):
            call("omit", [])

    def test_status_by_run_preserves_original_decision_when_superseded(self):
        row = runner.run_one(self.root, "T01", instruction="경계값 확인")
        self.submit("decide", ["T01", "T02"], answer="새로운 기준", source="합성", replaces="D01")
        text = cli(self.root, "status", "--run", row["id"])
        detail = json.loads(text)
        self.assertEqual(detail["brief"]["files"], ["SignalRx.c"])
        self.assertEqual(detail["instruction"], "경계값 확인")
        self.assertEqual([d["id"] for d in detail["applied_decisions"]], ["D01"])
        self.assertEqual(detail["requested"]["effort"], "medium")
        self.assertEqual(detail["observed"]["effort"], "medium")
        for private in ("새로운 기준", "session_id", "bool signal_expired", "LightCtrl", str(self.root)):
            self.assertNotIn(private, text)
        self.assertIn("실행 번호", cli(self.root, "status", "--run", "../work", expect=2))

    def test_zero_findings_retain_review_summary_and_unverified_ranges(self):
        atomic(self.file, "int x;")
        row = runner.review(self.root, files=["SignalRx/SignalRx.c"])
        detail = json.loads(cli(self.root, "status", "--run", row["id"]))
        self.assertEqual(detail["report"]["findings"], [])
        self.assertTrue(detail["report"]["summary"])
        self.assertTrue(detail["report"]["unverified"])
        self.assertEqual(detail["verification"], "unverified")
        self.assertNotIn("int x;", encode(detail))
        self.assertNotIn("brief", detail)

    def test_blocker_and_decision_are_scoped_to_one_ticket(self):
        runner.run_one(self.root, "T01", simulation={"fix": "SignalRx"})
        data = self.state("T01")
        self.assertEqual(data["blocker"], data["history"][0]["report"]["summary"])
        self.assertNotIn("blocker", self.state("T02"))
        self.submit("chat", ["T01"], text="진행 상황 알려줘")
        self.desk.talk()
        self.assertIn(data["blocker"], self.desk.state()["messages"][-1]["text"])
