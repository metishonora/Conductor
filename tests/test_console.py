"""State machine and dialog requests with no network or external model."""

import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import conductor
from engine import agents, coordinator, dashboard, records, runner, tickets
from engine.common import Problem, atomic, encode, read_text
from engine.desk import Desk
from engine.process import failure, log_file
from engine.settings import Settings, template


def eventually(predicate, seconds=9):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = predicate()
        if result:
            return result
        time.sleep(0.04)
    raise AssertionError("condition timed out")


class Workspace(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "한글 작업 21"
        self.prepare("demo")
        self.file = self.root / "work/SignalRx/SignalRx.c"
        self.serial = 0
        self.desk = Desk(self.root, delay=0.12)

    def prepare(self, mode):
        records.init(self.root, "Unit", mode)
        conductor.sample(self.root, True)

    def body(self, action, ids=(), **kwargs):
        self.serial += 1
        return {
            "action": action,
            "nonce": "z" + str(self.serial),
            "tasks": list(ids),
            "stamps": {t["id"]: t["stamp"] for t in self.desk.state()["tasks"] if t["id"] in ids},
            **kwargs,
        }

    def submit(self, *args, **kwargs):
        return self.desk.action(self.body(*args, **kwargs))

    def load(self):
        return records.load(self.root)[0]

    def state(self, key):
        return next(t for t in self.desk.state()["tasks"] if t["id"] == key)

    def idle(self):
        # Read the queue and claims together. Completion releases its claim and
        # records the follow-up review inside a single board transaction.
        with records.transaction(self.root) as (b, _):
            return not tickets.waiting(b) and not runner.active(b) and not self.desk.claims


class DeskTests(Workspace):
    def test_unexpected_chat_errors_show_only_safe_codes(self):
        busy = PermissionError("PRIVATE")
        busy.winerror = 32
        for exc, code in [
            (busy, "ACCESS-WIN32"),
            (KeyError("PRIVATE"), "KEY"),
            (UnicodeDecodeError("utf8", b"PRIVATE", 0, 1, "PRIVATE"), "UTF8"),
        ]:
            self.submit("chat", text="현황")
            with patch.object(coordinator, "demo", side_effect=exc):
                self.desk.talk()
            msg = self.desk.state()["messages"][-1]
            self.assertEqual(msg["state"], "failed")
            self.assertRegex(msg["text"], rf"CHAT[0-9]+-{code}$")
            self.assertNotIn("PRIVATE", read_text(self.root / "BOARD.md"))
            self.assertFalse(self.load()["runs"])

    def test_all_or_none_and_exact_replay(self):
        body = self.body("run", ["T01", "T04"])
        with self.assertRaises(Problem):
            self.desk.action(body)
        self.assertFalse(tickets.waiting(self.load()))
        body = self.body("run", ["T01", "T02"], instruction="경계 조건 확인")
        self.assertEqual(self.desk.action(body), self.desk.action(body))
        self.assertEqual(len(tickets.waiting(self.load())), 2)
        with self.assertRaises(Problem):
            self.desk.action(dict(body, instruction="nonce reuse"))
        with self.assertRaises(Problem):
            self.submit("run", ["T01"])

    def test_queue_rejected_if_decision_changes_before_start(self):
        self.submit("run", ["T01", "T02"])
        self.submit("decide", ["T01"], answer="550 ms", source="합성")
        self.assertTrue(self.desk.work())
        self.assertEqual(self.load()["desk"]["jobs"][0]["state"], "failed")
        self.assertEqual(self.load()["runs"], [])
        self.assertTrue(self.desk.work())
        self.assertEqual([r["task"] for r in self.load()["runs"]], ["T02"])

    def test_stale_form_cannot_acknowledge_or_run_changed_source(self):
        runner.run(self.root, "F01")
        atomic(self.file, read_text(self.file) + "\n/* first */")
        bodies = [self.body(a, ["T01"]) for a in ("ack", "run", "review")]
        atomic(self.file, read_text(self.file) + "\n/* second */")
        for body in bodies:
            with self.assertRaises(Problem):
                self.desk.action(body)
        first = records.sessions(self.root)
        self.submit("ack", ["T01"])
        self.assertEqual(first, records.sessions(self.root))
        self.assertTrue(self.state("T01")["history"][0]["manual"])
        self.assertEqual(self.state("T01")["history"][0]["verification"], "unverified")
        self.assertTrue(self.desk.work())
        reviews = self.desk.state()["reviews"]
        self.assertEqual(len(reviews), 3)
        self.assertEqual([r["module"] for r in reviews if r["stale"]], ["SignalRx"])
        self.assertEqual(records.sessions(self.root), first)

    def test_changed_decision_cannot_be_accepted_as_own_edit(self):
        runner.run(self.root, "F01")
        self.submit("decide", ["T01"], answer="다른 값", source="확인")
        with self.assertRaises(Problem):
            self.submit("ack", ["T01"])
        self.assertEqual(self.state("T01")["state"], "changed")
        self.assertEqual(self.state("T02")["state"], "done")

    def test_parallel_chat_and_dequeue_after_individual_stop(self):
        self.desk.delay = 1.5
        with self.desk:
            self.submit("run", ["T01", "T02", "T05"])
            eventually(lambda: len(runner.active(self.load())) == 2)
            self.submit("chat", text="진행 상황")
            messages = lambda: self.load()["desk"]["messages"]
            eventually(lambda: messages()[-1]["state"] == "done")
            self.assertIn("대기 중", messages()[-1]["text"])
            run = next(r for r in runner.active(self.load()) if r["task"] == "T02")
            self.submit("stop", run=run["id"])
            eventually(lambda: self.state("T05")["state"] == "running")
            eventually(self.idle)
            self.assertEqual(
                [self.state(k)["state"] for k in ("T01", "T02", "T05")], ["done", "stopped", "done"]
            )
            self.assertEqual([r["module"] for r in self.desk.state()["reviews"]], ["SignalRx"])

    def test_restart_holds_queue_and_interrupts_chat(self):
        self.submit("run", ["T02", "T01"])
        self.submit("chat", text="서버 재시작")
        with self.desk:
            self.assertTrue(self.desk.state()["paused"])
            self.assertEqual(self.desk.state()["messages"][-1]["state"], "interrupted")
            with self.assertRaises(Problem), Desk(self.root):
                self.fail("second server took the lease")
            self.submit("cancel", job="Q0001")
            self.submit("resumeQueue")
            eventually(self.idle)
        self.assertEqual([r["task"] for r in self.load()["runs"] if r.get("task")], ["T01"])
        self.assertEqual([r["module"] for r in self.desk.state()["reviews"]], ["SignalRx"])

    def test_chat_proposal_never_executes_and_context_stays_scoped(self):
        self.submit("chat", ["T01"], text="SignalRx 실행해줘")
        self.assertTrue(self.desk.talk())
        proposal = self.desk.state()["messages"][-1]["proposal"]
        self.assertEqual((proposal["action"], proposal["tasks"]), ("run", ["T01"]))
        self.assertEqual(list(proposal["briefs"]), ["T01"])
        self.assertFalse(self.load()["runs"])
        self.assertFalse(tickets.waiting(self.load()))
        self.submit("chat", ["T03"], text="진행 상황")
        b, ds = records.load(self.root)
        payload = coordinator.context(self.root, b, ds, b["desk"]["messages"][-1])
        self.assertEqual(payload["history"], [])
        self.assertNotIn("SignalRx", encode(payload))
        for reply in (
            {"reply": "확인", "action": "run", "tasks": ["T01"]},
            {"reply": "확인", "action": "none", "tasks": ["T03"]},
            {"reply": "확인", "action": "exec", "tasks": ["T03"]},
        ):
            with self.assertRaises(Problem):
                coordinator.validate(reply, payload)

    def test_profile_persistence_stale_forms_and_precedence(self):
        atomic(
            self.root / "config.toml",
            read_text(self.root / "config.toml") + '\n[modules.LightCtrl]\neffort="high"\n',
        )
        version = self.desk.state()["settingsVersion"]
        self.submit(
            "settings", version=version, roles={"implementation": {"model": "sol", "effort": "low"}}
        )
        with self.assertRaises(Problem):
            self.submit("settings", version=version, roles={})
        cfg = Settings(self.root)
        self.assertEqual(cfg.resolve("implementation", "SignalRx")["effort"], "low")
        self.assertEqual(cfg.resolve("implementation", "LightCtrl")["effort"], "high")
        self.assertEqual(
            cfg.resolve("implementation", "LightCtrl", {"effort": "medium"})["effort"], "medium"
        )
        self.submit("run", ["T01"], profile={"effort": "high"})
        self.desk.work()
        self.assertEqual(self.load()["runs"][-1]["requested"]["effort"], "high")
        self.assertEqual(self.state("T01")["profile"]["effort"], "low")
        self.assertNotIn("approved", encode(self.desk.state()))
        with self.assertRaises(Problem):
            self.submit(
                "settings",
                version=self.desk.state()["settingsVersion"],
                roles={"cli": {"approved": True}},
            )
        with self.assertRaises(Problem):
            self.submit(
                "settings",
                version=self.desk.state()["settingsVersion"],
                roles={"coordinator": {"model": "sol", "effort": "high"}},
            )

    def test_concurrent_implementation_triggers_one_review_per_module(self):
        with self.desk:
            self.submit("run", ["T01", "T02"])
            eventually(self.idle)
            self.assertEqual(len(self.desk.state()["reviews"]), 2)
            self.submit("run", ["T01", "T02"])
            eventually(self.idle)
            self.assertEqual(len(self.desk.state()["reviews"]), 2)
            self.assertTrue(all(r["resumed"] for r in self.load()["runs"][-2:]))
            self.submit("run", ["T01"], fresh=True)
            eventually(self.idle)
            self.assertFalse(self.load()["runs"][-1]["resumed"])

    def test_bad_scope_stale_fix_and_failed_review(self):
        runner.run(self.root, "F01")
        signal = next(r for r in self.desk.state()["reviews"] if r["module"] == "SignalRx")
        with self.assertRaises(Problem):
            self.submit("review", ["T01"], files=["LightCtrl/LightCtrl.c"])
        with self.assertRaises(Problem):
            self.submit("run", ["T02"], fix={"id": signal["id"], "index": 0})
        atomic(self.file, read_text(self.file) + "\n")
        with self.assertRaises(Problem):
            self.submit("run", ["T01"], fix={"id": signal["id"], "index": 0})
        self.submit("review", ["T01"])
        atomic(self.file, read_text(self.file) + "\n")
        self.desk.work()
        self.assertEqual(self.load()["desk"]["jobs"][-1]["state"], "failed")
        self.assertEqual(len(self.desk.state()["reviews"]), 2)

    def test_report_html_string_and_session_ids_never_render_as_markup(self):
        self.submit("decide", ["T01"], answer="</script><img src=x>", source="사양")
        runner.run_one(self.root, "T01")
        state = self.desk.state()
        self.assertNotIn(str(self.root), encode(state))
        self.assertNotIn("bool signal_expired", encode(state))
        sid = next(iter(records.sessions(self.root).values()))["id"]
        self.assertNotIn(sid, encode(state))
        self.assertNotIn("</script><img", dashboard.page(state))
        self.assertIn("connect-src 'none'", dashboard.page(state))
        self.assertIn("connect-src 'self'", dashboard.page(state, interactive=True))


class Contracts(unittest.TestCase):
    def test_accept_one_json_and_full_fence_only(self):
        self.assertEqual(agents.read_report('```json\n{"ok":true}\n```'), {"ok": True})
        for value in (
            '선택 예시 {"ok":true}',
            '{"ok":true} 추가',
            "{} {}",
            '{"a":1,"a":2}',
            '["결과"]',
            "```json\n{}",
            '{"a":NaN}',
            '{"a":Infinity}',
            '{"a":1e999}',
            r'{"a":"\ud800"}',
        ):
            with self.subTest(value=value), self.assertRaises(Problem):
                agents.read_report(value)
        with self.assertRaises(Problem):
            agents.validate(
                dict(agents.WORK_CONTRACT, state="done", verification="unverified", extra=1)
            )

    def test_only_valid_success_after_reconnect(self):
        start = [{"type": "thread.started", "thread_id": "opaque"}, {"type": "turn.started"}]
        retry = {"type": "error", "message": "Reconnecting... 1/5"}
        final = {"type": "item.completed", "item": {"type": "agent_message", "text": "{}"}}
        done = {"type": "turn.completed"}

        def parse(entries):
            return agents.parse_output("\n".join(map(encode, entries)), "codex", None)

        self.assertEqual(parse(start + [retry, final, done])[0], "opaque")
        for rows in (
            [retry],
            [final],
            [retry, done],
            [final, done, done],
            [final, final, done],
            [final, done, retry],
            [{"type": "error", "message": "request refused"}, final, done],
            [retry, {"type": "turn.failed"}, final, done],
        ):
            with self.assertRaises(Problem):
                parse(start + rows)

    def test_false_success_wrappers(self):
        raw = {"type": "result", "result": "{}", "session_id": "local-id"}
        for record in (
            raw,
            dict(raw, is_error=0),
            dict(raw, is_error=False, subtype="error_max_turns"),
            dict(raw, is_error=False, structured_output="{}"),
        ):
            with self.assertRaises(Problem):
                agents.parse_output(encode(record), "claude", None)
        success = {
            "event": "result",
            "result": {"status": "SUCCESS", "conversation_id": "opaque", "response": "{}"},
        }
        previous = {"event": "init", "init": {"conversation_id": "different"}}
        for rows in (
            [previous, success],
            [{"event": "init", "conversation_id": "different", "init": {}}, success],
            [success, success],
            [previous],
            [dict(success, result={})],
            [dict(success, result=dict(success["result"], status="CANCELLED"))],
        ):
            with self.assertRaises(Problem):
                agents.parse_output("\n".join(map(encode, rows)), "antigravity", None)

    def test_failure_logs_retain_only_own_classifications(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            atomic(root / "logs" / "notes.log", "private")
            for i in range(25):
                failure(log_file(root, f"W{i:04d}"), "secret CLI input")
            self.assertEqual(len(list((root / "logs").glob("W*.log"))), 20)
            self.assertEqual(read_text(root / "logs" / "notes.log"), "private")
            self.assertNotIn("secret", read_text(root / "logs" / "W0024.log"))


class LiveGuard(Workspace):
    def prepare(self, mode):
        super().prepare("cli")
        path = Path(__file__).with_name("fixture.mjs").resolve().as_posix()
        node = Path(shutil.which("node") or __file__).resolve().as_posix()
        cfg = (
            template("demo")
            .replace("demo-sol", "fixture-codex")
            .replace("demo-sonnet", "fixture-claude")
        )
        cfg = cfg.replace("approved = false", "approved = true")
        for key, value in (("node", node), ("codex", path), ("claude", path), ("antigravity", path)):
            cfg = cfg.replace(key + " = ''", key + " = '" + value + "'")
        atomic(self.root / "config.toml", cfg)

    def setUp(self):
        super().setUp()
        self.desk = Desk(self.root, live=True)

    @unittest.skipUnless(shutil.which("node"), "synthetic CLI needs Node")
    def test_opt_in_antigravity_stream_and_explicit_conversation(self):
        config = self.root / "config.toml"
        cfg = (
            read_text(config)
            + '\n[models.test_ag]\ndriver="antigravity"\nid="fixture-antigravity"\nefforts=["high"]\n'
        )
        atomic(config, cfg)
        opts = {"model": "test_ag", "effort": "high"}
        with self.assertRaises(Problem):
            runner.run_one(self.root, "T01", opts, live=True)
        self.assertEqual(self.load()["runs"], [])
        atomic(config, cfg.replace("antigravity_verified = false", "antigravity_verified = true"))
        for redo in (False, True):
            job = runner.run_one(self.root, "T01", opts, live=True, redo=redo)
            self.assertEqual(job["state"], "done", job)
            self.assertEqual(self.load()["runs"][-1]["resumed"], redo)
        review = runner.review(self.root, files=["SignalRx/SignalRx.c"], live=True, overrides=opts)
        self.assertEqual(review["state"], "done", review)
        self.assertEqual(len(records.sessions(self.root)), 1)
        self.assertFalse((self.root / "logs").exists())

    @unittest.skipUnless(shutil.which("node"), "synthetic CLI needs Node")
    def test_claude_broker_uses_empty_folder_validates_scope_and_cannot_execute(self):
        for text in ("확인", "범위 밖 제안"):
            self.submit("chat", ["T01"], text=text)
            self.desk.talk()
        replies = [m for m in self.desk.state()["messages"] if m["role"] == "coordinator"]
        self.assertEqual([m["state"] for m in replies], ["done", "failed"], replies)
        self.assertEqual(replies[0]["proposal"], {"action": "run", "tasks": ["T01"]})
        self.assertEqual(self.load()["runs"], [])
        self.assertFalse(tickets.waiting(self.load()))
        self.assertEqual(records.sessions(self.root), {})
        self.assertEqual(len(list((self.root / "logs").glob("*.log"))), 1)

    @unittest.skipUnless(shutil.which("node"), "synthetic coordinator requires Node")
    def test_claude_synthetic_contract(self):
        self.desk.live = True
        self.submit("chat", ["T01"], text="SignalRx 경계값 점검 작업 등록해줘")
        self.desk.talk()
        msg = self.desk.state()["messages"][-1]
        self.assertEqual(msg["state"], "done", msg)
        self.assertEqual(msg["proposal"]["action"], "plan")
        self.assertEqual(len(self.load()["tasks"]), 5)
        self.submit("plan", proposal=msg["id"], plan=msg["proposal"]["plan"], confirmed=True)
        self.assertEqual(len(self.load()["tasks"]), 6)
        self.assertFalse(tickets.waiting(self.load()))

    def delegate(self, action):
        staged = None

        def fake(root, settings, mode, run, packet, previous, simulation):
            nonlocal staged
            staged = run["_cwd"]
            self.assertNotEqual(staged, self.file.parent)
            self.assertEqual(staged.name, "SignalRx")
            self.assertFalse((staged / "unrelated.txt").exists())
            atomic(staged / "SignalRx.c", "/* model */\r\n")
            opts = action(staged) or {}
            report = {
                "state": opts.get("state", "done"),
                "summary": "work",
                "verification": "unverified",
                "evidence": "local",
                "remaining": "na",
                "attempts": "no",
            }
            return "synthetic-01", report, {"model": opts.get("model"), "effort": None}

        atomic(self.file.parent / "unrelated.txt", "not in scope")
        with patch("engine.agents.call", side_effect=fake):
            result = runner.run_one(self.root, "T01", live=True)
        self.assertFalse(staged.exists())
        return result

    def test_preserve_original_on_edit_and_on_damaged_response(self):
        def user_edit(folder):
            atomic(self.file, "/* user */\n")

        out = self.delegate(user_edit)
        self.assertEqual(out["state"], "failed")
        self.assertIn("덮어쓰지", out["error"])
        self.assertEqual(self.state("T01")["state"], "changed")
        self.assertEqual(self.state("T01")["edited"], ["SignalRx/SignalRx.c"])
        self.assertEqual(self.file.read_bytes(), b"/* user */\n")
        self.assertEqual(records.sessions(self.root), {})

    def test_no_publish_if_wrong_model(self):
        original = self.file.read_bytes()
        job = self.delegate(lambda path: {"model": "unexpected"})
        self.assertEqual(job["state"], "failed")
        self.assertEqual(self.file.read_bytes(), original)

    def test_no_publish_if_blocked(self):
        original = self.file.read_bytes()
        job = self.delegate(lambda path: {"state": "blocked"})
        self.assertEqual(job["state"], "blocked")
        self.assertEqual(self.file.read_bytes(), original)

    def test_no_publish_on_undeclared_path(self):
        original = self.file.read_bytes()
        job = self.delegate(lambda path: atomic(path / "unlisted.c", "int x;\n"))
        self.assertEqual(job["state"], "failed")
        self.assertEqual(self.file.read_bytes(), original)
        self.assertFalse((self.file.parent / "unlisted.c").exists())

    def test_no_publish_on_decision_drift(self):
        original = self.file.read_bytes()

        def new_decision(path):
            with records.transaction(self.root) as (b, ds):
                records.decide(self.root, b, ds, "D02", "600 ms", "합성", ["T01"])

        job = self.delegate(new_decision)
        self.assertEqual(job["state"], "failed")
        self.assertEqual(self.file.read_bytes(), original)

    def test_only_valid_output_reaches_work_preserving_crlf(self):
        job = self.delegate(lambda path: None)
        self.assertEqual(job["state"], "done", job)
        self.assertEqual(self.file.read_bytes(), b"/* model */\r\n")
        self.assertEqual(read_text(self.file.parent / "unrelated.txt"), "not in scope")

    def test_unapproved_workspace_never_reaches_process(self):
        config = self.root / "config.toml"
        atomic(config, read_text(config).replace("approved = true", "approved = false"))
        with patch("subprocess.Popen") as execute:
            for action in ("run", "review", "chat"):
                with self.assertRaises(Problem):
                    self.submit(action, ["T01"], text="합성")
            execute.assert_not_called()
        self.assertFalse(tickets.waiting(self.load()))
