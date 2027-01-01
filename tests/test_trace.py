"""Domain, concurrency, CLI and authenticated API checks using disposable workspaces."""

import shutil
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

from phase24 import serve
from phase31 import approve, driver_trial, exercise
from test_workflow import cli

from engine import (
    agents,
    coordinator,
    drafts,
    records,
    runner,
    study,
    trace_cli,
)
from engine.common import Problem, atomic, decode, encode, read_text
from engine.desk import Desk


class TraceCases(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.base = Path(self.folder.name).resolve()
        self.root = self.base / "한글 작업"
        info = trace_cli.sample(self.root)
        self.sid = info["study"]
        self.desk = Desk(self.root, delay=0.01)
        self.spec = self.root / "specs/Beacon 2.0.txt"
        self.file = self.root / "work/LightCtrl/LightCtrl.c"

    def query(self, op, **fields):
        return self.desk.trace({"op": op, "study": self.sid, **fields})

    def save(self, body):
        return self.desk.action(
            {"confirmed": True, "nonce": "N" + body["stamp"], "study": self.sid, **body}
        )

    def slot(self, module, focus=None):
        choice = {"module": module, "files": [module + ".c"]}
        if focus:
            choice["focus"] = focus
        options = {"modules": [choice]}
        view = self.query("plan", **options)
        return {"action": "assignStudy", "stamp": view["stamp"], **options}

    def card(self, ids, nonce="card", **extra):
        return self.desk.action(
            {
                "action": "decide",
                **({"study": self.sid, "question": "Q001"} if not extra.get("replaces") else {}),
                "tasks": ids,
                "nonce": nonce,
                "stamps": {t["id"]: t["stamp"] for t in self.desk.state()["tasks"] if t["id"] in ids},
                "answer": "400 ms",
                "source": "합성",
                **extra,
            }
        )

    def answer(self, key="Q001", value="400 ms", replaces=None):
        return approve(self.desk, self.sid, key, value, replaces)

    def test_end_to_end_and_concurrent_replacement(self):
        self.assertEqual(list(exercise(self.base / "회귀")), ["T1", "T2", "T3", "T4", "T5"])

    def test_mixed_checks_reach_trace_coordinator_and_next_worker(self):
        self.answer()
        run = runner.run_one(self.root, "T02")
        with records.transaction(self.root) as (b, ds):
            task = b["tasks"][1]
            records.latest(b, task)["auto"] = {"sil": "failed"}
            records.check(self.root, b, ds, task, {"run": run["id"], "build": "passed"})
            records.save(self.root, b)
        for view in (self.query("impact", question="Q001"), self.query("trace", requirement="RX-030")):
            text = trace_cli.describe(view)
            self.assertIn(run["id"] + " · 작업 완료 · 검증 실패", text)
            self.assertIn("자동 검증 · SIL 실패", text)
            self.assertIn("직접 확인 · 빌드 통과", text)
        self.desk.action({"action": "chat", "tasks": ["T02"], "area": "A01", "text": "현황", "nonce": "ask"})
        b, ds = records.load(self.root)
        packet = coordinator.context(self.root, b, ds, b["desk"]["messages"][-1])
        self.assertEqual(packet["tasks"][0]["verification"], "failed")
        self.assertIn("SIL 실패", coordinator.demo(packet)["reply"])
        with patch.object(agents, "call", wraps=agents.call) as called:
            runner.run_one(self.root, "T02", redo=True)
        prior = called.call_args.args[4]["previous_run"]
        self.assertEqual(prior["verification"], "failed")
        self.assertEqual(prior["user_check"]["build"], "passed")
        self.assertEqual(prior["auto"]["sil"], "failed")

    @unittest.skipUnless(shutil.which("node"), "Node runs local mock CLI processes only")
    def test_three_local_cli_contracts_resume_and_provider_handoff(self):
        root = self.base / "isolated adapters"
        area = study.sample(root)
        with records.transaction(root) as (board, _):
            board["mode"] = "cli"
            records.save(root, board)
        driver_trial(root, study.run(root, area)["id"])

    def test_tampered_related_tasks_or_decision_links_do_not_silently_narrow_scope(self):
        b, _ = records.load(self.root)
        original = read_text(self.root / "BOARD.md")
        b["tasks"][1]["basis"].update(questions=[], required=[])
        records.save(self.root, b)
        with self.assertRaises(Problem):
            self.query("impact", question="Q001")
        with self.assertRaises(Problem):
            runner.run_one(self.root, "T02")
        atomic(self.root / "BOARD.md", original)
        self.answer()
        b, ds = records.load(self.root)
        ds[0]["link"]["requirements"].append("MIR-030")
        atomic(self.root / "DECISIONS.md", records.render_md("결정", ds))
        with self.assertRaises(Problem):
            self.query("trace", requirement="MIR-030")
        with self.assertRaises(Problem):
            runner.run_one(self.root, "T02")

    def test_no_generic_decision_discharges_a_specific_question(self):
        self.desk.action(
            {
                "action": "decide",
                "tasks": ["T01", "T02"],
                "answer": "other",
                "source": "test",
                "nonce": "note",
                "stamps": {t["id"]: t["stamp"] for t in self.desk.state()["tasks"][:2]},
            }
        )
        self.assertNotIn("link", records.load(self.root)[1][0])
        self.assertEqual(self.desk.state()["tasks"][0]["answerTargets"], ["T01", "T02"])
        for field in ({"study": "S9"}, {"question": "Q002"}, {"question": "Q004"}):
            with self.subTest(field=field), self.assertRaises(Problem):
                self.card(["T01", "T02"], **field)
        with patch.object(agents, "call") as call, self.assertRaises(Problem):
            runner.run_one(self.root, "T01", redo=True)
        call.assert_not_called()
        self.assertEqual(self.desk.state()["tasks"][0]["pendingQuestions"], ["Q001"])
        self.assertEqual(self.answer()["tasks"], ["T01", "T02"])

    def test_one_card_one_confirmation_with_exact_scope(self):
        for ids in (["T02"], ["T01", "T02", "T03"], ["T04", "T05"]):
            with self.subTest(ids=ids), self.assertRaises(Problem):
                self.card(ids)
        self.assertFalse(records.load(self.root)[1])
        result = self.card(["T02", "T01"])
        self.assertEqual(result["tasks"], ["T01", "T02"])
        self.assertEqual(result["decision"], "D01")
        self.assertFalse(self.desk.state()["jobs"])
        with self.assertRaises(Problem):
            self.card(["T01", "T02", "T05"], "wrong", replaces="D01")
        self.assertEqual(self.card(["T01", "T02"], "ok", replaces="D01")["decision"], "D02")
        with records.transaction(self.root) as (board, ds), self.assertRaises(Problem):
            records.decide(self.root, board, ds, "BAD", "other", "test", ["T01", "T02"], "D02")

    def test_two_different_answers_confirmed_at_once_cannot_both_become_current(self):
        def prepare(value):
            fields = {"question": "Q001", "answer": value, "source": "test"}
            return {
                "action": "answerQuestion",
                "stamp": self.query("impact", **fields)["stamp"],
                **fields,
            }

        def submit(payload):
            try:
                return self.save(payload)["decision"]
            except Problem:
                return "stale"

        requests = [prepare("400 ms"), prepare("500 ms")]
        with ThreadPoolExecutor(2) as pool:
            self.assertCountEqual(pool.map(submit, requests), ["D01", "stale"])
        self.assertEqual(len(records.load(self.root)[1]), 1)
        self.assertFalse(self.desk.state()["jobs"])

    def test_second_required_question_and_repeated_default_titles(self):
        atomic(self.spec, read_text(self.spec).replace("MIR-050 Note", "MIR-050 Rule"))
        self.sid = study.run(self.root, "A01")["id"]
        self.save(self.slot("MirrorCtrl"))
        before = self.desk.state()
        self.assertNotEqual(before["features"][0]["title"], before["features"][1]["title"])
        self.assertEqual(before["tasks"][-1]["pendingQuestions"], ["Q003", "Q004"])
        self.card(["T06"], "first", question="Q003")
        after = self.desk.state()["tasks"][-1]
        self.assertEqual(after["pendingQuestions"], ["Q004"])
        self.assertEqual(after["state"], "question")
        self.assertIn("Q004", after["question"])
        with self.assertRaises(Problem):
            self.card(["T06"], "stale", question="Q003")
        with patch.object(agents, "call") as call:
            self.assertEqual(runner.run(self.root, "F02", decision="D01"), [])
            call.assert_not_called()
        self.card(["T06"], "last", question="Q004")
        self.assertEqual(self.desk.state()["tasks"][-1]["state"], "ready")
        with patch.object(agents, "call", wraps=agents.call) as call:
            runner.run_one(self.root, "T06")
        self.assertEqual([x["id"] for x in call.call_args.args[4]["decisions"]], ["D01", "D02"])

    def test_preview_is_bound_to_input_file_answer_and_prior_decision(self):
        args = {"question": "Q001", "answer": "400ms", "source": "fixture"}
        stamp = self.query("impact", **args)["stamp"]
        request = {"action": "answerQuestion", "stamp": stamp, **args}
        with self.assertRaises(Problem):
            self.save({**request, "answer": "500ms"})
        with self.assertRaises(Problem):
            self.save({**request, "source": "other"})
        with self.assertRaises(Problem):
            self.save({**request, "tasks": ["T01", "T02", "T03"]})
        atomic(self.file, "updated")
        with self.assertRaises(Problem):
            self.save(request)
        self.assertFalse(records.load(self.root)[1])
        confirmed = self.answer()
        self.assertEqual(confirmed["decision"], "D01")
        with self.assertRaises(Problem):
            self.answer("Q001", "obsolete", None)
        self.answer("Q001", "new", "D01")
        with self.assertRaises(Problem):
            self.answer("Q001", "old", "D01")

    def test_before_assignment_then_new_ticket_inherits_only_the_current_answer(self):
        other = self.base / "new"
        area = study.sample(other)
        data = study.run(other, area)
        blank = Desk(other)
        first = approve(blank, data["id"], "Q001", "400")
        self.assertEqual(first["tasks"], [])
        approve(blank, data["id"], "Q001", "500", "D01")
        for name in ("LightCtrl", "MirrorCtrl"):
            atomic(other / "work" / name / (name + ".c"), "// source\n")
        body = {
            "study": data["id"],
            "modules": [{"module": n, "files": [n + ".c"]} for n in ("LightCtrl", "MirrorCtrl")],
        }
        view = blank.trace({"op": "plan", **body})
        self.assertEqual([t["decisions"] for t in view["tasks"]], [["D02"], []])
        blank.action(
            {
                "nonce": "assign",
                "action": "assignStudy",
                "confirmed": True,
                "stamp": view["stamp"],
                **body,
            }
        )
        current = blank.state()
        self.assertEqual([t["state"] for t in current["tasks"]], ["ready", "question"])
        self.assertEqual(current["decisions"][1]["confirmed_tasks"], [])
        self.assertEqual(current["decisions"][1]["tasks"], ["T01"])
        self.assertEqual(records.load(other)[1][1]["tasks"], [])
        with patch.object(agents, "call", wraps=agents.call) as calls:
            runner.run_one(other, "T01")
        self.assertEqual([d["id"] for d in calls.call_args.args[4]["decisions"]], ["D02"])

    def test_focus_limits_impact_in_same_module_and_coordinator(self):
        target = self.slot("LightCtrl", ["LC-011"])
        tid = self.save(target)["tasks"][0]
        view = self.query("impact", question="Q001")
        self.assertNotIn(tid, [t["task"] for t in view["tasks"]])
        self.answer()
        with patch.object(agents, "call", wraps=agents.call) as calls:
            runner.run_one(self.root, tid)
        packet = calls.call_args.args[4]
        self.assertEqual(packet["decisions"], [])
        self.assertNotIn("RX-030", encode(packet))
        self.assertNotIn("LC-030", encode(packet))
        self.assertIn("LC-011", encode(packet))
        b, ds = records.load(self.root)
        context = study.context(self.root, b, "A01", {"LightCtrl"}, task_ids={tid}, decisions=ds)
        self.assertNotIn("RX-030", encode(context))
        self.assertNotIn("400 ms", encode(context))
        self.assertEqual(self.save(self.slot("LightCtrl", ["LC-030"]))["tasks"], ["T07"])
        self.assertEqual(self.desk.state()["tasks"][-1]["decisions"], ["D01"])
        self.assertEqual(len(self.query("trace", requirement="RX-030")["tasks"]), 3)

    def test_scope_cannot_escape_or_change_after_preview(self):
        for choice in (
            {"module": "SignalRx", "files": ["../x.c"]},
            {"module": "SignalRx", "files": ["a.c"], "focus": ["MIR-030"]},
            {"module": "NoModule", "files": ["x.c"]},
            {"module": "LightCtrl", "files": ["x.c"], "stage": 6},
            {"module": "SignalRx", "files": ["x.c"], "context": ["X.c"]},
        ):
            with self.subTest(case=choice), self.assertRaises(Problem):
                self.query("plan", modules=[choice])
        first = self.slot("LightCtrl")
        atomic(self.file, "changed")
        with self.assertRaises(Problem):
            self.save(first)
        self.assertEqual(len(self.desk.state()["tasks"]), 5)
        second = self.slot("LightCtrl")
        self.assertEqual(self.save(second), self.save(second))
        self.assertEqual(len(self.desk.state()["tasks"]), 6)
        self.assertFalse(self.desk.state()["jobs"])

    def test_unlinked_and_unknown_are_not_broadly_assigned(self):
        self.desk.action(
            {
                "nonce": "p",
                "action": "plan",
                "area": "A01",
                "confirmed": True,
                "plan": {
                    "title": "다른 목적",
                    "tasks": [
                        {
                            "module": "SignalRx",
                            "files": ["unrelated.c"],
                            "source": "스레드",
                            "goal": "독립 파일",
                            "accept": "확인",
                        }
                    ],
                },
            }
        )
        args = {"question": "Q001", "answer": "400 ms", "source": "test"}
        view = self.query("impact", **args)
        self.assertTrue(view["uncertain"])
        self.assertEqual(view["unlinked"], ["T06"])
        with self.assertRaises(Problem):
            self.answer()
        request = {"action": "answerQuestion", "stamp": view["stamp"], "acceptUnknown": True, **args}
        self.assertEqual(self.save(request)["tasks"], ["T01", "T02"])
        self.assertFalse(self.desk.state()["tasks"][-1]["decisions"])
        self.assertTrue(self.query("trace", requirement="RX-030")["uncertain"])

    def test_a_newer_release_leaves_the_threads_of_this_one_alone(self):
        self.answer()
        with patch.object(agents, "call", wraps=agents.call):
            runner.run_one(self.root, "T02")
        before = [t["state"] for t in self.desk.state()["tasks"]]
        with records.transaction(self.root) as (b, _):
            b["release"] = "3.0"
            records.save(self.root, b)
        board = self.desk.state()
        self.assertEqual([t["state"] for t in board["tasks"]], before)
        self.assertEqual(board["tasks"][1]["state"], "done")
        self.assertEqual(board["specs"]["A01"]["state"], "missing")
        self.assertEqual(runner.run_one(self.root, "T02", redo=True)["state"], "done")
        atomic(self.spec, read_text(self.spec).replace("400 ms", "300 ms"))
        self.assertTrue(self.desk.state()["tasks"][1]["sourceChanged"])

    def test_stale_source_blocks_run_adoption_and_manual_ack_but_keeps_history(self):
        self.answer()
        unchanged = self.file.read_bytes()
        original = read_text(self.spec)
        call = agents.call

        def swap(root, settings, mode, run, packet, previous, simulation):
            atomic(run["_cwd"] / "LightCtrl.c", "/* generated from an older document */\n")
            atomic(self.spec, original.replace("400 ms", "300 ms"))
            return call(root, settings, mode, run, packet, previous, simulation)

        with patch.object(agents, "call", side_effect=swap):
            row = runner.run_one(self.root, "T02")
        self.assertEqual(row["state"], "failed")
        self.assertIn("사양", row["error"])
        self.assertEqual(self.file.read_bytes(), unchanged)
        item = self.desk.state()["tasks"][1]
        self.assertTrue(item["sourceChanged"])
        self.assertEqual(item["state"], "changed")
        draft = drafts.compare(self.root, row["id"])
        self.assertIn("사양", draft["reason"])
        with records.transaction(self.root) as (b, ds):
            with self.assertRaises(Problem):
                drafts.apply(self.root, b, ds, row["id"], draft["stamp"])
            with self.assertRaises(Problem):
                runner.acknowledge(self.root, b, ds, b["tasks"][1], item["stamp"])
        self.assertEqual(self.file.read_bytes(), unchanged)
        with patch.object(agents, "call") as called:
            with self.assertRaises(Problem):
                runner.run_one(self.root, "T02", redo=True)
            with self.assertRaises(Problem):
                self.answer("Q001", "300", "D01")
            called.assert_not_called()
        trace = self.query("trace", requirement="RX-030")
        self.assertTrue(trace["stale"])
        self.assertIn("400 ms", encode(trace["current"]))
        self.assertEqual(trace["tasks"][1]["runs"][0]["id"], row["id"])
        new = study.run(self.root, "A01")
        self.assertNotEqual(new["id"], self.sid)
        self.assertFalse(
            self.desk.trace({"op": "trace", "study": new["id"], "requirement": "RX-030"})["decisions"]
        )
        self.sid = new["id"]
        self.assertEqual(self.save(self.slot("LightCtrl"))["tasks"], ["T06"])
        fresh = self.desk.state()["tasks"][-1]
        self.assertEqual(fresh["pendingQuestions"], ["Q001"])
        self.assertFalse(fresh["decisions"])

    def test_queue_cannot_use_changed_answers_or_changed_source(self):
        self.answer()

        def enqueue(index, key):
            t = self.desk.state()["tasks"][index]
            self.desk.action(
                {"nonce": key, "action": "run", "tasks": [t["id"]], "stamps": {t["id"]: t["stamp"]}}
            )

        enqueue(0, "one")
        self.assertEqual(len(self.query("impact", question="Q001")["tasks"][0]["queued"]), 1)
        self.answer("Q001", "500", "D01")
        with patch.object(agents, "call") as called:
            self.assertTrue(self.desk.work())
            enqueue(1, "two")
            atomic(self.spec, "content changed\n")
            self.assertTrue(self.desk.work())
            called.assert_not_called()
        state = self.desk.state()
        self.assertEqual([j["state"] for j in state["jobs"]], ["failed", "failed"])
        self.assertFalse(records.load(self.root)[0]["runs"])

    def test_cli_preview_confirm_run_only_affected_then_historical_trace(self):
        ws = self.base / "cli space"
        demo = decode(cli(ws, "assign", "--sample", "--json"))
        self.assertEqual(demo["tasks"], ["T01", "T02", "T03", "T04", "T05"])
        cli(ws, "assign", "--sample", "--json", expect=2)
        cli(ws, "--live", "answer", "Q001", "--json", expect=2)
        args = ["answer", "Q001", "--answer", "400 ms", "--source", "합성 사양 담당자", "--json"]
        reply = decode(cli(ws, *args))
        self.assertEqual(reply["modules"], ["SignalRx", "LightCtrl"])
        self.assertFalse(records.load(ws)[1])
        cli(ws, *args, "--confirm", "invalid", expect=2)
        result = decode(cli(ws, *args, "--confirm", reply["stamp"]))
        self.assertEqual(result["decision"], "D01")
        self.assertFalse(records.load(ws)[0]["runs"])
        cli(ws, *args, "--confirm", reply["stamp"], expect=2)
        cli(ws, "run", "F01", "--decision", "D01", "--task", "T01", expect=2)
        cli(ws, "run", "F01", "--decision", "D01")
        before = records.load(ws)[0]["runs"]
        self.assertEqual(len(before), 4)
        cli(ws, "run", "F01", "--decision", "D01")
        self.assertEqual(records.load(ws)[0]["runs"], before)
        self.assertIn("D01", cli(ws, "trace", "RX-030"))
        self.assertEqual(len(decode(cli(ws, "trace", "RX-030", "--json"))["tasks"]), 2)
        args = ["assign", "--file", "LightCtrl/LightCtrl.c", "--focus", "LightCtrl/LC-011", "--json"]
        preview = decode(cli(ws, *args))
        self.assertFalse(preview["tasks"][0]["decisions"])
        self.assertEqual(decode(cli(ws, *args, "--confirm", preview["stamp"]))["tasks"], ["T06"])
        self.assertEqual(len(records.load(ws)[0]["runs"]), 4)

    def test_authenticated_preview_confirmation_and_trace(self):
        with serve(self.root) as client:

            def post(payload, path="/api/trace", auth=True):
                server = client.server
                connection = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                headers = {"Origin": server.origin, "Content-Type": "application/json"}
                if auth:
                    headers["X-Conductor"] = server.secret
                try:
                    connection.request("POST", path, encode(payload).encode(), headers)
                    result = connection.getresponse()
                    return result.status, decode(result.read().decode())
                finally:
                    connection.close()

            body = {"study": self.sid, "question": "Q001", "answer": "400 ms", "source": "합성 시험"}
            preview = {**body, "op": "impact"}
            self.assertEqual(post(preview, auth=False)[0], 403)
            self.assertEqual(post({**preview, "area": "A02"})[0], 409)
            self.assertEqual(post({**preview, "confirmed": True})[0], 409)
            code, view = post(preview)
            self.assertEqual(code, 200)
            self.assertEqual([t["task"] for t in view["tasks"]], ["T01", "T02"])
            self.assertFalse(records.load(self.root)[1])
            chosen = {**body, "action": "answerQuestion", "stamp": view["stamp"], "nonce": "confirm"}
            self.assertEqual(post(chosen, "/api/action")[0], 409)
            chosen["confirmed"] = True
            self.assertEqual(post(chosen, "/api/action", auth=False)[0], 403)
            first = post(chosen, "/api/action")
            self.assertEqual(first[0], 200)
            self.assertEqual(first, post(chosen, "/api/action"))
            self.assertEqual(post({**chosen, "answer": "500 ms"}, "/api/action")[0], 409)
            code, trace = post({"op": "trace", "study": self.sid, "requirement": "RX-030"})
            self.assertEqual(code, 200)
            self.assertEqual(trace["decisions"][0]["id"], "D01")
            self.assertNotIn("Keep RxValid true", encode(client.state()))
            body = {
                "study": self.sid,
                "modules": [{"module": "LightCtrl", "focus": ["LC-030"], "files": ["extra.c"]}],
            }
            code, plan = post({**body, "op": "plan"})
            self.assertEqual(code, 200)
            self.assertEqual(plan["tasks"][0]["decisions"], ["D01"])
            assign = {
                **body,
                "action": "assignStudy",
                "stamp": plan["stamp"],
                "confirmed": True,
                "nonce": "assign",
            }
            self.assertEqual(post(assign, "/api/action")[0], 200)
            self.assertEqual(client.state()["tasks"][-1]["decisions"], ["D01"])
            self.assertFalse(client.state()["jobs"])
