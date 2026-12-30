"""Role guides, one brief per thread, and the per-model limit."""

from unittest.mock import patch

from engine import agents, coordinator, guides, runner
from engine.common import ROLES, Problem, atomic, read_text
from tests.test_console import Workspace


class GuideTests(Workspace):
    def row(self, key):
        return next(r for r in self.desk.guides({})["guides"] if r["key"] == key)

    def save(self, key, text, version=None):
        self.serial += 1
        body = {
            "action": "guide",
            "nonce": "g" + str(self.serial),
            "role": key,
            "text": text,
            "version": version or self.row(key)["version"],
        }
        return self.desk.action(body)

    def test_every_role_has_a_short_default(self):
        for row in self.desk.guides({})["guides"]:
            self.assertFalse(row["custom"])
            self.assertTrue(0 < len(row["text"]) < 1600, row["key"])

    def test_edit_reaches_only_its_role_and_common_reaches_all(self):
        before = guides.summary(self.root)
        self.save("implementation", "빌드는 make sil 로 한다.")
        after = guides.summary(self.root)
        self.assertEqual({r for r in ROLES if before[r] != after[r]}, {"implementation"})
        self.save("common", "모두에게")
        self.assertTrue(all(guides.compose(self.root, r).startswith("모두에게") for r in ROLES))

        seen = {}
        real = agents.call

        def spy(root, settings, mode, run, packet, *args):
            seen[run["role"]] = packet["instructions"]
            return real(root, settings, mode, run, packet, *args)

        with patch.object(agents, "call", side_effect=spy):
            row = runner.run_one(self.root, "T01")
            runner.review(self.root, "F01")
        self.assertIn("make sil", seen["implementation"])
        self.assertIn(agents.fixed("implementation"), seen["implementation"])
        self.assertNotIn("make sil", seen["review"])
        self.assertIn("모두에게", seen["review"])
        self.assertEqual(self.state("T01")["history"][0]["guide"], guides.summary(self.root)["implementation"])
        self.assertEqual(row["state"], "done")

    def test_fixed_rules_survive_an_empty_guide(self):
        self.save("common", "")
        self.save("implementation", "")
        self.assertEqual(guides.compose(self.root, "implementation"), "")
        self.assertEqual(agents.guided("implementation", ""), agents.fixed("implementation"))
        self.assertIn(coordinator.POLICY, coordinator.policy("아무 말"))

    def test_conflict_limit_unknown_and_reset(self):
        old = self.row("review")["version"]
        self.save("review", "첫 수정")
        for args in (("review", "늦은 수정", old), ("review", "가" * (guides.LIMIT + 1)), ("review", 3)):
            with self.assertRaises(Problem):
                self.save(*args)
        with self.assertRaises(Problem):
            self.save("../config", "x", "0")
        self.assertEqual(self.row("review")["text"], "첫 수정")
        # The file can also be edited outside the browser.
        atomic(self.root / "guides/review.md", "직접 고친 지침\n")
        self.assertEqual(self.row("review")["text"], "직접 고친 지침")
        self.save("review", None)
        self.assertFalse(self.row("review")["custom"])


class BriefTests(Workspace):
    def test_each_thread_hears_its_own_brief(self):
        self.submit("run", ["T01", "T02"], briefs={"T01": "경계값만", "T02": "상수만"})
        jobs = {j["task"]: j["instruction"] for j in self.load()["desk"]["jobs"]}
        self.assertEqual(jobs, {"T01": "경계값만", "T02": "상수만"})
        with self.assertRaises(Problem):
            self.submit("run", ["T05"], briefs={"T01": "다른 대상"})
        with self.assertRaises(Problem):
            self.submit("run", ["T05"], briefs={"T05": "가"}, instruction="나")

    def test_coordinator_cannot_brief_outside_the_proposal(self):
        packet = {"tasks": [{"id": "T01", "state": "ready", "role": "analysis"}], "catalog": None}
        good = {"reply": "네", "action": "run", "tasks": ["T01"], "plan": None}
        self.assertNotIn("briefs", coordinator.validate(dict(good, briefs=[]), packet))
        for briefs in (
            [{"task": "T02", "text": "x"}],
            [{"task": "T01", "text": ""}],
            [{"task": "T01", "text": "x"}, {"task": "T01", "text": "y"}],
            "x",
        ):
            with self.assertRaises(Problem):
                coordinator.validate(dict(good, briefs=briefs), packet)

    def test_model_limited_to_one_run_leaves_room_for_another(self):
        self.submit("run", ["T03", "T05", "T01"])
        picked = [self.desk.pick()["task"], self.desk.pick()["task"]]
        self.assertEqual(picked, ["T03", "T01"])
        config = self.root / "config.toml"
        self.desk.claims.clear()
        atomic(config, read_text(config).replace("parallel = 1", "parallel = 2"))
        self.assertEqual([self.desk.pick()["task"], self.desk.pick()["task"]], ["T03", "T05"])
