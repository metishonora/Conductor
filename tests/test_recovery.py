"""Regression tests for Phase 2.1 review items 1–5, 7–9. No company services."""

import subprocess
import sys
from unittest.mock import patch

from test_console import Workspace

from engine import agents, process, records, runner, staging, tickets
from engine.common import BASE, Problem, atomic, encode
from engine.desk import Desk

NAME = "SignalRx/SignalRx.c"
DRAFT = b"/* synthetic draft, private */\r\n"

CRASH = r"""
import os,sys
from pathlib import Path
from engine import agents,runner,staging,publication
root=Path(sys.argv[1])
point=sys.argv[2]
def crash(*_):
    os._exit(39)
def worker(root,settings,mode,run,packet,previous,simulation):
    for file in packet["task"]["files"]:
        (run["_cwd"]/file).write_bytes(b"/* recovered */")
    if point=="worker":
        crash()
    report=dict(state="done",summary="synthetic",verification="unverified",evidence="synthetic",remaining="none",attempts="none")
    return "session-synthetic",report,dict(model=None,effort=None)
agents.call=worker
if point=="applied":
    publication.complete=crash
if point=="moved":
    staging.place=crash
if point=="partial":
    install=staging.place
    def first_only(path,data):
        install(path,data)
        crash()
    staging.place=first_only
if point=="mapped":
    staging.publish=crash
runner.run_one(root,"T01",simulation={"fix":"fixture"})
"""


