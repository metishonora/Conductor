"""One coordinator per specification. Conversations, modules and guidance stay apart."""

from engine import agents, areas, coordinator, guides, records, runner
from engine.common import Problem
from tests.test_console import Workspace


class AreaTests(Workspace):
    def setUp(self):
        super().setUp()
        self.submit("area", title="Charge", features=["F01"])
        self.submit("area", title="Climate", features=["F02", "F03"])

    def say(self, area, text):
        self.submit("chat", text=text, area=area)
        self.desk.talk()
        return self.load()["desk"]["messages"][-1]

    def packet(self, area, text="진행 상황 알려줘"):
        self.submit("chat", text=text, area=area)
        b, ds = records.load(self.root)
        packet = coordinator.context(self.root, b, ds, b["desk"]["messages"][-1])
        self.desk.talk()
        return packet

    def test_a_coordinator_sees_only_its_own_threads_and_talk(self):
        self.say("A01", "Charge 이야기")
        self.say("A02", "Climate 이야기")
        self.submit("release", version="4.1.5")
        packet = self.packet("A01")
        self.assertEqual({t["feature"] for t in packet["tasks"]}, {"F01"})
        self.assertIn("Charge 이야기", str(packet["history"]))
        self.assertNotIn("Climate 이야기", str(packet["history"]))
        self.assertEqual(packet["area"], {"name": "Charge", "spec": "Charge 4.1.5"})
        reply = self.say("A01", "DoorLock 실행해줘")
        self.assertNotIn("T03", (reply["proposal"] or {}).get("tasks", []))

    def test_new_work_belongs_to_the_coordinator_that_was_asked(self):
        self.submit("release", version="4.1.6")
        reply = self.say("A01", "SignalRx 경계값 점검 작업을 등록해줘")
        self.submit("plan", proposal=reply["id"], confirmed=True, plan=reply["proposal"]["plan"])
        added = self.load()["features"][-1]
        self.assertEqual((added["area"], added["release"]), ("A01", "4.1.6"))
        self.assertNotIn("release", self.load()["features"][0])

    def test_a_module_has_one_owner(self):
        self.assertNotIn("DoorLock", self.desk.catalog({"area": "A01"})["modules"])
        self.assertIn("SignalRx", self.desk.catalog({"area": "A01"})["modules"])
        task = {"module": "DoorLock", "goal": "g", "accept": "a", "source": "s", "files": ["DoorLock.c"]}
        for module in ("DoorLock", "doorlock"):
            with self.assertRaises(Problem):
                self.submit(
                    "plan", area="A01", confirmed=True, plan={"title": "x", "tasks": [dict(task, module=module)]}
                )
        self.submit("plan", area="A02", confirmed=True, plan={"title": "x", "tasks": [task]})
        self.assertEqual(self.load()["features"][-1]["area"], "A02")

    def test_guidance_reaches_only_its_area(self):
        before = guides.summary(self.root, ["A01", "A02"])
        row = next(r for r in self.desk.guides({})["guides"] if r["key"] == "A01")
        self.submit("guide", role="A01", text="충전 규칙", version=row["version"])
        after = guides.summary(self.root, ["A01", "A02"])
        changed = {k for k in after if before[k] != after[k]}
        self.assertTrue(changed and all(k.startswith("A01/") for k in changed))
        seen = {}
        real = agents.call

        def spy(root, settings, mode, run, packet, *args):
            seen[run["module"] + run["role"]] = packet["instructions"]
            return real(root, settings, mode, run, packet, *args)

        agents.call = spy
        try:
            runner.run_one(self.root, "T01")
            runner.run_one(self.root, "T03")
        finally:
            agents.call = real
        self.assertIn("충전 규칙", seen["SignalRximplementation"])
        self.assertNotIn("충전 규칙", seen["DoorLockanalysis"])
        with self.assertRaises(Problem):
            self.submit("guide", role="A09", text="x", version="0")

    def test_decision_crosses_coordinators(self):
        self.submit("decide", ["T01", "T03"], answer="공통 값", source="합성")
        for key in ("T01", "T03"):
            self.assertTrue(self.state(key)["decisions"])

    def test_rename_remove_and_bad_input(self):
        for bad in ({"title": "charge"}, {"title": ""}, {"title": "x", "features": ["F01"]}, {"title": "x", "area": "A07"}):
            with self.assertRaises(Problem):
                self.submit("area", **bad)
        self.assertEqual(len(self.load()["areas"]), 2)
        self.submit("area", area="A01", title="Charging")
        self.assertEqual(areas.title(self.load(), "A01"), "Charging")
        with self.assertRaises(Problem):
            self.submit("deleteArea", area="A01")
        self.submit("area", title="HVAC")
        self.submit("deleteArea", area="A03")
        self.assertEqual(len(self.load()["areas"]), 2)
        with self.assertRaises(Problem):
            self.submit("chat", text="x", area="A03")
