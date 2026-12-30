"""Independent module scheduling, opt-in integration and 2.3 history compatibility."""

from unittest.mock import patch

from test_console import Workspace

from engine import agents, records, runner, tickets
from engine.common import Problem, atomic, read_text
from engine.desk import Desk


class ModuleReviews(Workspace):
    def setUp(self):
        super().setUp()
        self.desk.delay = 0.01

    def reviews(self):
        return self.desk.state()["reviews"]

    def test_blocked_sibling_cannot_delay_review_or_trigger_another_one(self):
        self.submit("run", ["T02", "T01"])
        real = agents.call

        def block(root, settings, mode, run, packet, previous, simulation):
            return real(root, settings, mode, run, packet, previous, {"blocked": True})

        with patch.object(agents, "call", side_effect=block):
            self.desk.work()
        self.assertEqual(self.state("T02")["state"], "blocked")
        self.desk.work()
        self.assertEqual([j["review_tasks"] for j in tickets.waiting(self.load())], [["T01"]])
        self.desk.work()
        (first,) = self.reviews()
        self.assertEqual(first["files"], ["SignalRx/SignalRx.c"])
        self.assertEqual(first["review_scope"], "module")
        self.assertTrue(first["automatic"] and first["current"])
        self.submit("run", ["T02"], instruction="만료 신호 확인")
        self.desk.work()
        self.assertTrue(self.state("T02")["history"][0]["resumed"])
        self.desk.work()
        last, earlier = self.reviews()
        self.assertEqual(last["review_tasks"], ["T02"])
        self.assertEqual(earlier["id"], first["id"])
        self.assertFalse(self.desk.work())

    def test_two_implementation_tasks_in_one_module_wait_for_each_other(self):
        with records.transaction(self.root) as (b, _):
            raw = {k: v for k, v in b["tasks"][0].items() if k != "feature"}
            tasks = [dict(raw, id="T06"), dict(raw, id="T07", files=["Other.c"])]
            records.add_plan(self.root, b, {"id": "F04", "title": "다른 기능", "tasks": tasks})
            records.save(self.root, b)
        atomic(self.file.with_name("Other.c"), "int x;")
        self.submit("run", ["T06"])
        self.desk.work()
        self.assertFalse(tickets.waiting(self.load()))
        self.submit("run", ["T07"])
        self.desk.work()
        self.desk.work()
        (review,) = self.reviews()
        self.assertEqual(review["review_tasks"], ["T06", "T07"])
        self.assertEqual(review["feature"], "F04")
        self.assertEqual(review["files"], ["SignalRx/Other.c", "SignalRx/SignalRx.c"])
        self.assertFalse(self.desk.work())

    def test_explicit_integration_keeps_module_findings_and_no_private_history(self):
        runner.run(self.root, "F01")
        self.submit("review", ["T01", "T02"])
        with patch.object(agents, "call", wraps=agents.call) as call:
            self.desk.work()
        args = call.call_args.args
        self.assertIsNone(args[5])
        self.assertEqual(set(args[4]), {"instructions", "output", "files"})
        self.assertIn("인터페이스", args[4]["instructions"])
        combined, left, right = self.reviews()
        self.assertEqual(combined["review_scope"], "integration")
        self.assertFalse(combined["automatic"])
        self.assertEqual(combined["review_tasks"], ["T01", "T02"])
        self.assertTrue(all(r["current"] for r in (combined, left, right)))
        self.assertEqual(len(combined["report"]["findings"]), 2)
        self.assertTrue(combined["report"]["unverified"])
        self.submit("review", ["T01", "T02"], files=["SignalRx/SignalRx.c"])
        self.desk.work()
        newest, integration, *prior = self.reviews()
        self.assertEqual(newest["review_tasks"], ["T01"])
        self.assertEqual(newest["review_scope"], "module")
        self.assertTrue(integration["current"] and newest["current"])
        old = next(r for r in prior if r["module"] == "SignalRx")
        self.assertFalse(old["current"])
        with self.assertRaises(Problem):
            self.submit("run", ["T01"], fix={"id": old["id"], "index": 0})
        self.submit("run", ["T01"], fix={"id": integration["id"], "index": 0})

    def test_queued_integration_fix_rechecks_other_modules_before_dispatch(self):
        runner.run(self.root, "F01")
        result = runner.review(self.root, "F01")
        self.submit("run", ["T01"], fix={"id": result["id"], "index": 0})
        sibling = self.root / "work/LightCtrl/LightCtrl.c"
        atomic(sibling, read_text(sibling) + "/* changed after confirmation */")
        with patch.object(agents, "call") as model:
            self.desk.work()
            model.assert_not_called()
        self.assertEqual(self.load()["desk"]["jobs"][-1]["state"], "failed")
        self.assertTrue(self.reviews()[0]["stale"])
        self.assertEqual(len(self.state("T01")["history"]), 1)

    def test_pending_worker_has_priority_and_same_version_review_is_not_duplicated(self):
        self.submit("run", ["T01"])
        self.desk.work()
        (queued,) = tickets.waiting(self.load())
        self.assertTrue(queued["automatic"])
        self.submit("run", ["T01"])
        self.desk.work()
        self.assertEqual(len(self.state("T01")["history"]), 2)
        self.assertEqual(self.reviews(), [])
        self.desk.work()
        self.assertEqual(len(self.reviews()), 1)
        self.assertFalse(self.desk.work())

    def test_changed_snapshot_in_queue_is_not_dispatched(self):
        self.submit("run", ["T01"])
        self.desk.work()
        atomic(self.file, read_text(self.file) + "/* user edit */")
        with patch.object(agents, "call") as model:
            self.desk.work()
            model.assert_not_called()
        self.assertEqual(self.state("T01")["state"], "changed")
        self.assertFalse(self.reviews())
        self.assertFalse(tickets.waiting(self.load()))

    def test_legacy_workspace_open_twice_does_not_create_new_paid_work(self):
        for tid in ("T01", "T02"):
            runner.run_one(self.root, tid)
        runner.review(self.root, "F01")
        with records.transaction(self.root) as (b, _):
            for row in b["runs"]:
                row.pop("review_policy", None)
                if row["role"] == "review":
                    row["automatic"] = True
                    row.pop("review_scope")
                    row.pop("review_tasks")
            records.save(self.root, b)
        with patch.object(agents, "call") as model:
            for _ in range(2):
                with Desk(self.root) as desk:
                    view = desk.state()
                    self.assertFalse(view["jobs"])
                    self.assertEqual(len(view["reviews"]), 1)
                    self.assertEqual(view["reviews"][0]["review_scope"], "legacy")
                    self.assertEqual(len(view["reviews"][0]["report"]["findings"]), 2)
            self.assertEqual(runner.run(self.root, "F01"), [])
            model.assert_not_called()
        runner.run(self.root, "F01", tid="T02", redo=True)
        self.assertEqual([r["review_scope"] for r in self.reviews()], ["module", "legacy"])

    def test_old_queued_feature_review_is_not_converted_or_fanned_out(self):
        for tid in ("T01", "T02"):
            runner.run_one(self.root, tid)
        self.submit("review", ["T01", "T02"])
        with records.transaction(self.root) as (b, _):
            for row in b["runs"]:
                row.pop("review_policy")
            (job,) = tickets.waiting(b)
            job["automatic"] = True
            job.pop("review_scope")
            records.save(self.root, b)
        with Desk(self.root) as desk:
            self.assertTrue(desk.state()["paused"])
            self.assertEqual(len(tickets.waiting(self.load())), 1)
            self.assertFalse(self.reviews())
        self.submit("resumeQueue")
        self.desk.work()
        self.assertEqual([r["review_scope"] for r in self.reviews()], ["legacy"])
        self.assertFalse(self.desk.work())

    def test_legacy_selected_file_does_not_attach_unrelated_tasks(self):
        self.submit("review", ["T01", "T02"], files=["SignalRx/SignalRx.c"])
        with records.transaction(self.root) as (b, _):
            (job,) = tickets.waiting(b)
            job.pop("review_scope")
            job["review_tasks"] = ["T01", "T02"]  # Stored this way by 2.3.1
            records.save(self.root, b)
        self.desk.work()
        (row,) = self.reviews()
        self.assertEqual(row["review_tasks"], ["T01"])
        self.assertEqual(row["review_scope"], "module")
        self.assertFalse(row["automatic"])

    def test_mismatched_review_scope_and_targets_are_rejected_on_load(self):
        self.submit("review", ["T01"])
        self.desk.work()
        board = self.load()
        for change in (
            {"review_tasks": ["T02"]},
            {"review_tasks": ["T01", "T01"]},
            {"modules": ["LightCtrl"]},
            {"review_scope": "integration"},
        ):
            with self.subTest(change=change):
                records.save(self.root, dict(board, runs=[dict(board["runs"][0], **change)]))
                with self.assertRaises(Problem):
                    self.load()