class Recovery(Workspace):
    def worker(self, action=None):
        def fake(root, settings, mode, run, packet, previous, simulation):
            folder = run["_cwd"]
            (folder / "SignalRx.c").write_bytes(DRAFT)
            if action:
                action(folder)
            report = {
                "state": "done",
                "summary": "work",
                "verification": "unverified",
                "evidence": "local",
                "remaining": "na",
                "attempts": "no",
            }
            return previous or "synthetic-" + run["id"], report, {"model": None, "effort": None}

        with patch.object(agents, "call", side_effect=fake):
            return runner.run_one(self.root, "T01", redo=True, simulation={"fix": "fixture"})

    def crash(self, point, before_recovery=None):
        child = subprocess.run(
            [sys.executable, "-BS", "-c", CRASH, str(self.root), point],
            cwd=BASE,
            capture_output=True,
            timeout=12,
            check=False,
        )
        self.assertEqual(child.returncode, 39, child.stderr)
        self.assertEqual(self.load()["runs"][-1]["state"], "running")
        if before_recovery:
            before_recovery()
        self.desk.state()
        return self.load()["runs"][-1]

    def extra(self):
        result = self.worker(lambda folder: (folder / "SignalRx.o").write_bytes(b"\0\0"))
        self.assertEqual(result["state"], "failed")
        return self.desk.compare({"run": result["id"]})

    def act(self, action, view):
        return self.submit(action, run=view["run"], stamp=view["stamp"], confirmed=True)

    def test_draft_is_private_and_only_registered_changes_can_be_adopted(self):
        previous = self.file.read_bytes()
        view = self.extra()
        folder = self.root / "results" / view["run"]
        self.assertEqual(self.file.read_bytes(), previous)
        self.assertEqual((folder / "draft/work" / NAME).read_bytes(), DRAFT)
        self.assertFalse(list(folder.rglob("*.o")))
        self.assertEqual(self.load()["runs"][-1]["extras"], ["SignalRx.o"])
        for data in (
            encode(self.desk.state()),
            (self.root / "BOARD.md").read_text(),
            (self.root / "Conductor.html").read_text(),
        ):
            self.assertNotIn("synthetic draft", data)
        self.assertIn("+/* synthetic draft", view["files"][0]["diff"])
        self.assertFalse(view["reason"])
        with self.assertRaises(Problem):
            self.submit("applyDraft", run=view["run"], stamp=view["stamp"])
        self.act("applyDraft", view)
        self.assertEqual(self.file.read_bytes(), DRAFT)
        first, last = self.load()["runs"]
        self.assertEqual(first["draft"]["state"], "applied")
        self.assertFalse((folder / "draft").exists())
        self.assertEqual((self.root / "results" / last["id"] / "before" / NAME).read_bytes(), previous)
        self.assertEqual(last["draft_from"], first["id"])
        self.assertEqual(last["verification"], "unverified")
        self.assertEqual(last["changed"], [NAME])
        self.assertEqual(records.sessions(self.root), {})
        with self.assertRaises(Problem):
            self.act("applyDraft", view)

    def test_failed_parser_and_timeout_retain_draft_after_normal_session(self):
        self.assertEqual(runner.run_one(self.root, "T01")["state"], "done")
        original = self.file.read_bytes()
        normal = records.sessions(self.root)
        for reason in ("잘못된 JSON", "시간 초과"):

            def fail(_, reason=reason):
                raise Problem(reason)

            result = self.worker(fail)
            self.assertEqual(result["state"], "failed")
            self.assertEqual(self.file.read_bytes(), original)
            self.assertEqual(records.sessions(self.root), normal)
            view = self.desk.compare({"run": result["id"]})
            self.assertIn("synthetic draft", view["files"][0]["diff"])
            self.act("discardDraft", view)
            self.assertEqual(self.load()["runs"][-1]["draft"]["state"], "discarded")
            self.assertFalse((self.root / "results" / result["id"] / "draft").exists())
            with self.assertRaises(Problem):
                self.desk.compare({"run": result["id"]})

    def test_real_child_edits_then_times_out_or_returns_invalid_json(self):
        original = self.file.read_bytes()
        for hangs in (True, False):

            def launch(exe, cwd, stdin, timeout, marker, log, hangs=hangs, **kwargs):
                script = (
                    "import time;from pathlib import Path;"
                    "Path('SignalRx.c').write_bytes(b'/* before failure */');"
                    + ("time.sleep(30)" if hangs else "print('not-json')")
                )
                return process.invoke(
                    [sys.executable, "-BS", "-c", script], cwd, stdin, 1.2, marker, log, **kwargs
                )

            with patch.object(agents, "invoke", side_effect=launch):
                row = runner.run_one(self.root, "T01", redo=True, simulation={"fix": "fixture"})
            self.assertEqual(row["state"], "failed")
            self.assertIn(
                "timeout" if hangs else "response", process.log_file(self.root, row["id"]).read_text()
            )
            self.assertEqual(self.file.read_bytes(), original)
            view = self.desk.compare({"run": row["id"]})
            self.assertIn("before failure", view["files"][0]["diff"])
            self.assertEqual(records.sessions(self.root), {})

    def test_locked_second_draft_does_not_leave_a_half_deleted_set(self):
        b = self.load()
        b["tasks"][0]["files"].append("Z.h")
        records.save(self.root, b)

        def make_files(folder):
            (folder / "Z.h").write_bytes(b"// header")
            (folder / "flag.o").write_bytes(b"unexpected")

        result = self.worker(make_files)
        view = self.desk.compare({"run": result["id"]})
        self.assertEqual(len(view["files"]), 2)
        path_cls = type(self.file)
        unlink = path_cls.unlink

        def deny(path, *args, **kwargs):
            if path.name == "Z.h":
                raise PermissionError("locked")
            return unlink(path, *args, **kwargs)

        with patch.object(path_cls, "unlink", deny), self.assertRaises(Problem):
            self.act("discardDraft", view)
        self.assertEqual(self.desk.compare({"run": result["id"]}), view)
        self.act("discardDraft", view)
        self.assertEqual(self.load()["runs"][-1]["draft"]["state"], "discarded")

    def test_bom_only_change_is_visible_and_preserved(self):
        original = self.file.read_bytes()

        def bom(folder):
            (folder / "SignalRx.c").write_bytes(b"\xef\xbb\xbf" + original)
            (folder / "tmp.o").write_bytes(b".")

        row = self.worker(bom)
        view = self.desk.compare({"run": row["id"]})
        self.assertIn("UTF-8 BOM", view["files"][0]["diff"])
        self.act("applyDraft", view)
        self.assertEqual(self.file.read_bytes(), b"\xef\xbb\xbf" + original)

    def test_compare_then_user_edit_or_tampering_never_overwrites(self):
        view = self.extra()
        self.file.write_bytes(b"user edit")
        with self.assertRaises(Problem):
            self.act("applyDraft", view)
        refreshed = self.desk.compare({"run": view["run"]})
        self.assertTrue(refreshed["reason"])
        with self.assertRaises(Problem):
            self.act("applyDraft", refreshed)
        (self.root / "results" / view["run"] / "draft/work" / NAME).write_bytes(b"tampered")
        with self.assertRaises(Problem):
            self.act("applyDraft", refreshed)
        self.assertEqual(self.file.read_bytes(), b"user edit")

    def test_stale_decision_prohibits_adoption(self):
        view = self.extra()
        self.submit("decide", ["T01"], answer="Updated", source="Spec")
        with self.assertRaises(Problem):
            self.act("applyDraft", view)
        self.assertIn("결정", self.desk.compare({"run": view["run"]})["reason"])

    def test_storage_failure_keeps_original_and_session(self):
        original = self.file.read_bytes()
        for operation in ("write_report", "update_session"):
            with (
                self.subTest(op=operation),
                patch.object(runner, operation, side_effect=OSError("synthetic")),
            ):
                result = self.worker()
                self.assertEqual(result["state"], "failed")
                last = self.load()["runs"][-1]
                self.assertEqual(last["publication"]["state"], "unchanged")
                self.assertEqual(last["changed"], [])
                self.assertEqual(self.file.read_bytes(), original)
                self.assertEqual(records.sessions(self.root), {})
                self.assertFalse(self.desk.compare({"run": last["id"]})["reason"])

    def test_manual_apply_storage_failure_can_be_compared_again(self):
        previous = self.file.read_bytes()
        view = self.extra()
        with (
            patch("engine.records.write_report", side_effect=OSError("busy")),
            self.assertRaises(Problem),
        ):
            self.act("applyDraft", view)
        self.assertEqual(self.file.read_bytes(), previous)
        retry = self.desk.compare({"run": view["run"]})
        self.assertFalse(retry["reason"])
        self.assertNotEqual(retry["stamp"], view["stamp"])
        self.act("applyDraft", retry)
        self.assertEqual(self.file.read_bytes(), DRAFT)

    def test_modified_backup_is_not_treated_as_confirmed_after_crash(self):
        def edit_backup():
            (self.root / "results/W0001/before" / NAME).write_bytes(b"changed backup")

        row = self.crash("applied", edit_backup)
        self.assertEqual(row["state"], "failed")
        self.assertEqual(row["publication"]["state"], "applied")
        self.assertEqual(row["changed"], [NAME])
        self.assertEqual(records.sessions(self.root), {})
        self.assertIn("백업", row["error"])

    def test_damaged_manifest_cannot_publish_outside_scope(self):
        self.extra()
        b = self.load()
        files = b["runs"][0]["draft"]["files"]
        files["../unrelated.c"] = files.pop(NAME)
        records.save(self.root, b)
        with self.assertRaises(Problem):
            self.desk.state()

    def test_before_and_after_displacement_user_edit_wins(self):
        original = self.file.read_bytes()
        rename = staging.os.rename

        def before(src, dst):
            if src == self.file:
                src.write_bytes(b"before move")
            return rename(src, dst)

        with patch.object(staging.os, "rename", side_effect=before):
            result = self.worker()
        self.assertEqual(result["state"], "failed")
        self.assertEqual(self.file.read_bytes(), b"before move")
        self.assertEqual(
            (self.root / "results" / result["id"] / "before" / NAME).read_bytes(), b"before move"
        )
        self.file.write_bytes(original)
        place = staging.place

        def at_place(path, raw):
            path.write_bytes(b"USER EDIT")
            place(path, raw)

        with patch.object(staging, "place", side_effect=at_place):
            result = self.worker()
        last = self.load()["runs"][-1]
        self.assertEqual(result["state"], "failed")
        self.assertEqual(last["publication"]["state"], "conflict")
        self.assertEqual(last["changed"], [NAME])
        self.assertEqual(self.state("T01")["edited"], [NAME])
        self.assertEqual(self.file.read_bytes(), b"USER EDIT")
        self.assertEqual(
            (self.root / "results" / result["id"] / "before" / NAME).read_bytes(), original
        )
        self.assertEqual(records.sessions(self.root), {})

    def test_crash_after_publication_recovers_only_verified_record(self):
        row = self.crash("applied")
        self.assertEqual(row["state"], "done")
        self.assertTrue(row["recovered"])
        self.assertEqual(row["publication"]["state"], "applied")
        self.assertEqual(row["changed"], [NAME])
        self.assertEqual(self.file.read_bytes(), b"/* recovered */")
        self.assertEqual(self.state("T01")["state"], "done")
        self.assertEqual(next(iter(records.sessions(self.root).values()))["run"], row["id"])

    def test_crash_after_session_before_publish_undoes_mapping(self):
        previous = self.file.read_bytes()
        row = self.crash("mapped")
        self.assertEqual(row["state"], "failed")
        self.assertEqual(row["publication"]["state"], "unchanged")
        self.assertEqual(self.file.read_bytes(), previous)
        self.assertEqual(records.sessions(self.root), {})
        self.assertFalse(self.desk.compare({"run": row["id"]})["reason"])

    def test_crash_between_rename_and_place_restores_original(self):
        previous = self.file.read_bytes()
        row = self.crash("moved")
        self.assertEqual(row["state"], "failed")
        self.assertEqual(row["publication"]["state"], "unchanged")
        self.assertEqual(self.file.read_bytes(), previous)
        self.assertEqual(records.sessions(self.root), {})

    def test_crash_after_first_file_reports_partial_and_no_auto_retry(self):
        other = self.file.with_name("Second.h")
        other.write_bytes(b"unchanged")
        b = self.load()
        b["tasks"][0]["files"].append(other.name)
        records.save(self.root, b)
        row = self.crash("partial")
        self.assertEqual(row["state"], "failed")
        self.assertEqual(row["publication"]["state"], "partial")
        self.assertEqual(len(row["changed"]), 1)
        self.assertEqual(self.state("T01")["state"], "changed")
        self.assertEqual(records.sessions(self.root), {})
        self.assertTrue(self.desk.compare({"run": row["id"]})["reason"])
        with self.desk:
            self.assertEqual(tickets.waiting(self.load()), [])
            self.assertEqual(len(self.load()["runs"]), 1)

    def test_worker_crash_preserves_stage_and_new_retry_succeeds(self):
        row = self.crash("worker")
        self.assertEqual(row["state"], "interrupted")
        self.assertTrue(row["stage_retained"])
        self.assertTrue(self.desk.compare({"run": row["id"]})["files"])
        old = staging.stage_for(self.root, row) / "work" / NAME
        self.assertEqual(self.worker()["state"], "done")
        self.assertEqual(old.read_bytes(), b"/* recovered */")
        self.assertNotEqual(self.load()["runs"][-1]["stage_id"], row["stage_id"])

    def test_leftover_and_locked_stage_is_not_reused(self):
        old = self.root / ".staging/codex/implementation/work/SignalRx"
        old.mkdir(parents=True)
        (old / "note").write_bytes(b"legacy")
        with patch(
            "engine.staging.shutil.rmtree", side_effect=PermissionError("file in use")
        ) as cleanup:
            self.assertEqual(self.worker()["state"], "done")
            self.assertEqual(cleanup.call_count, 3)
        first = self.load()["runs"][0]
        self.assertTrue(first["stage_retained"])
        self.assertEqual(self.state("T01")["sessions"]["codex"], "isolated")
        self.assertEqual(self.worker()["state"], "done")
        last = self.load()["runs"][-1]
        self.assertEqual(last["session_notice"], "isolated")
        self.assertFalse(last["resumed"])
        self.assertNotEqual(first["stage_id"], last["stage_id"])
        self.assertTrue(staging.occupied(self.root, first))
        self.assertEqual((old / "note").read_bytes(), b"legacy")
        self.assertEqual(self.worker()["state"], "done")
        self.assertTrue(self.load()["runs"][-1]["resumed"])


