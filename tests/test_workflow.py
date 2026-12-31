"""Black-box coordinator workflows and file-state invariants. No model credentials needed."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import conductor
from engine import agents, dashboard, records, runner
from engine.common import BASE, Problem, atomic, decode, encode, read_text
from engine.settings import Settings


def cli(work, *args, expect=0):
    p = subprocess.run(
        [sys.executable, str(BASE / "conductor.py"), "-w", str(work), *args],
        capture_output=True,
        check=False,
        timeout=30,
    )
    output = (p.stdout + p.stderr).decode("utf-8")
    if p.returncode != expect:
        raise AssertionError(output)
    return output


class Workspace(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="phase2-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "한글 모의 작업"
        records.init(self.root, "Unit", "demo")
        conductor.sample(self.root, True)
        self.file = self.root / "work/SignalRx/SignalRx.c"

    def board(self):
        return records.load(self.root)[0]

    def view(self):
        return dashboard.build_model(self.root, *records.load(self.root))

    def runs(self):
        return self.board()["runs"]

    def settings(self, append):
        config = self.root / "config.toml"
        atomic(config, read_text(config) + "\n" + append)

    def test_priority_independent_fields_and_expiry(self):
        self.settings('[modules.SignalRx]\neffort="low"\n')
        cfg = Settings(self.root)
        self.assertEqual(cfg.resolve("implementation")["effort"], "medium")
        self.assertEqual(cfg.resolve("analysis")["effort"], "high")
        self.assertEqual(cfg.resolve("analysis", "SignalRx")["effort"], "low")
        self.assertEqual(cfg.resolve("analysis", "SignalRx", {"model": "sol"})["effort"], "low")
        runner.run(self.root, "F01", tid="T01", overrides={"effort": "high"})
        runner.run(self.root, "F01", tid="T01", redo=True)
        initial, next_run = [r for r in self.runs() if r.get("task") == "T01"]
        self.assertEqual([r["requested"]["effort"] for r in (initial, next_run)], ["high", "low"])
        self.assertTrue(next_run["resumed"])
        self.assertEqual(next_run["observed"]["effort"], "low")

    def test_denied_profile_stops_both_workers(self):
        self.settings('[modules.LightCtrl]\neffort="unsupported"\n')
        with patch("engine.agents.call") as call:
            with self.assertRaises(Problem):
                runner.run(self.root, "F01")
            call.assert_not_called()
        self.assertEqual(self.runs(), [])

    def test_out_of_order_and_early_module_review(self):
        # Rendezvous at the process boundary. Fail if the scheduler serializes work,
        # independently of the order in which the OS grants file locks.
        barrier = threading.Barrier(2, timeout=5)
        review_started = threading.Event()
        real = agents.call

        def sync(*args):
            row = args[3]
            if row["role"] != "review":
                barrier.wait()
                if row["module"] == "SignalRx":
                    self.assertTrue(review_started.wait(6))
            elif row["module"] == "LightCtrl":
                review_started.set()
            return real(*args)

        with patch("engine.agents.call", side_effect=sync):
            out = runner.run(self.root, "F01")
        self.assertEqual([r["module"] for r in out[:2]], ["LightCtrl", "SignalRx"])
        by_module = {r["module"]: r for r in self.runs() if r["role"] == "implementation"}
        a, b = by_module["SignalRx"], by_module["LightCtrl"]
        self.assertLess(max(a["started"], b["started"]), min(a["ended"], b["ended"]))
        self.assertIn("타임아웃", records.get_report(self.root, a)["summary"])
        self.assertIn("조명", records.get_report(self.root, b)["summary"])
        reviews = {r["module"]: r for r in self.view()["reviews"]}
        self.assertEqual(set(reviews), {"SignalRx", "LightCtrl"})
        self.assertLess(reviews["LightCtrl"]["started"], a["ended"])
        for module, r in reviews.items():
            self.assertGreaterEqual(r["started"], by_module[module]["ended"])
            self.assertEqual(r["review_tasks"], [by_module[module]["task"]])
            self.assertEqual(len(r["report"]["findings"]), 1)
        self.assertEqual(runner.run(self.root, "F01"), [])
        self.assertEqual(len(self.runs()), 4)

    def test_manual_review_midway_isolated_and_unrelated_history_not_sent(self):
        runner.run(self.root, "F01", tid="T01")
        self.assertEqual(len(self.runs()), 2)
        # A Windows checkout must be reviewed verbatim, including its line endings.
        source = self.root / "work/LightCtrl/LightCtrl.c"
        expected = read_text(source).replace("\n", "\r\n")
        source.write_bytes(expected.encode("utf-8"))
        before = read_text(self.root / "sessions.json")
        with patch("engine.agents.call", wraps=agents.call) as model:
            runner.review(self.root, files=["LightCtrl/LightCtrl.c"], overrides={"effort": "medium"})
            *_, packet, session, _ = model.call_args.args
            self.assertIsNone(session)
            self.assertEqual(set(packet["files"]), {"LightCtrl/LightCtrl.c"})
            self.assertEqual(packet["files"]["LightCtrl/LightCtrl.c"], expected)
            for value in ["D01", "담당자 확인", "타임아웃 전이 조건", "SignalRx", "handoff"]:
                self.assertNotIn(value, encode(packet))
        self.assertEqual(before, read_text(self.root / "sessions.json"))
        self.assertEqual(self.view()["tasks"][1]["state"], "ready")
        runner.run(self.root, "F01", tid="T02")
        self.assertEqual([r["automatic"] for r in self.view()["reviews"]], [True, False, True])
        self.assertEqual(len(records.sessions(self.root)), 2)

    def test_revision_change_and_repeated_completion(self):
        runner.run(self.root, "F01")
        def signal_reviews():
            return [r for r in self.view()["reviews"] if r["module"] == "SignalRx"]

        prior = signal_reviews()[0]
        atomic(self.file, read_text(self.file).replace("> 500U", ">= 500U"))
        cli(self.root, "render")
        self.assertTrue(signal_reviews()[0]["stale"])
        self.assertEqual(self.view()["tasks"][0]["state"], "changed")
        self.assertEqual(runner.run(self.root, "F01"), [])
        runner.run(self.root, "F01", tid="T01", redo=True)
        newest, old = signal_reviews()
        self.assertTrue(old["stale"])
        self.assertFalse(newest["stale"])
        self.assertNotEqual(prior["version"], newest["version"])
        self.assertEqual(newest["report"]["findings"], [])
        runner.run(self.root, "F01", tid="T01", redo=True)
        self.assertEqual(len(self.view()["reviews"]), 3)

    def test_review_failure_is_not_zero_findings_or_failed_verification(self):
        runner.run(self.root, "F01", simulations={"review": {"fail": True}})
        view = self.view()
        self.assertEqual(view["reviews"][0]["state"], "failed")
        self.assertNotIn("report", view["reviews"][0])
        self.assertEqual(view["tasks"][0]["state"], "done")
        self.assertEqual(view["tasks"][0]["history"][0]["verification"], "unverified")
        self.assertEqual(runner.run(self.root, "F01"), [])
        runner.review(self.root, "F01")
        self.assertEqual(self.view()["reviews"][0]["state"], "done")
        runner.run(self.root, "F02", simulations={"T03": {"failed_test": True}})
        self.assertEqual(self.view()["tasks"][2]["state"], "test_failed")
        self.assertEqual(len(self.view()["reviews"]), 3)

    def test_unfinished_or_failed_implementation_holds_review(self):
        for failure in ("blocked", "failed_test", "fail"):
            runner.run(self.root, "F01", tid="T01", redo=True, simulations={"T01": {failure: True}})
            runner.run(self.root, "F01")
            self.assertEqual([r["module"] for r in self.view()["reviews"]], ["LightCtrl"])
        runner.run(self.root, "F01", tid="T01", redo=True)
        self.assertEqual(len(self.view()["reviews"]), 2)

    def test_fresh_process_reverse_resume_and_missing_id(self):
        cli(self.root, "run", "F01")
        first = records.sessions(self.root)
        for task in ["T02", "T01"]:
            cli(self.root, "run", "F01", "--task", task, "--redo")
        second = records.sessions(self.root)
        self.assertEqual(
            {k: v["id"] for k, v in first.items()}, {k: v["id"] for k, v in second.items()}
        )
        self.assertEqual(len({v["id"] for v in second.values()}), 2)
        self.assertTrue(all(r["resumed"] for r in self.runs()[-2:]))
        atomic(self.root / "sessions.json", "{}")
        with self.assertRaises(Problem):
            runner.run(self.root, "F01", tid="T01", redo=True)
        runner.run(self.root, "F01", tid="T01", redo=True, fresh=True)
        self.assertFalse(self.runs()[-1]["resumed"])

    def test_response_with_wrong_session_not_applied(self):
        runner.run(self.root, "F01", tid="T01")
        first = records.sessions(self.root)
        out = runner.run(
            self.root, "F01", tid="T01", redo=True, simulations={"T01": {"wrong_session": True}}
        )
        self.assertEqual(out[0]["state"], "failed")
        self.assertEqual(first, records.sessions(self.root))
        self.assertNotIn("report", self.view()["tasks"][0]["history"][0])

    def test_double_auto_claim_across_processes(self):
        runner.run_one(self.root, "T01")
        runner.run_one(self.root, "T02")
        with ThreadPoolExecutor(2) as pool:
            a = pool.submit(cli, self.root, "run", "F01")
            b = pool.submit(cli, self.root, "run", "F01")
            a.result()
            b.result()
        self.assertEqual(len(self.view()["reviews"]), 2)

    def test_busy_module_and_limit_while_status_remains_available(self):
        gate = threading.Event()

        def wait_model(*args):
            gate.wait(4)
            return real(*args)

        real = agents.call
        with ThreadPoolExecutor(2) as pool, patch("engine.agents.call", side_effect=wait_model):
            work = [pool.submit(runner.run_one, self.root, key) for key in ("T01", "T02")]
            try:
                for i in range(100):
                    if len(runner.active(self.board())) == 2:
                        break
                    time.sleep(0.02)
                self.assertEqual(len(runner.active(self.board())), 2)
                self.assertIn('"T01":"running"', cli(self.root, "status"))
                for tid in ["T01", "T03"]:
                    with self.assertRaises(Problem):
                        runner.run_one(self.root, tid)
            finally:
                gate.set()
            self.assertTrue(all(item.result()["state"] == "done" for item in work))

    def test_lost_process_marked_interrupted_without_relaunch(self):
        with ExitStack() as stack, records.transaction(self.root) as (b, _):
            runner.reserve(
                self.root,
                b,
                stack,
                Settings(self.root).resolve("implementation"),
                role="implementation",
                task="T01",
                feature="F01",
                module="SignalRx",
                modules=["SignalRx"],
                decisions=["D01"],
                session_key="Unit/SignalRx/implementation/codex",
            )
            records.save(self.root, b)
        self.assertIn("interrupted", cli(self.root, "status"))
        self.assertEqual(self.view()["tasks"][0]["state"], "interrupted")
        self.assertEqual(len(self.runs()), 1)
        self.assertEqual(records.sessions(self.root), {})

    def test_decision_scope_and_replacement(self):
        runner.run(self.root, "F01")
        cli(
            self.root,
            "decide",
            "D02",
            "--answer",
            "550ms",
            "--source",
            "예시 변경",
            "--tasks",
            "T01",
            "T02",
            "--replaces",
            "D01",
        )
        view = self.view()
        self.assertEqual(
            [t["state"] for t in view["tasks"]], ["changed", "changed", "ready", "question", "ready"]
        )
        self.assertEqual(view["tasks"][1]["decisions"], ["D02"])
        self.assertEqual(view["tasks"][1]["history"][0]["decisions"], ["D01"])
        with self.assertRaises(Problem):
            runner.run_one(self.root, "T04")
        cli(self.root, "decide", "D03", "--answer", "OFF", "--source", "예시", "--tasks", "T04")
        self.assertEqual(self.view()["tasks"][3]["state"], "ready")
        cli(
            self.root,
            "decide",
            "D04",
            "--answer",
            "new",
            "--source",
            "예시",
            "--tasks",
            "T01",
            "--replaces",
            "D02",
            expect=2,
        )

    def test_stale_decision_during_work(self):
        real = agents.call

        def change(*args):
            with records.transaction(self.root) as (b, ds):
                records.decide(self.root, b, ds, "D02", "550ms", "new", ["T01", "T02"], "D01")
            return real(*args)

        with patch("engine.agents.call", side_effect=change):
            runner.run(self.root, "F01", tid="T01")
        self.assertEqual(self.view()["tasks"][0]["state"], "changed")

    def test_corrupt_record_is_visible_and_original_preserved(self):
        runner.run(self.root, "F01")
        path = records.reportfile(self.root, next(r for r in self.runs() if r.get("task") == "T01"))
        atomic(path, "incomplete")
        self.assertIn("읽을 수 없음", cli(self.root, "render", expect=1))
        self.assertEqual(read_text(path), "incomplete")
        self.assertEqual(self.view()["tasks"][0]["state"], "unreadable")
        atomic(self.root / "BOARD.md", "damaged")
        cli(self.root, "status", expect=2)
        self.assertIn("읽을 수 없습니다", read_text(self.root / "Conductor.html"))
        self.assertEqual(read_text(self.root / "BOARD.md"), "damaged")

    def test_no_cli_or_wrong_workspace_fallback(self):
        with patch("subprocess.Popen") as proc:
            with self.assertRaises(Problem):
                runner.run(self.root, "F01", live=True)
            other = self.root.parent / "other"
            records.init(other, "Test", "cli")
            conductor.sample(other, False)
            atomic(other / "config.toml", read_text(self.root / "config.toml"))
            for live in [True, False]:
                with self.assertRaises(Problem):
                    runner.run(other, "F01", live=live)
            proc.assert_not_called()

    def test_no_unsafe_paths_or_source_in_snapshot(self):
        for path in [
            "../config.toml",
            "SignalRx/../config.toml",
            "C:/x",
            "SignalRx/.env",
            "SignalRx/CON",
            "SignalRx/a\\b",
        ]:
            with self.assertRaises(Problem):
                runner.review(self.root, files=[path])
        runner.run(self.root, "F01")
        html = read_text(self.root / "Conductor.html")
        self.assertNotIn("bool signal_expired", html)
        for session in records.sessions(self.root).values():
            self.assertNotIn(session["id"], html)
        self.assertNotIn(str(self.root), html)

    def test_multi_role_session_isolation(self):
        plan = decode(read_text(BASE / "examples/F01.json"))
        plan.update(id="F04", tasks=[dict(plan["tasks"][0], id="T06", role="analysis")])
        with records.transaction(self.root) as (b, _):
            records.add_plan(self.root, b, plan)
            records.save(self.root, b)
        runner.run(self.root, "F01", tid="T01")
        runner.run(self.root, "F04")
        self.assertEqual(len(records.sessions(self.root)), 2)
        self.assertFalse(self.runs()[-1]["resumed"])

    def test_swapped_session_ids_stop_before_launch(self):
        runner.run(self.root, "F01")
        data = records.sessions(self.root)
        left, right = data.values()
        left["id"], right["id"] = right["id"], left["id"]
        atomic(self.root / "sessions.json", encode(data))
        with patch("engine.agents.call") as call:
            with self.assertRaises(Problem):
                runner.run(self.root, "F01", tid="T01", redo=True)
            call.assert_not_called()

    def test_out_of_scope_change_stops_release(self):
        real = agents.call

        def stray(*args):
            atomic(self.file.with_name("another.c"), "unexpected")
            return real(*args)

        with patch("engine.agents.call", side_effect=stray):
            job = runner.run_one(self.root, "T01")
        self.assertEqual(job["state"], "failed")
        self.assertIn("범위", job["error"])
        self.assertEqual(records.sessions(self.root), {})

    def test_unexpected_model_disclosed_as_failure(self):
        real = agents.call

        def other(*args):
            sid, report, actual = real(*args)
            actual["model"] = "other"
            return sid, report, actual

        with patch("engine.agents.call", side_effect=other):
            job = runner.run_one(self.root, "T01")
        self.assertEqual(job["state"], "failed")
        self.assertEqual(self.runs()[0]["observed"]["model"], "other")
        self.assertEqual(records.sessions(self.root), {})

    def test_review_keeps_immutable_snapshot_if_changed_midway(self):
        real = agents.call

        def update(*args):
            atomic(self.file, read_text(self.file).replace("> 500U", ">= 500U"))
            return real(*args)

        with patch("engine.agents.call", side_effect=update):
            runner.review(self.root, files=["SignalRx/SignalRx.c"])
        review = self.view()["reviews"][0]
        self.assertEqual(len(review["report"]["findings"]), 1)
        self.assertTrue(review["stale"])

    def test_report_with_wrong_content_cannot_be_silently_used(self):
        row = runner.run_one(self.root, "T01")
        file = records.reportfile(self.root, row)
        atomic(file, read_text(file).replace("합성 보고", "다른 작업"))
        self.assertIn("읽을 수 없음", cli(self.root, "status", expect=1))
        with self.assertRaises(Problem):
            runner.run_one(self.root, "T01", redo=True)

    def test_targeted_stop_while_other_module_finishes_then_fresh_handoff(self):
        with ThreadPoolExecutor(1) as pool:
            pending = pool.submit(
                runner.run, self.root, "F01", simulations={"T01": {"delay": 15}, "T02": {"delay": 0.65}}
            )
            for _ in range(200):
                working = runner.active(self.board())
                if len(working) == 2:
                    break
                time.sleep(0.02)
            rid = next(r["id"] for r in working if r["task"] == "T01")
            summary = cli(self.root, "status")
            self.assertIn(rid, summary)
            self.assertIn("SignalRx", summary)
            self.assertIn('"stopped"', cli(self.root, "stop", rid))
            results = pending.result(timeout=4)
        self.assertEqual(
            {r["module"]: r["state"] for r in results}, {"SignalRx": "stopped", "LightCtrl": "done"}
        )
        self.assertEqual(len(records.sessions(self.root)), 1)
        self.assertEqual([r["module"] for r in self.view()["reviews"]], ["LightCtrl"])
        self.assertEqual(self.view()["tasks"][0]["state"], "stopped")
        self.assertIn("실행 중인 번호", cli(self.root, "stop", rid, expect=2))
        self.assertEqual(runner.run(self.root, "F01"), [])
        with patch("engine.agents.call", wraps=agents.call) as call:
            runner.run(
                self.root,
                "F01",
                tid="T01",
                redo=True,
                fresh=True,
                instruction="499, 500, 501 경계 점검",
            )
            packet = call.call_args_list[0].args[4]
            self.assertEqual(packet["previous_run"]["state"], "stopped")
            self.assertEqual(packet["instruction"], "499, 500, 501 경계 점검")
            self.assertNotIn("instruction", call.call_args_list[-1].args[4])
        self.assertEqual(len(self.view()["reviews"]), 2)
        with patch("engine.agents.call", wraps=agents.call) as call:
            runner.run(self.root, "F01", tid="T01", redo=True, fresh=True)
            new = call.call_args.args
            self.assertIsNone(new[5])
            self.assertNotIn("instruction", new[4])
            self.assertIn("합성 보고", new[4]["handoff"]["summary"])

    def test_stop_only_affects_review(self):
        runner.run(self.root, "F01")
        before = records.sessions(self.root)
        with ThreadPoolExecutor(1) as pool:
            review = pool.submit(runner.review, self.root, "F01", simulation={"delay": 15})
            for _ in range(200):
                working = runner.active(self.board())
                if working:
                    break
                time.sleep(0.02)
            self.assertEqual(working[0]["role"], "review")
            self.assertIn("stopped", cli(self.root, "stop", working[0]["id"]))
            self.assertEqual(review.result(timeout=4)["state"], "stopped")
        self.assertEqual(before, records.sessions(self.root))
        self.assertEqual(self.view()["tasks"][0]["state"], "done")
        self.assertNotIn("report", self.view()["reviews"][0])

    def test_timeout_returns_failure_and_no_implicit_retry(self):
        cfg = self.root / "config.toml"
        atomic(cfg, read_text(cfg).replace("timeout_seconds = 1200", "timeout_seconds = 1"))
        row = runner.run_one(self.root, "T01", simulation={"delay": 15})
        self.assertEqual(row["state"], "failed")
        self.assertIn("제한 시간", row["error"])
        self.assertEqual(len(self.runs()), 1)
        self.assertEqual(records.sessions(self.root), {})

    def test_missing_session_file_requires_explicit_fresh_and_retains_handoff(self):
        runner.run(self.root, "F01")
        (self.root / "sessions.json").rename(self.root / "lost.json")
        with self.assertRaises(Problem):
            runner.run(self.root, "F01", tid="T01", redo=True)
        with patch("engine.agents.call", wraps=agents.call) as call:
            runner.run(self.root, "F01", tid="T01", redo=True, fresh=True)
            self.assertIn("합성 보고", call.call_args.args[4]["handoff"]["summary"])
        self.assertEqual(len(records.sessions(self.root)), 1)
        with self.assertRaises(Problem):
            runner.run(self.root, "F01", tid="T02", redo=True)

    def test_review_and_fresh_worker_forbid_reused_id(self):
        runner.run_one(self.root, "T01")
        real = agents.call
        sid = next(iter(records.sessions(self.root).values()))["id"]

        def replay(*args):
            _, report, actual = real(*args)
            return sid, report, actual

        with patch("engine.agents.call", side_effect=replay):
            row = runner.review(self.root, "F01")
            self.assertEqual(row["state"], "failed")
            row = runner.run_one(self.root, "T01", redo=True, fresh=True)
            self.assertEqual(row["state"], "failed")

    def test_review_never_reuses_a_previous_review_session(self):
        real = agents.call

        def repeated(*args):
            _, report, actual = real(*args)
            return "same-previous-review", report, actual

        with patch("engine.agents.call", side_effect=repeated):
            self.assertEqual(runner.review(self.root, "F01")["state"], "done")
            self.assertEqual(runner.review(self.root, "F01")["state"], "failed")
        self.assertEqual(records.sessions(self.root), {})
        self.assertNotIn("same-previous-review", read_text(self.root / "Conductor.html"))

    def test_non_default_workspace_locates_coordinator_script(self):
        import shlex

        instructions = read_text(self.root / "CLAUDE.md")
        command = instructions.split(chr(96), 2)[1]
        file = shlex.split(command)[1]
        self.assertEqual((self.root / file).resolve(), BASE / "conductor.py")

    def test_manual_review_can_start_before_any_plan(self):
        other = self.root.parent / "no-plan"
        records.init(other, "Direct", "demo")
        atomic(other / "work/Single/a.c", read_text(self.file))
        row = runner.review(other, files=["Single/a.c"])
        self.assertEqual(row["findings"], {"Critical": 0, "Major": 1, "Minor": 0})
        self.assertEqual(records.load(other)[0]["tasks"], [])
        self.assertEqual(records.sessions(other), {})

    def test_missing_board_hides_previous_dashboard_without_recreating_history(self):
        runner.run(self.root, "F01")
        (self.root / "BOARD.md").rename(self.root / "previous.md")
        self.assertIn("읽을 수 없음", cli(self.root, "status", expect=2))
        self.assertIn("읽을 수 없습니다", read_text(self.root / "Conductor.html"))
        self.assertNotIn("BodyControl", read_text(self.root / "Conductor.html"))
        self.assertFalse((self.root / "BOARD.md").exists())

    def test_empty_final_source_is_not_complete(self):
        atomic(self.file, "\n")
        rows = runner.run(self.root, "F01")
        self.assertEqual(next(r for r in rows if r["module"] == "SignalRx")["state"], "failed")
        self.assertEqual([r["module"] for r in self.view()["reviews"]], ["LightCtrl"])
        self.assertEqual(len(records.sessions(self.root)), 1)

    def test_reference_public_declaration_is_reviewed_and_not_writable(self):
        ref = self.file.with_name("SignalRx.h")
        atomic(ref, "bool signal_expired(uint32_t elapsed_ms);\n")
        spec = decode(read_text(BASE / "examples/F01.json"))
        spec.update(id="F05", tasks=[dict(spec["tasks"][0], id="T10", context=["SignalRx.h"])])
        with records.transaction(self.root) as (b, _):
            records.add_plan(self.root, b, spec)
            records.save(self.root, b)
        runner.run(self.root, "F05")
        self.assertEqual(
            self.view()["reviews"][0]["files"], ["SignalRx/SignalRx.c", "SignalRx/SignalRx.h"]
        )
        real = agents.call

        def mutate(*args):
            atomic(ref, "bool signal_expired(int ms);\n")
            return real(*args)

        with patch("engine.agents.call", side_effect=mutate):
            row = runner.run_one(self.root, "T10", redo=True)
        self.assertEqual(row["state"], "failed")
        self.assertTrue(self.view()["reviews"][0]["stale"])
