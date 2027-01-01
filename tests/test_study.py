"""Evidence, provider contracts, cache isolation and authenticated loopback access."""

import os
import shutil
import tempfile
import unittest
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

from phase24 import serve
from phase30 import golden

from engine import analyst, coordinator, pdf, records, requirements, study
from engine.common import BASE, Problem, atomic, decode, encode, lock, read_text
from engine.desk import Desk
from engine.settings import template


class StudyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "합성 사양 시험"
        self.area = study.sample(self.root)
        self.file = self.root / "specs/Beacon 2.0.txt"

    def run_study(self):
        return study.run(self.root, self.area)

    def test_changes_questions_and_pages(self):
        data = self.run_study()
        golden(data)
        self.assertEqual({q["id"] for q in data["questions"]}, {"Q001", "Q002", "Q003", "Q004"})
        current = {r["id"]: r for r in data["requirements"]}
        self.assertEqual(len(current["RX-030"]["texts"]), 2)
        self.assertEqual(len(current["RX-030"]["evidence"]), 2)
        self.assertEqual(current["LC-030"]["modules"], ["LightCtrl"])
        self.assertEqual(current["RX-040"]["modules"], ["SignalRx"])
        self.assertEqual(len(current["SYS-001"]["modules"]), 5)
        self.assertFalse(data["unsure"][1])
        self.assertIn("Locked Service", study.markdown(data))
        self.assertIn("그림 비교 미실시", study.markdown(data))
        content = study.markdown(data, selected=["Q001"])
        self.assertIn("2쪽", content)
        self.assertNotIn("MirrorCtrl", content)
        with self.assertRaises(Problem):
            study.markdown(data, selected=["Q404"])

    def test_cached_without_inference_and_tampered_record(self):
        with patch.object(analyst, "analyze") as call:
            a = self.run_study()
            b = self.run_study()
            self.assertEqual(a, b)
            call.assert_not_called()
        board, _ = records.load(self.root)
        self.assertEqual(len(board["studies"]), 1)
        path = study.location(self.root, a["id"])
        atomic(path, read_text(path).replace("500 ms", "800 ms"))
        with self.assertRaisesRegex(Problem, "변경"):
            self.run_study()
        with self.assertRaises(Problem):
            study.load(self.root, board, "../escape")
        with self.assertRaises(Problem):
            study.load(self.root, board, a["id"], area="A02")

    def test_source_same_size_and_date_twin_and_revert(self):
        first = self.run_study()
        original = self.file.read_bytes()
        old = self.file.stat()
        self.file.write_bytes(original.replace(b"400 ms", b"700 ms"))
        os.utime(self.file, ns=(old.st_atime_ns, old.st_mtime_ns))
        board, _ = records.load(self.root)
        with self.assertRaisesRegex(Problem, "바뀌"):
            study.load(self.root, board, first["id"], verify=True)
        second = self.run_study()
        self.assertNotEqual(first["id"], second["id"])
        self.file.write_bytes(original)
        self.assertEqual(self.run_study(), first)
        self.assertEqual(Desk(self.root).state()["studies"]["A01"]["id"], first["id"])
        self.file.with_suffix(".pdf").write_bytes(b"%PDF synthetic only")
        self.assertTrue(Desk(self.root).state()["studies"]["A01"]["stale"])

    def test_concurrent_study_never_duplicates_the_call(self):
        with lock(self.root / ".locks/study-A01.lock", wait=False) as acquired:
            self.assertTrue(acquired)
            with self.assertRaisesRegex(Problem, "이미 분석"):
                self.run_study()
        self.assertNotIn("studies", records.load(self.root)[0])

    def test_source_changed_during_analysis_leaves_no_result(self):
        original = requirements.compile_study

        def altered(*args):
            data = original(*args)
            atomic(self.file, read_text(self.file).replace("400 ms", "800 ms"))
            return data

        with (
            patch.object(requirements, "compile_study", side_effect=altered),
            self.assertRaises(Problem),
        ):
            self.run_study()
        self.assertNotIn("studies", records.load(self.root)[0])
        self.assertFalse((self.root / "studies").exists())

    def test_unreadable_and_no_previous_are_not_new_or_universal(self):
        current = "SW-C Demo\nREQ-01 입력 Sensor | 측정 신호\nREQ-02 출력 Alarm | 경보\n\f\n\f서술형 미분류 문장"
        data = requirements.compile_study([None, current], [None, "1.0"])
        self.assertEqual(data["blank"][1], [2])
        self.assertEqual(data["changes"], [])
        self.assertEqual(data["unassigned"][1][0]["page"], 3)
        self.assertEqual(data["common"], [])
        self.assertEqual(data["modules"][0]["input"], ["REQ-01"])
        self.assertEqual(data["modules"][0]["output"], ["REQ-02"])
        self.assertEqual(data["modules"][0]["role"], [])
        self.assertEqual(requirements.compile_study([None, "자유 형식"], [None, "1.0"])["modules"], [])

    def test_struck_text_is_not_a_requirement_or_question(self):
        doc = "SW-C Aaa\nREQ-01 Rule End at ~~TBD~~ 20 ms.\n~~REQ-02 Rule TBD~~"
        data = requirements.compile_study([None, doc], [None, "1.0"])
        self.assertEqual(data["requirements"][0]["texts"], ["End at 20 ms."])
        self.assertEqual(data["questions"], [])
        self.assertEqual(len(data["requirements"]), 1)

    def test_one_number_used_twice_asks_instead_of_failing(self):
        def doc(*parts):
            return "\n".join(f"{i}. SW-C {name}\n{body}" for i, (name, body) in enumerate(parts, 1))

        rx = ("SignalRx", "RX-1 Rule Clear the flag after 500 ms.")
        lamp = ("LightCtrl", "RX-1 Rule Turn the lamp off.")
        both = requirements.compile_study([doc(rx), doc(rx, lamp)], ["1.0", "2.0"])
        self.assertEqual([c["id"] for c in both["changes"]], ["RX-1-LightCtrl"])
        q = next(q for q in both["questions"] if q["origin"] == "duplicate")
        self.assertTrue(q["required"])
        self.assertEqual(q["modules"], ["SignalRx", "LightCtrl"])
        # Order does not matter, and the one that stays keeps its name.
        for order in ((lamp, rx), (rx, lamp)):
            self.assertEqual(
                requirements.compile_study([doc(rx, lamp), doc(*order)], ["1.0", "2.0"])["changes"], []
            )
        gone = requirements.compile_study([doc(rx, lamp), doc(lamp)], ["1.0", "2.0"])
        self.assertEqual([(c["id"], c["kind"]) for c in gone["changes"]], [("RX-1", "deleted")])
        self.assertFalse([q for q in gone["questions"] if q["origin"] == "duplicate"])
        struck = (rx[0], "~~" + rx[1] + "~~")
        crossed = requirements.compile_study([doc(rx, lamp), doc(struck, lamp)], ["1.0", "2.0"])
        self.assertEqual([(c["id"], c["kind"]) for c in crossed["changes"]], [("RX-1", "struck")])
        # Within one module it is only a remark, unless the values disagree.
        for text, required in (("Turn on.", False), ("Turn on after 400 ms.", True)):
            data = requirements.compile_study(
                [None, doc((rx[0], rx[1] + "\nRX-1 State Idle -> " + text))], [None, "2.0"]
            )
            q = next(q for q in data["questions"] if q["origin"] == "duplicate")
            self.assertEqual(q["required"], required)

    def test_ambiguous_signal_is_unknown_without_guessing_a_producer(self):
        text = "SW-C SourceA\nA-10 Output Status\nSW-C SourceB\nB-10 Output Status\nSW-C Monitor\nM-10 Input Status"
        data = requirements.compile_study([None, text], [None, "2.0"])
        self.assertEqual(data["ambiguousSignals"], ["Status"])
        self.assertEqual(data["interfaces"], [])
        self.assertTrue(all(q["uncertain"] for q in data["questions"]))

    def test_untrusted_model_cannot_invent_a_line_or_revive_a_deletion(self):
        text = "SW-C TempSensor\n온도 상한 정의\n~~TS-010 Rule Do not use~~"
        fact = {
            "module": "TempSensor",
            "kind": "rule",
            "lines": [2],
            "signal": "",
            "summary": "상한 확인",
        }

        def build(value, questions=None):
            return requirements.compile_study(
                [None, text],
                [None, "1.0"],
                model={"facts": [value], "questions": questions or [], "prior": []},
            )

        result = build(fact)
        evidence = result["requirements"][0]["evidence"][0]
        self.assertEqual(evidence, {"line": 2, "page": 1, "quote": "온도 상한 정의", "version": "1.0"})
        for update in (
            {"lines": [3]},
            {"lines": [True]},
            {"lines": [-1]},
            {"lines": [5]},
            {"module": "Injected"},
            {"signal": "Ghost", "kind": "output"},
            {"page": 1},
            {"kind": "meta"},
            {"lines": []},
            {"summary": None},
        ):
            with self.subTest(update=update), self.assertRaises(Problem):
                build({**fact, **update})
        with self.assertRaisesRegex(Problem, "질의"):
            build(fact, [{"question": "얼마입니까?", "lines": [1], "reason": "모호", "required": True}])

    def test_invalid_pdf_position_is_a_safe_failure(self):
        response = {
            "ok": True,
            "steps": [{}, {"result": [{"lines": [{"text": "synthetic", "rect": [1, 2, 3]}]}]}],
        }
        with (
            patch.object(pdf, "launch", side_effect=[b"synthetic", encode(response).encode()]),
            self.assertRaises(Problem),
        ):
            pdf.words("fixture", self.file)

    def test_fragmented_header_and_two_narrow_letters(self):
        def page(revision):
            return {
                "lines": [
                    {"text": name, "rect": [x, 10, x + 8, 20]}
                    for x, name in enumerate(["ABC", "/", "Example", "Rev " + revision], 1)
                    for x in [x * 20]
                ]
            }

        self.assertEqual(pdf.same_pages([page("1.0")], [page("2.0")]), [(0, 0)])
        self.assertEqual(pdf.strike("MirrorCtrl", [(306, 318)], 227, 319), ("MirrorCtrl", True))
        self.assertEqual(pdf.strike("MirrorCtrl", [(227, 319)], 227, 319), ("~~MirrorCtrl~~", True))

    def test_approval_tied_to_cli_and_live(self):
        with patch.object(analyst, "analyze") as call:
            with self.assertRaises(Problem):
                study.run(self.root, self.area, live=True)
            with self.assertRaises(Problem):
                study.run(self.root, self.area, options={"model": "sol"})
            with records.transaction(self.root) as (board, _):
                board["mode"] = "cli"
                records.save(self.root, board)
            with self.assertRaisesRegex(Problem, "사내 연결"):
                study.run(self.root, self.area, live=True)
            call.assert_not_called()

    def test_authenticated_study_api_and_poll_privacy(self):
        with serve(self.root) as client:

            def action(body, auth=True):
                server = client.server
                connection = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                headers = {"Origin": server.origin, "Content-Type": "application/json"}
                if auth:
                    headers["X-Conductor"] = server.secret
                try:
                    connection.request("POST", "/api/study", encode(body).encode(), headers)
                    result = connection.getresponse()
                    return result.status, decode(result.read().decode())
                finally:
                    connection.close()

            query = {"op": "read", "area": "A01"}
            self.assertEqual(action(query, False)[0], 403)
            self.assertEqual(action({**query, "live": True})[0], 409)
            code, data = action(query)
            self.assertEqual(code, 200)
            golden(data)
            state = client.state()
            self.assertEqual(state["studies"]["A01"]["counts"]["modules"], 5)
            self.assertNotIn("RxValid", encode(state))
            self.assertEqual(action({"op": "get", "id": data["id"], "area": "A99"})[0], 409)
            code, doc = action({"op": "questions", "area": "A01", "questions": ["Q001"]})
            self.assertEqual(code, 200)
            self.assertNotIn("Q002", doc["markdown"])
            self.assertIn("Q001", doc["markdown"])

    def test_coordinator_scoped_summary_and_stale_warning(self):
        self.run_study()
        board, _ = records.load(self.root)
        view = study.context(self.root, board, self.area, {"LightCtrl"})
        self.assertIn("RX-030", encode(view))
        self.assertNotIn("MIR-030", encode(view))
        self.assertEqual(view["modules"], ["LightCtrl"])
        result = coordinator.demo({"study": view, "request": "LightCtrl 입출력과 역할", "tasks": []})
        self.assertIn("RxValid", result["reply"])
        self.assertIn("3쪽", result["reply"])
        atomic(self.file, "아예 다른 사양입니다.")
        view = study.context(self.root, board, self.area)
        self.assertTrue(view["stale"])
        self.assertNotIn("requirements", view)

    @unittest.skipUnless(shutil.which("node"), "Node runs local mock CLI processes only")
    def test_approved_cli_isolation_three_drivers(self):
        program = (BASE / "tests/study_fixture.mjs").as_posix()
        node = Path(shutil.which("node")).resolve().as_posix()
        config = (
            template("demo")
            .replace("approved = false", "approved = true")
            .replace("antigravity_verified = false", "antigravity_verified = true")
        )
        for name, value in (
            ("node", node),
            ("codex", program),
            ("claude", program),
            ("antigravity", program),
        ):
            config = config.replace(name + " = ''", name + " = '" + value + "'")
        config += '\n[models.hydro]\ndriver="antigravity"\nid="test-hydro"\nefforts=["high"]\n'
        atomic(self.root / "config.toml", config)
        with records.transaction(self.root) as (board, _):
            board["mode"] = "cli"
            records.save(self.root, board)
        (self.root / "specs/Beacon 1.0.txt").unlink()
        atomic(self.file, "SW-C TempSensor\n온도 상한 정의는 추후 협의\n")
        atomic(self.root / "work/secret", "PRIVATE-WORKSPACE-DATA")
        for alias in ("sonnet", "sol", "hydro"):
            with self.subTest(driver=alias):
                data = study.run(self.root, self.area, live=True, options={"model": alias})
                self.assertEqual(data["questions"][0]["origin"], "model")
                self.assertEqual(data["requirements"][0]["evidence"][0]["line"], 2)
                self.assertEqual(data["requested"]["alias"], alias)
                self.assertNotIn("synthetic-private-study-session", encode(data))
                self.assertEqual(records.sessions(self.root), {})
                with patch.object(analyst, "analyze") as again:
                    self.assertEqual(
                        study.run(self.root, self.area, live=True, options={"model": alias}), data
                    )
                    again.assert_not_called()