class Compatibility(Workspace):
    def test_codex_marked_and_unmarked_progress_vs_duplicates(self):
        def msg(text, phase=None):
            item = {"type": "agent_message", "text": text}
            if phase:
                item["phase"] = phase
            return {"type": "item.completed", "item": item}

        def parse(items):
            rows = [
                {"type": "thread.started", "thread_id": "fixture"},
                {"type": "turn.started"},
                *items,
                {"type": "turn.completed"},
            ]
            return agents.parse_output("\n".join(map(encode, rows)), "codex", None)

        tool = {"type": "item.completed", "item": {"type": "command_execution"}}
        for marked in (True, False):
            progress = msg("확인 중", "commentary" if marked else None)
            final = msg('{"ok":true}', "final_answer" if marked else None)
            self.assertEqual(parse([progress, tool, progress, final])[1], {"ok": True})
            for items in (
                [final, final],
                [progress, tool],
                [final, progress],
                [final, {"type": "turn.failed"}],
            ):
                with self.assertRaises(Problem):
                    parse(items)
        for items in (
            [msg("확인 중"), msg("{}", "final_answer")],
            [msg("```json\n{}\n```"), msg("{}")],
            [msg("설명 {}"), msg("{}")],
        ):
            with self.assertRaises(Problem):
                parse(items)

    def test_exit_categories_redact_stderr(self):
        for i, (text, category) in enumerate(
            (
                ("unsupported option", "option"),
                ("authentication failed", "auth"),
                ("invalid model", "model"),
                ("429", "quota"),
                ("permission denied", "permission"),
                ("connection refused", "network"),
                ("other", "exit"),
            ),
            1,
        ):
            rid = f"W{i:04d}"
            log = process.log_file(self.root, rid)
            cmd = [
                sys.executable,
                "-c",
                "import sys;print(sys.argv[1], 'SECRET-12345',file=sys.stderr);sys.exit(1)",
                text,
            ]
            with self.assertRaises(Problem) as context:
                process.invoke(cmd, self.root, "", 3, process.stop_file(self.root, rid), log)
            self.assertIn(category + " exit=1", log.read_text())
            self.assertNotIn("SECRET-12345", log.read_text() + str(context.exception))

    def test_feature_switching_and_legacy_mapping(self):
        old = "Unit/SignalRx/implementation/codex"
        atomic(self.root / "sessions.json", encode({old: {"id": "legacy-sid", "run": "W0000"}}))
        self.assertEqual(self.state("T01")["sessions"]["codex"], "legacy")
        b = self.load()
        t = dict(b["tasks"][0], id="T09")
        del t["feature"]
        records.add_plan(self.root, b, {"id": "F09", "title": "fixture", "tasks": [t]})
        records.save(self.root, b)
        for tid in ("T01", "T09", "T01", "T09"):
            self.assertEqual(runner.run_one(self.root, tid, redo=True)["state"], "done")
        rows = self.load()["runs"]
        self.assertEqual([r["resumed"] for r in rows], [False, False, True, True])
        self.assertEqual(rows[0]["session_fingerprint"], rows[2]["session_fingerprint"])
        self.assertEqual(rows[1]["session_fingerprint"], rows[3]["session_fingerprint"])
        self.assertNotEqual(rows[0]["session_fingerprint"], rows[1]["session_fingerprint"])
        self.assertEqual(len(records.sessions(self.root)), 3)
        self.assertIn(old, records.sessions(self.root))
        self.assertNotIn("legacy-sid", encode(self.desk.state()))

    def test_missing_review_paused_once_and_cancel_does_not_requeue(self):
        for tid in ("T01", "T02"):
            runner.run_one(self.root, tid)
        for i in range(2):
            with Desk(self.root) as desk:
                b = self.load()
                self.assertTrue(desk.state()["paused"])
                jobs = tickets.waiting(b)
                self.assertEqual([j["review_tasks"] for j in jobs], [["T01"], ["T02"]])
                self.assertTrue(all(j["recovered"] for j in jobs))
                self.assertEqual(len(b["runs"]), 2)
                if i:
                    for job in jobs:
                        self.submit("cancel", job=job["id"])
        with Desk(self.root):
            self.assertFalse(tickets.waiting(self.load()))
            self.assertEqual(len(self.load()["runs"]), 2)

    def test_failed_review_is_not_retried_on_restart(self):
        for tid in ("T01", "T02"):
            runner.run_one(self.root, tid)
        for module in ("LightCtrl", "SignalRx"):
            runner.review(self.root, "F01", automatic=True, module=module, simulation={"fail": True})
        with self.desk:
            self.assertFalse(tickets.waiting(self.load()))
            self.assertEqual(len(self.load()["runs"]), 4)
