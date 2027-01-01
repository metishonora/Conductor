"""Everything after an implementation: test cases, a build, SIL and the board, one step at a time."""

import contextlib
import io
import json
import shutil
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import conductor

from engine import links, records, sources, verify
from engine.common import BASE, Problem, atomic, digest, read_text
from engine.desk import Desk


class VerifyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "공간"
        with contextlib.redirect_stdout(io.StringIO()):
            conductor.main(["-w", str(self.root), "init", "Body", "--sample"])
        board = read_text(self.root / "BOARD.md").replace('"mode": "cli"', '"mode": "demo"')
        atomic(self.root / "BOARD.md", board)
        from engine.settings import template

        atomic(self.root / "config.toml", template("demo"))
        shutil.copytree(BASE / "examples/connect", self.root / "connect", dirs_exist_ok=True)
        (self.root / "connect/connect.toml").replace(self.root / links.FILE)
        links._seen.clear()
        self.desk = Desk(self.root, delay=0.01)

    def open(self):
        self.desk.idle = 0.03
        self.desk.start()
        self.addCleanup(self.desk.close)

    def act(self, action, tid, **body):
        task = self.task(tid)
        return self.desk.action(
            {
                "action": action,
                "tasks": [tid],
                "stamps": {tid: task["stamp"]},
                "nonce": "N" + digest([action, tid, body, time.time()])[:20],
                **body,
            }
        )

    def task(self, tid):
        return next(t for t in self.desk.state()["tasks"] if t["id"] == tid)

    def until(self, tid, **want):
        """Wait until the next step of a thread looks like this."""
        end = time.monotonic() + 15
        while time.monotonic() < end:
            state = self.desk.state()
            task = next(t for t in state["tasks"] if t["id"] == tid)
            if any(j.get("task") == tid and j["state"] == "queued" for j in state["jobs"]):
                continue
            step = (task.get("checks") or {}).get("next") or {}
            if all(step.get(k) == v for k, v in want.items()) and task["state"] != "running":
                return task, step
            time.sleep(0.03)
        self.fail(f"{want} != {step}, {task['state']}, {task['checks']['records']}")

    def allow(self, tid, kind):
        _, step = self.until(tid, turn="allow", kind=kind)
        self.act("verify", tid, op="allow", kind=kind, seal=step["seal"])

    def kinds(self, tid):
        return [(r["kind"], r["state"]) for r in self.task(tid)["checks"]["records"]]

    def test_a_result_goes_all_the_way_and_the_board_waits_for_the_person(self):
        self.open()
        self.act("run", "T02")
        self.until("T02", turn="allow", kind="build")
        self.assertEqual(self.kinds("T02"), [("tc", "done")])
        self.allow("T02", "build")
        self.allow("T02", "sil")
        self.allow("T02", "t32")
        task, step = self.until("T02", turn="equip")
        self.assertEqual(
            self.kinds("T02"), [("tc", "done"), ("build", "passed"), ("sil", "passed"), ("plan", "done")]
        )
        self.assertEqual(task["history"][0]["auto"], {"build": "passed", "sil": "passed", "left": 1})
        time.sleep(0.2)
        self.assertEqual(len(self.kinds("T02")), 4)  # Nothing touches the board by itself.
        self.act("verify", "T02", op="equip", kind="t32", record=step["record"])
        task, _ = self.until("T02", end=True)
        self.assertEqual(task["history"][0]["auto"], {"build": "passed", "sil": "passed", "t32": "passed"})
        b, _ = records.load(self.root)
        self.assertEqual(records.verdict(records.latest(b, {"id": "T02"})), "passed")
        self.assertTrue((self.root / "tests/LightCtrl/LightCtrl_tc.yaml").is_file())
        self.assertTrue((self.root / "t32/LightCtrl/LightCtrl.cmm").is_file())

    def test_board_pass_covers_only_the_requirements_sent_to_the_board(self):
        # Simulate a writer overlooking a requirement, without changing the requested scope.
        invoke = verify.process.invoke

        def omit_one(argv, cwd, stdin, *args, **kwargs):
            if "simulate.py" in str(argv) and "LIGHT-2" in stdin:
                request = json.loads(stdin)
                if request["simulation"].get("write") == "tc":
                    request["packet"]["requirements"].remove("LIGHT-2")
                    stdin = json.dumps(request)
            return invoke(argv, cwd, stdin, *args, **kwargs)

        self.open()
        with mock.patch.object(verify, "asked", return_value=["LIGHT-1", "LIGHT-2"]), mock.patch.object(
            verify.process, "invoke", omit_one
        ):
            self.act("run", "T02")
            self.allow("T02", "build")
        self.allow("T02", "sil")
        self.allow("T02", "t32")
        task, step = self.until("T02", turn="equip")
        self.assertEqual(task["checks"]["records"][0]["missing"], ["LIGHT-2"])
        self.assertEqual(task["history"][0]["auto"]["left"], 2)
        self.act("verify", "T02", op="equip", kind="t32", record=step["record"])
        task, step = self.until("T02", turn="error", kind="tc")
        run = task["history"][0]
        self.assertEqual(run["auto"]["t32"], "passed")
        self.assertEqual(run["auto"].get("left"), 1)
        self.assertEqual(records.verdict(run), "unverified")
        self.act("check", "T02", run=run["id"], build="passed", sil="passed")
        self.assertEqual(self.task("T02")["history"][0]["verification"], "unverified")
        # A board saved by the older release omitted the count on a T32 pass.
        with records.transaction(self.root) as (b, _):
            records.latest(b, {"id": "T02"})["auto"].pop("left")
            records.save(self.root, b)
        restored = self.task("T02")["history"][0]
        self.assertEqual(restored["auto"].get("left"), 1)
        self.assertEqual(records.verdict(restored), "unverified")
        with mock.patch.object(verify, "write", side_effect=Problem("일시적으로 작성할 수 없습니다.")):
            self.act("verify", "T02", op="again", kind="tc", record=step["record"])
            task, step = self.until("T02", turn="error", kind="tc")
        self.assertEqual(task["history"][0]["auto"]["left"], 1)
        self.assertEqual(task["history"][0]["verification"], "unverified")
        with mock.patch.object(verify, "asked", return_value=["LIGHT-1", "LIGHT-2"]):
            self.act("verify", "T02", op="again", kind="tc", record=step["record"])
            task, new = self.until("T02", turn="equip")
        self.assertEqual(task["checks"]["records"][-1]["kind"], "plan")
        self.assertNotIn("t32", task["history"][0]["auto"])
        self.assertEqual(task["history"][0]["verification"], "unverified")
        self.act("verify", "T02", op="equip", kind="t32", record=new["record"])
        task, _ = self.until("T02", end=True)
        self.assertEqual(task["history"][0]["verification"], "passed")

    def test_board_pass_does_not_stand_in_for_an_unconnected_sil(self):
        config = self.root / links.FILE
        atomic(config, read_text(config).replace("script = 'connect/sil.py'", "script = ''"))
        self.open()
        self.act("run", "T02")
        self.allow("T02", "build")
        self.allow("T02", "t32")
        _, step = self.until("T02", turn="equip")
        self.act("verify", "T02", op="equip", kind="t32", record=step["record"])
        task, _ = self.until("T02", end=True)
        run = task["history"][0]
        self.assertEqual(run["auto"]["left"], 1)
        self.assertEqual(run["verification"], "unverified")
        self.act("check", "T02", run=run["id"], sil="passed")
        self.assertEqual(self.task("T02")["history"][0]["verification"], "passed")
        self.act("check", "T02", run=run["id"], sil="failed")
        self.assertEqual(self.task("T02")["state"], "test_failed")
        self.act("check", "T02", run=run["id"])
        self.assertEqual(self.task("T02")["history"][0]["verification"], "unverified")

    def test_manual_build_does_not_hide_a_failed_automatic_sil(self):
        config = self.root / links.FILE
        atomic(config, read_text(config).replace("script = 'connect/build.py'", "script = ''"))
        self.open()
        self.act("run", "T01")
        self.allow("T01", "sil")
        task, step = self.until("T01", turn="failed", kind="sil")
        rid = task["history"][0]["id"]
        for sil in (None, "passed"):
            self.act("check", "T01", run=rid, build="passed", sil=sil)
            task = self.task("T01")
            self.assertEqual(task["state"], "test_failed")
            self.assertEqual(task["checks"]["next"], step)
            self.assertEqual(task["history"][0]["verification"], "failed")
            self.assertEqual(task["history"][0]["report"]["verification"], "unverified")
        # A broken retry produces no new test result, even if the manual form contains two passes.
        with mock.patch.object(verify, "execute", side_effect=Problem("SIL 실행 오류")):
            self.act("verify", "T01", op="again", kind="sil", record=step["record"])
            task, step = self.until("T01", turn="error", kind="sil")
        self.assertEqual(task["history"][0]["verification"], "failed")
        self.act("check", "T01", run=rid)
        self.assertEqual(self.task("T01")["state"], "test_failed")
        # A subsequent successful run of the same cases does replace the failure.
        script = self.root / "connect/sil.py"
        atomic(script, read_text(script).replace("found = fault and fault[1] in code", "found = False"))
        self.act("verify", "T01", op="again", kind="sil", record=step["record"])
        self.allow("T01", "sil")
        task, _ = self.until("T01", end=True)
        self.assertEqual(task["history"][0]["verification"], "passed")
        self.assertEqual(self.kinds("T01")[-3:], [("sil", "failed"), ("sil", "error"), ("sil", "passed")])

    def test_combined_verdict_uses_all_checks_on_the_same_run(self):
        for auto, checked, expected in (
            ({"sil": "passed"}, {"build": "failed"}, "failed"),
            ({"build": "failed"}, {"sil": "passed"}, "failed"),
            ({"sil": "passed", "t32": "failed"}, {"sil": "passed"}, "failed"),
            ({"sil": "passed", "left": 1}, {"build": "passed"}, "unverified"),
            ({"build": "passed"}, {"sil": "passed"}, "passed"),
            ({"sil": "passed"}, {"build": "passed"}, "passed"),
            ({}, {"build": "passed"}, "unverified"),
            ({"t32": "passed"}, {}, "passed"),
        ):
            with self.subTest(auto=auto, checked=checked):
                row = {"verification": "unverified", "auto": auto, "checked": checked}
                self.assertEqual(records.verdict(row), expected)

    def test_a_failure_waits_and_either_side_can_be_mended(self):
        self.open()
        self.act("run", "T01")
        self.allow("T01", "build")
        self.allow("T01", "sil")
        task, step = self.until("T01", turn="failed", kind="sil")
        self.assertEqual(task["state"], "test_failed")
        row = task["checks"]["records"][-1]
        self.assertEqual((row["total"], row["good"]), (2, 1))
        self.assertEqual(row["failed"][0]["actual"], "501 ms에 만료")
        self.assertEqual(row["failed"][0]["requirement"], "T01")
        full = self.desk.verification({"op": "record", "id": row["id"]})
        self.assertEqual(len(full["cases"]), 2)
        self.assertIn("TC_SignalRx_02 failed", full["log"])
        # The writer keeps a case that agrees with the specification.
        self.act("verify", "T01", op="fixTests", kind="sil", record=step["record"])
        task, step = self.until("T01", turn="blocked", kind="tc")
        self.assertIn("코드를 고쳐야", task["checks"]["records"][-1]["summary"])
        self.assertIn("501 ms에 만료", verify.book(records.load(self.root)[0])["tasks"]["T01"]["note"]["tc"])
        self.act("verify", "T01", op="fixCode", kind="tc", record=step["record"])
        task, _ = self.until("T01", turn="failed", kind="sil")
        self.assertIn("실제 501 ms에 만료", task["history"][0]["instruction"])
        file = self.root / "work/SignalRx/SignalRx.c"
        atomic(file, read_text(file).replace("> 500U", ">= 500U"))
        self.act("ack", "T01")
        # The old failed attempt at a test case does not block the new code.
        task, _ = self.until("T01", end=True)
        self.assertEqual(task["history"][0]["auto"], {"build": "passed", "sil": "passed", "left": 0})

    def test_mending_the_code_tells_the_worker_what_failed(self):
        self.open()
        self.act("run", "T01")
        self.allow("T01", "build")
        self.allow("T01", "sil")
        _, step = self.until("T01", turn="failed", kind="sil")
        self.act("verify", "T01", op="fixCode", kind="sil", record=step["record"], text="경계만 고쳐 주세요.")
        task, _ = self.until("T01", turn="failed", kind="sil")
        order = task["history"][0]["instruction"]
        self.assertTrue(order.startswith("SIL 실패를 고쳐 주세요.\n경계만 고쳐 주세요."))
        self.assertIn("TC_SignalRx_02 (T01), 기대 500 ms에 만료, 실제 501 ms에 만료", order)
        self.assertEqual([k for k, _ in self.kinds("T01")], ["tc", "build", "sil", "build", "sil"])

    def test_a_changed_script_asks_again_and_a_stale_answer_is_refused(self):
        self.open()
        self.act("run", "T01")
        _, step = self.until("T01", turn="allow", kind="build")
        file = self.root / "connect/build.py"
        atomic(file, read_text(file) + "\n# 바뀜\n")
        with self.assertRaisesRegex(Problem, "스크립트가 바뀌었습니다"):
            self.act("verify", "T01", op="allow", kind="build", seal=step["seal"])
        self.assertIn("# 바뀜", self.desk.verification({"op": "script", "kind": "build"})["files"][0]["text"])
        self.allow("T01", "build")
        _, step = self.until("T01", turn="allow", kind="sil")
        atomic(self.root / "connect/shared.py", "VALUE = 1\n")  # A helper can change what runs.
        _, again = self.until("T01", turn="allow", kind="sil")
        self.assertNotEqual(step["seal"], again["seal"])

    def test_what_an_adapter_may_not_hide(self):
        answers = {
            "raise SystemExit(3)": "SIL-EXIT",
            "pass": "SIL-RESULT",
            "done({'state': 'passed', 'cases': []})": "SIL-CASES",
            "done({'state': 'passed', 'cases': [{'id': ids[0], 'state': 'passed'}]})": "SIL-CASES",
            "done({'state': 'passed', 'cases': [{'id': i, 'state': 'skipped'} for i in ids]})": "SIL-CASES",
            "done({'state': 'great'})": "SIL-RESULT",
            "done({'state': 'error', 'message': '라이선스가 없어요.'})": "SIL-ENV",
        }
        head = (
            "import json, sys\njob = json.load(open(sys.argv[1], encoding='utf-8'))\n"
            "ids = [c['id'] for c in job['cases']]\n"
            "def done(x): json.dump(x, open(job['result'], 'w', encoding='utf-8'))\nprint('기록')\n"
        )
        data = links.load(self.root)
        file = self.root / "connect/sil.py"
        for n, (body, code) in enumerate(answers.items()):
            atomic(file, head + body + "\n")
            job = {"cases": [{"id": "A"}, {"id": "B"}], "seal": links.script(self.root, data, "sil")[1]}
            with self.subTest(body), self.assertRaises(verify.ScriptError) as caught:
                verify.execute(self.root, f"X{n}", "sil", job, data)
            self.assertEqual(caught.exception.code, code)
            self.assertIn("기록", read_text(self.root / f"checks/X{n}/output.txt"))
        # A failed case outranks the word of the script.
        atomic(file, head + "done({'state': 'passed', 'cases': [{'id': i, 'state': 'failed'} for i in ids]})\n")
        job["seal"] = links.script(self.root, data, "sil")[1]
        self.assertEqual(verify.execute(self.root, "X9", "sil", job, data)["state"], "failed")

    def test_a_restart_holds_everything_until_the_person_continues(self):
        self.open()
        self.act("run", "T01")
        self.allow("T01", "build")
        self.allow("T01", "sil")
        self.until("T01", turn="failed", kind="sil")
        with records.transaction(self.root) as (b, _):
            row = b["verify"]["records"][-1]
            row.update(state="running", ended=None)
            records.save(self.root, b)
        self.desk.close()
        self.desk = Desk(self.root, delay=0.01)
        self.open()
        task, step = self.until("T01", turn="stopped", kind="sil")
        self.act("verify", "T01", op="again", kind="sil", record=step["record"])
        self.until("T01", turn="failed", kind="sil")

    def test_a_running_script_can_be_stopped(self):
        file = self.root / "connect/build.py"
        atomic(file, "import time\ntime.sleep(30)\n")
        self.open()
        self.act("run", "T01")
        self.allow("T01", "build")
        end = time.monotonic() + 10
        while time.monotonic() < end:
            busy = self.task("T01")["checks"]["next"].get("busy")
            if busy:
                break
            time.sleep(0.02)
        self.desk.action({"action": "stop", "run": busy, "nonce": "stop1"})
        task, _ = self.until("T01", turn="stopped", kind="build")
        self.assertEqual(task["checks"]["records"][-1]["error"], "멈췄어요.")

    def test_an_older_result_starts_only_when_asked(self):
        toml = self.root / links.FILE
        text = read_text(toml)
        atomic(toml, "")
        self.open()
        self.act("run", "T01")
        while self.task("T01")["state"] != "done":
            time.sleep(0.03)
        atomic(toml, text)
        time.sleep(0.15)
        task = self.task("T01")
        self.assertEqual((task["checks"]["next"], task["checks"]["armed"]), (None, False))
        self.act("verify", "T01", op="start")
        self.until("T01", turn="allow", kind="build")

    def test_without_a_writer_only_the_build_is_needed(self):
        atomic(self.root / links.FILE, "[build]\nscript = 'connect/build.py'\n")
        self.open()
        self.act("run", "T02")
        self.allow("T02", "build")
        task, _ = self.until("T02", end=True)
        self.assertEqual(task["history"][0]["auto"], {"build": "passed"})
        b, _ = records.load(self.root)
        self.assertEqual(records.verdict(records.latest(b, {"id": "T02"})), "unverified")

    def test_a_report_must_account_for_its_files(self):
        packet = {"requirements": ["R1", "R2"]}
        case = {"id": "A", "requirement": "R1", "title": "t", "file": "tests/a.yaml"}
        good = {"state": "done", "summary": "s", "remaining": "없음", "cases": [case], "uncovered": []}
        verify.check_report(good, "tc", packet, {"a.yaml": "x"})
        plan = {k: v for k, v in good.items() if k != "uncovered"}
        plan.update(equipment="board", steps=["read"])
        with self.assertRaisesRegex(Problem, "시나리오에 빠진 요구사항"):
            verify.check_report(plan, "plan", packet, {"a.yaml": "x"})
        for change, files in (
            ({}, {}),
            ({"cases": [{**case, "requirement": "R9"}]}, {"a.yaml": "x"}),
            ({"cases": [case, dict(case)]}, {"a.yaml": "x"}),
            ({"cases": []}, {"a.yaml": "x"}),
            ({"extra": 1}, {"a.yaml": "x"}),
        ):
            with self.subTest(change), self.assertRaises(Problem):
                verify.check_report({**good, **change}, "tc", packet, files)

    def test_the_practice_connection_and_a_rehearsal(self):
        self.assertFalse([r for r in links.check(self.root)[1:] if r[0] == "X"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            conductor.main(["-w", str(self.root), "connect", "--try", "build"])
        self.assertIn("O BUILD-TRY", out.getvalue())
        self.assertNotIn("verify", records.load(self.root)[0])
        atomic(self.root / "connect/sil.py", "def (:\n")
        found = {r[1]: r[0] for r in links.check(self.root)}
        self.assertEqual(found["SIL-SCRIPT"], "X")
        for bad in ("'../sil.py'", "'sil.py'", "'connect/../../x.py'", "'connect/sil.bat'"):
            atomic(self.root / links.FILE, f"[sil]\nscript = {bad}\n")
            with self.subTest(bad):
                self.assertEqual(links.check(self.root)[-2][:2], ("X", "SIL-SCRIPT"))

    def test_databases_follow_the_version(self):
        top = self.root.parent / "db"
        atomic(top / "2.3/body.dbc", "BO_ 100 Body: 8\n")
        atomic(top / "2.4/body.dbc", "BO_ 200 Body: 8\n")
        (top / "dal").mkdir()
        with zipfile.ZipFile(top / "dal/Light 2.3.xlsx", "w") as book:
            ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
            rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
            book.writestr(
                "xl/workbook.xml",
                f'<workbook {ns} xmlns:r="{rel}"><sheets><sheet name="신호" r:id="a"/></sheets></workbook>',
            )
            book.writestr(
                "xl/_rels/workbook.xml.rels",
                '<Relationships><Relationship Id="a" Target="worksheets/s1.xml"/></Relationships>',
            )
            book.writestr("xl/sharedStrings.xml", f"<sst {ns}><si><t>단위</t></si></sst>")
            book.writestr(
                "xl/worksheets/s1.xml",
                f'<worksheet {ns}><sheetData><row><c r="A1"><v>7</v></c><c r="C1" t="s"><v>0</v></c></row>'
                "</sheetData></worksheet>",
            )
        atomic(
            self.root / links.FILE,
            f"[references.can]\ntitle = 'CAN DB'\npath = '{top}/{{version}}/*.dbc'\n"
            f"[references.dal]\ntitle = 'DAL DB'\npath = '{top}/dal/{{name}} {{version}}.xlsx'\n",
        )
        b, _ = records.load(self.root)
        b.update(release="2.3", areas=[{"id": "A01", "title": "Light"}])
        b["features"][0].update(area="A01", release="2.3")
        place = self.root.parent / "stage"
        place.mkdir()
        told = sources.provide(self.root, b, b["tasks"][1], place, None)
        self.assertEqual(
            told,
            [
                {"title": "CAN DB", "file": "_reference/can/body.dbc"},
                {"title": "DAL DB", "file": "_reference/dal/Light 2.3.xlsx.txt"},
            ],
        )
        self.assertIn("100", read_text(place / told[0]["file"]))
        self.assertEqual(read_text(place / told[1]["file"]), "## 신호\n7\t\t단위\n")
        rows = {r[1]: r[0] for r in links.check(self.root, ("Light",), "2.4")}
        self.assertEqual((rows["REF-CAN"], rows["REF-DAL-VERSION"]), ("O", "X"))
        (top / "2.3/body.dbc").write_bytes(b"\0\1\2")
        links._seen.clear()
        rows = {r[1]: r[0] for r in links.check(self.root, ("Light",), "2.3")}
        self.assertEqual(rows["REF-CAN-READ"], "X")

    def test_a_worker_gets_the_databases_and_leaves_none_behind(self):
        atomic(self.root / "db/a.dbc", "BO_ 1\n")
        atomic(self.root / links.FILE, "[references.can]\npath = 'db/*.dbc'\n")
        seen = []
        from engine import agents

        call = agents.call

        def watch(root, settings, mode, run, packet, *rest):
            seen.append((packet.get("references"), (run["_cwd"] / "_reference/can/a.dbc").is_file()))
            return call(root, settings, mode, run, packet, *rest)

        self.open()
        with mock.patch.object(agents, "call", watch):
            self.act("run", "T02")
            end = time.monotonic() + 10
            while self.task("T02")["state"] != "done" and time.monotonic() < end:
                time.sleep(0.03)
        self.assertEqual(self.task("T02")["state"], "done")
        self.assertEqual(seen[0], ([{"title": "can", "file": "_reference/can/a.dbc"}], True))

    def test_code_that_changed_meanwhile_is_not_called_tested(self):
        source = self.root / "work/SignalRx/SignalRx.c"
        script = self.root / "connect/build.py"
        atomic(script, f"open({str(source)!r}, 'a').write('/* x */')\n" + read_text(script))
        self.open()
        self.act("run", "T01")
        self.allow("T01", "build")
        end = time.monotonic() + 10
        while self.task("T01")["state"] != "changed" and time.monotonic() < end:
            time.sleep(0.03)
        time.sleep(0.1)
        self.assertEqual(self.kinds("T01"), [("tc", "done"), ("build", "stale")])
        self.assertNotIn("auto", records.latest(records.load(self.root)[0], {"id": "T01"}))

    def test_the_writer_sees_the_specification_and_not_the_code(self):
        from engine import process
        from engine.settings import Settings

        config = read_text(self.root / "config.toml")
        exe = self.root / "cli.bin"
        atomic(exe, "")
        for driver in ("codex", "claude"):
            config = config.replace(f"\n{driver} = ''", f"\n{driver} = '{exe}'")
        atomic(self.root / "config.toml", config.replace("approved = false", "approved = true"))
        atomic(self.root / "work/SignalRx/SignalRx.h", "bool signal_expired(void);\n")
        b, ds = records.load(self.root)
        task = {**b["tasks"][0], "context": ["SignalRx.h"]}
        seen = {}

        def answer(argv, cwd, stdin, *rest):
            seen.update(argv=argv, stdin=stdin, files=sorted(verify.texts(cwd)))
            atomic(cwd / "tests/SignalRx_tc.yaml", "- id: A\n")
            case = {"id": "A", "requirement": "T01", "title": "경계", "file": "SignalRx_tc.yaml"}
            report = {"state": "done", "summary": "s", "remaining": "없음", "cases": [case], "uncovered": []}
            lines = [
                {"type": "thread.started", "thread_id": "s1"},
                {"type": "turn.started"},
                {"type": "item.completed", "item": {"type": "agent_message", "text": json.dumps(report)}},
                {"type": "turn.completed"},
            ]
            return "\n".join(json.dumps(x) for x in lines).encode()

        packet = verify.brief(self.root, b, ds, task, "tc", {"note": {}}, {})
        data = links.load(self.root)
        with mock.patch.object(process, "invoke", answer):
            found = verify.write(
                self.root, Settings(self.root), "cli", "V0001", "tc", "SignalRx", packet, b, task, data, 0
            )
        self.assertEqual((found["state"], found["cases"], found["missing"]), ("done", 1, []))
        self.assertEqual(
            seen["files"], ["examples/example_tc.yaml", "guide/tc_guide.md", "interface/SignalRx.h"]
        )
        self.assertNotIn("elapsed_ms", seen["stdin"])
        self.assertIn("workspace-write", seen["argv"])
        self.assertEqual(read_text(self.root / "tests/SignalRx/SignalRx_tc.yaml"), "- id: A\n")

    def test_a_damaged_record_is_refused(self):
        b, _ = records.load(self.root)
        b["verify"] = {"tasks": {}, "allowed": {}, "records": [{"id": "V0009"}]}
        atomic(self.root / "BOARD.md", json.dumps(b))
        with self.assertRaises((Problem, KeyError)):
            verify.validate(b)


if __name__ == "__main__":
    unittest.main()
