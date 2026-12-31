"""Coordinator proposals are human-approved, scoped and separate from execution."""

import copy

from test_console import Workspace

from engine import coordinator, planning, records, runner, tickets
from engine.common import Problem, atomic, encode

SAMPLE = {
    "title": "조명",
    "tasks": [
        {
            "module": "CabinLamp",
            "goal": "신호 확인",
            "source": "사양 2",
            "accept": "해제 조건 확인",
            "files": ["Lamp.c"],
        }
    ],
}


class PlanTests(Workspace):
    def chat(self, text, ids=()):
        self.submit("chat", ids, text=text)
        self.assertTrue(self.desk.talk())
        return self.desk.state()["messages"][-1]

    def test_live_proposal_repairs_catalog_paths_only(self):
        packet = {"catalog": planning.catalog(self.root), "tasks": []}
        tasks = [
            dict(SAMPLE["tasks"][0], module="SignalRx", files=[r".\work\SignalRx\SignalRx.c"]),
            dict(SAMPLE["tasks"][0], module="LightCtrl", files=["./LightCtrl.c"]),
        ]
        plan = dict(SAMPLE, tasks=tasks)
        reply = {"action": "plan", "reply": "등록 제안", "tasks": [], "plan": plan}
        fixed = coordinator.validate(reply, packet)["plan"]
        self.assertEqual([t["files"] for t in fixed["tasks"]], [["SignalRx.c"], ["LightCtrl.c"]])
        with self.assertRaises(Problem):
            planning.validate(plan)
        self.submit("plan", plan=fixed, confirmed=True)
        self.assertEqual([self.state(k)["state"] for k in ("T06", "T07")], ["ready", "ready"])
        self.assertFalse(tickets.waiting(self.load()))

    def test_proposal_reference_paths_and_rejections(self):
        names = ["Lamp.c", "include/Data.h"]
        catalog = {"modules": {"CabinLamp": names}}
        task = dict(SAMPLE["tasks"][0], context=[r"include\Data.h"])
        plan = dict(SAMPLE, tasks=[task])
        fixed = planning.validate(plan, catalog=catalog)
        self.assertEqual(fixed["tasks"][0]["context"], ["include/Data.h"])
        for path in (r"..\Lamp.c", "/Lamp.c", r"C:\Lamp.c", r"\\host\Lamp.c", "*.c",
                     "./missing.c", "./Lamp.c", "work/CabinLamp/../Lamp.c"):
            with self.subTest(path=path), self.assertRaises(Problem):
                task["context"] = [path]
                planning.validate(plan, catalog=catalog)
        names.append("CabinLamp/Lamp.c")
        task["context"] = ["CabinLamp/Lamp.c"]
        with self.assertRaises(Problem):
            planning.validate(plan, catalog=catalog)

    def test_propose_edit_register_only_and_replay(self):
        b = self.load()
        msg = self.chat("SignalRx와 LightCtrl 타임아웃 점검 작업을 등록해줘")
        self.assertEqual(msg["proposal"]["action"], "plan", msg)
        self.assertEqual(len(self.load()["tasks"]), len(b["tasks"]))
        plan = msg["proposal"]["plan"]
        self.assertEqual(len(plan["tasks"]), 2)
        plan["tasks"][0]["goal"] = "수신부 수정"
        plan["tasks"][0]["question"] = "확정 시점은?"
        body = self.body("plan", plan=plan, proposal=msg["id"], confirmed=True)
        self.assertEqual(self.desk.action(body), self.desk.action(body))
        with self.assertRaises(Problem):
            self.desk.action(dict(body, nonce="other"))
        result = self.load()
        self.assertEqual(len(result["features"]), len(b["features"]) + 1)
        self.assertEqual(result["tasks"][-2]["goal"], "수신부 수정")
        self.assertEqual(result["tasks"][-2]["feature"], "F04")
        self.assertEqual(result["tasks"][-2]["id"], "T06")
        self.assertEqual(result["tasks"][-1]["id"], "T07")
        self.assertEqual(self.state("T06")["state"], "question")
        self.assertEqual(self.state("T07")["state"], "ready")
        self.assertFalse(tickets.waiting(result))
        self.assertFalse(result["runs"])
        with self.assertRaises(Problem):
            self.submit("run", ["T06"])
        self.submit("decide", ["T06"], answer="확정", source="담당자")
        self.submit("run", ["T06"])
        self.assertEqual(len(tickets.waiting(self.load())), 1)

    def test_ambiguous_request_and_discard(self):
        msg = self.chat("새 작업 등록해줘")
        self.assertIsNone(msg["proposal"])
        msg = self.chat("새 모듈 CabinLamp 밝기 제어 CabinLamp.c 작업 등록해줘")
        self.assertEqual(msg["proposal"]["action"], "plan", msg)
        self.submit("discardPlan", proposal=msg["id"], confirmed=True)
        self.assertFalse((self.root / "work/CabinLamp").exists())
        with self.assertRaises(Problem):
            self.submit("plan", proposal=msg["id"], confirmed=True, plan=msg["proposal"]["plan"])
        self.assertEqual(len(self.load()["tasks"]), 5)

    def test_scoped_inventory_and_recheck_on_commit(self):
        sub = self.root / "work/SignalRx/include"
        sub.mkdir()
        atomic(sub / "Data.h", "RESTRICTED-CODE")
        atomic(sub / ".private.h", "HIDDEN")
        atomic(sub / "secrets.env", "SECRET")
        (sub / "link.c").symlink_to(self.file)
        self.submit("chat", ["T01"], text="SignalRx 타임아웃 작업 등록해줘")
        b, ds = records.load(self.root)
        packet = coordinator.context(self.root, b, ds, b["desk"]["messages"][-1])
        self.assertEqual(packet["catalog"]["modules"], {"SignalRx": ["SignalRx.c", "include/Data.h"]})
        for forbidden in (
            "RESTRICTED-CODE",
            "LightCtrl",
            "secrets.env",
            ".private.h",
            "link.c",
            "bool signal_expired",
        ):
            self.assertNotIn(forbidden, encode(packet))
        with self.assertRaises(Problem):
            coordinator.validate(
                {"reply": "확인", "action": "plan", "tasks": [], "plan": SAMPLE}, packet
            )
        self.desk.talk()
        msg = self.desk.state()["messages"][-1]
        self.assertEqual(msg["proposal"]["action"], "plan", msg)
        with self.assertRaises(Problem):
            self.submit("plan", proposal=msg["id"], confirmed=True, plan=SAMPLE)
        self.assertFalse((self.root / "work/CabinLamp").exists())

    def test_missing_module_cannot_run_until_file_exists(self):
        plan = copy.deepcopy(SAMPLE)
        plan["tasks"][0]["context"] = ["header/Lamp.h"]
        self.assertNotIn("CabinLamp", self.desk.catalog({})["modules"])
        self.submit("plan", plan=plan, confirmed=True)
        folder = self.root / "work/CabinLamp"
        self.assertTrue(folder.is_dir())
        self.assertEqual(self.state("T06")["state"], "missing")
        with self.assertRaises(Problem):
            self.submit("run", ["T06"])
        with self.assertRaises(Problem):
            runner.run_one(self.root, "T06", redo=True)
        atomic(folder / "Lamp.c", "/* ready */")
        self.assertEqual(self.state("T06")["missing"], ["CabinLamp/header/Lamp.h"])
        atomic(folder / "header/Lamp.h", "/* ready */")
        self.assertEqual(self.state("T06")["state"], "ready")
        self.submit("run", ["T06"])
        self.desk.work()
        self.assertEqual(self.state("T06")["state"], "done")
        self.assertEqual(tickets.waiting(self.load())[0]["feature"], "F04")

    def test_invalid_paths_and_ids_leave_no_partial_plan(self):
        for field, value in (
            ("id", "T08"),
            ("accept", ""),
            ("files", [".env"]),
            ("files", ["../x.c"]),
            ("files", ["X.c", "x.c"]),
            ("files", ["D:/secret.c"]),
            ("module", "CON"),
            ("stage", False),
            ("files", []),
            ("source", None),
        ):
            proposal = copy.deepcopy(SAMPLE)
            proposal["tasks"].append(dict(proposal["tasks"][0], **{field: value}))
            with self.subTest(field=field, value=value), self.assertRaises(Problem):
                self.submit("plan", plan=proposal, confirmed=True)
            self.assertFalse((self.root / "work/CabinLamp").exists())
        with self.assertRaises(Problem):
            self.submit("plan", plan=dict(SAMPLE, id="F99"), confirmed=True)
        with self.assertRaises(Problem):
            self.submit("plan", plan=SAMPLE)
        self.assertEqual(len(self.load()["tasks"]), 5)

    def test_direct_creation_empty_workspace_uses_unique_ids(self):
        root = self.root.parent / "blank"
        records.init(root, "Empty", "demo")
        desk = type(self.desk)(root)
        req = {"action": "plan", "plan": SAMPLE, "nonce": "same", "confirmed": True}
        self.assertEqual(desk.action(req), desk.action(req))
        state = desk.state()
        self.assertEqual([t["id"] for t in state["tasks"]], ["T01"])
        self.assertEqual([f["id"] for f in state["features"]], ["F01"])
        self.assertFalse(state["jobs"])
        self.assertFalse(state["reviews"])

    def test_reused_module_gets_own_review_target(self):
        runner.run(self.root, "F01")
        task = dict(SAMPLE["tasks"][0], module="SignalRx", files=["SignalRx.c"])
        self.submit("plan", plan={"title": "다음 기능", "tasks": [task]}, confirmed=True)
        review = next(r for r in self.desk.state()["reviews"] if r["module"] == "SignalRx")
        with self.assertRaises(Problem):
            self.submit("run", ["T06"], fix={"id": review["id"], "index": 0})

    def test_incomplete_plan_or_wrong_shape_is_never_accepted(self):
        for value in (
            {},
            dict(SAMPLE, tasks=[]),
            dict(SAMPLE, title=""),
            dict(SAMPLE, tasks=[{"module": "Sample"}]),
        ):
            with self.assertRaises(Problem):
                planning.validate(value)
        packet = {"catalog": {}, "tasks": []}
        for reply in (
            {"reply": "작업", "action": "plan", "tasks": ["T01"], "plan": SAMPLE},
            {"reply": "작업", "action": "plan", "tasks": []},
            {"reply": "작업", "action": "none", "tasks": [], "plan": SAMPLE},
        ):
            with self.assertRaises(Problem):
                coordinator.validate(reply, packet)

    def test_plan_followup_keeps_scope_and_ambiguous_duplicate_does_not_run(self):
        msg = self.chat("새 작업 등록해줘")
        self.assertTrue(msg["awaiting_plan"])
        msg = self.chat("SignalRx 수신 조건 확인")
        self.assertEqual(msg["proposal"]["action"], "plan", msg)
        self.submit("plan", plan=msg["proposal"]["plan"], confirmed=True, proposal=msg["id"])
        self.assertIsNone(self.chat("SignalRx 실행해줘")["proposal"])
        self.assertEqual(self.chat("SignalRx T06 실행해줘")["proposal"]["tasks"], ["T06"])
        self.assertEqual(self.chat("F01 SignalRx 실행해줘")["proposal"]["tasks"], ["T01"])
        self.assertEqual(self.chat("SignalRx 실행해줘", ["T01"])["proposal"]["tasks"], ["T01"])

    def test_one_file_may_not_also_be_a_directory(self):
        task = dict(SAMPLE["tasks"][0], files=["input", "input/signals.c"])
        with self.assertRaises(Problem):
            self.submit("plan", plan={"title": "시험", "tasks": [task]}, confirmed=True)
        self.assertFalse((self.root / "work/CabinLamp").exists())

    def test_identical_files_in_different_features_recover_distinct_reviews(self):
        task = dict(SAMPLE["tasks"][0], module="SignalRx", files=["SignalRx.c"])
        for index in (6, 7):
            self.submit("plan", plan={"title": str(index), "tasks": [task]}, confirmed=True)
            runner.run_one(self.root, f"T0{index}")
        with self.desk:
            self.assertTrue(self.desk.state()["paused"])
            self.assertEqual([j["feature"] for j in tickets.waiting(self.load())], ["F04", "F05"])
