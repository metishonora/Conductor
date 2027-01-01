"""Comparing specifications needs no model. The coordinator and threads receive exact wording."""

import json
import sys
from pathlib import Path
from unittest.mock import patch

from engine import agents, coordinator, pdf, records, runner, specs, study
from engine.common import BASE, Problem, atomic, read_text
from tests.test_console import Workspace


def book(*pages, title="Charge", version="1.0"):
    total = len(pages)
    return "\f".join(
        f"{title} {version}\n{text}\n- {i} / {total} -\n" for i, text in enumerate(pages, 1)
    )


# Section numbers do not follow the page numbers, as in a real document.
NAMES = ["램프", "도어", "커넥터", "온도", "전압", "전류", "통신", "예약"]
BODY = [
    f"{i // 3 + 1}.{i % 3 + 1} {name} 기능\n{name} 입력을 확인한다.\n{name} 표시를 켠다."
    for i, name in enumerate(NAMES)
]


class CompareTests(Workspace):
    def items(self, old, new):
        return specs.compare(book(*old), book(*new, version="1.1"))["items"]

    def test_same_text_on_other_pages_is_no_change(self):
        self.assertEqual(self.items(BODY, BODY), [])
        joined = [BODY[0] + "\n" + BODY[1], *BODY[2:]]
        self.assertEqual(self.items(BODY, joined), [])
        wrapped = [BODY[0].replace("입력을 확인", "입력을\n확인"), *BODY[1:]]
        self.assertEqual(self.items(BODY, wrapped), [])

    def test_each_section_is_one_change_with_its_place(self):
        new = list(BODY)
        new[2] = new[2].replace("켠다", "끈다")
        new.insert(5, "5.1 새 기능 가\n가를 한다.\n5.2 새 기능 나\n나를 한다.")
        del new[7]
        found = self.items(BODY, new)
        self.assertEqual([i["kind"] for i in found], ["changed", "added", "added", "removed"])
        self.assertEqual(
            [i["heading"] for i in found], ["1.3 커넥터 기능", "5.1 새 기능 가", "5.2 새 기능 나", "3.1 통신 기능"]
        )
        self.assertEqual([(i["old_page"], i["page"]) for i in found], [(3, 3), (None, 6), (None, 6), (7, None)])

    def test_a_table_cell_keeps_its_row(self):
        table = "9. 한계값\n신호\n최대\nSIG_A\n53\nSIG_B\n53\nSIG_C\n53"
        found = self.items([*BODY, table], [*BODY, table.replace("SIG_B\n53", "SIG_B\n123")])
        self.assertEqual([(i["old"], i["new"]) for i in found], [("53", "123")])
        self.assertIn("SIG_B", found[0]["before"])


class SpecTests(Workspace):
    def setUp(self):
        super().setUp()
        self.submit("release", version="2.4")
        self.submit("area", title="Light", features=["F01"])
        self.folder = self.root / "specs"
        for version in ("2.3", "2.4"):
            atomic(
                self.folder / f"Light {version}.txt",
                read_text(BASE / f"examples/specs/Light {version}.txt"),
            )

    def read(self):
        return self.desk.spec({"area": "A01"})

    def status(self):
        return self.desk.state()["specs"].get("A01")

    def test_versions_come_from_file_names(self):
        for name in ("light_2.2.txt", "LIGHT-v2.10.txt", "Light notes.txt", "Lighting 2.3.5.txt"):
            atomic(self.folder / name, "x")
        found = specs.documents(self.root, "Light")
        self.assertEqual(set(found), {"2.2", "2.3", "2.4", "2.10"})
        self.assertEqual(specs.pair(self.root, "Light", "2.10")[1], "2.4")
        self.assertEqual(specs.pair(self.root, "Light", "2.4")[1], "2.3")

    def test_every_change_is_taken_or_set_aside(self):
        self.assertEqual(self.status()["state"], "unread")
        view = self.read()
        total = len(view["items"])
        self.assertEqual((self.status()["total"], self.status()["left"]), (total, total))
        self.submit("chat", text="변경 1, 3을 작업으로 나눠줘", area="A01")
        self.desk.talk()
        reply = self.load()["desk"]["messages"][-1]
        self.assertEqual(reply["state"], "done", reply["text"])
        self.submit("plan", proposal=reply["id"], confirmed=True, plan=reply["proposal"]["plan"])
        self.submit("skipChanges", area="A01", id=view["id"], items=[4], off=True)
        self.assertEqual(self.status()["left"], total - 3)
        rows = {i["n"]: i for i in self.read()["items"]}
        self.assertTrue(rows[1]["tasks"] and rows[3]["tasks"] and rows[4]["skipped"])
        self.submit("skipChanges", area="A01", id=view["id"], items=[4], off=False)
        self.assertEqual(self.status()["left"], total - 2)
        with self.assertRaises(Problem):
            self.submit("skipChanges", area="A01", id="old", items=[4], off=True)
        # The state that the page polls carries counts, never the wording.
        self.assertNotIn("400ms", json.dumps(self.desk.state()["specs"], ensure_ascii=False))

    def test_a_thread_receives_only_the_changes_it_names(self):
        self.read()
        task = {
            "module": "SignalRx",
            "goal": "반영",
            "accept": "확인",
            "source": "변경 1 · p.3",
            "files": ["SignalRx.c"],
        }
        self.submit("plan", area="A01", confirmed=True, plan={"title": "t", "tasks": [task]})
        key = self.load()["tasks"][-1]["id"]
        seen = {}
        real = agents.call

        def spy(root, settings, mode, run, packet, *args):
            seen[run["task"]] = packet
            return real(root, settings, mode, run, packet, *args)

        agents.call = spy
        try:
            runner.run_one(self.root, key)
            runner.run_one(self.root, "T01")
        finally:
            agents.call = real
        self.assertEqual([c["n"] for c in seen[key]["spec_changes"]], [1])
        self.assertIn("400ms", seen[key]["spec_changes"][0]["new"])
        self.assertNotIn("spec_changes", seen["T01"])

    def test_coordinator_receives_the_list_within_a_limit(self):
        self.read()
        b, _ = records.load(self.root)
        every = specs.for_coordinator(self.root, b, "A01", "무엇이 바뀌었어?")
        self.assertEqual((len(every["items"]), every["omitted"]), (every["total"], 0))
        one = specs.for_coordinator(self.root, b, "A01", "변경 2만 설명해줘")
        self.assertEqual([i["n"] for i in one["items"]], [2])
        limit = specs.BUDGET
        specs.BUDGET = 700
        try:
            part = specs.for_coordinator(self.root, b, "A01", "전체")
        finally:
            specs.BUDGET = limit
        self.assertTrue(part["omitted"] > 0)
        self.assertIn("spec_changes", coordinator.POLICY)

    def test_a_replaced_document_is_read_again(self):
        first = self.read()["id"]
        atomic(self.folder / "Light 2.4.txt", read_text(self.folder / "Light 2.4.txt") + "\n5. 추가\n새 문장이다.\n")
        self.assertEqual(self.status()["state"], "unread")
        self.assertNotEqual(self.read()["id"], first)

    def test_missing_unreadable_and_offline_documents(self):
        (self.folder / "Light 2.3.txt").unlink()
        self.assertEqual(self.status()["state"], "alone")
        with self.assertRaises(Problem):
            self.read()
        (self.folder / "Light 2.3.pdf").write_bytes(b"%PDF-1.4 synthetic")
        with self.assertRaisesRegex(Problem, "연습 모드"):
            self.read()

    def test_a_struck_requirement_is_a_deletion_and_never_live(self):
        old = [*BODY[:3], "2.1 유지\n그대로 둔다.\n2.2 점등\n램프를 5초 켠다.\n이력을 남긴다."]
        new = [*BODY[:3], "2.1 유지\n그대로 둔다.\n2.2 점등\n램프를 ~~5초~~ 7초 켠다.\n~~이력을 남긴다.~~"]
        gone = [*BODY[:3], "2.1 유지\n그대로 둔다.\n2.2 점등\n램프를 7초 켠다."]
        whole = [*BODY[:3], "2.1 유지\n그대로 둔다.\n~~2.2 점등~~\n~~램프를 5초 켠다.~~\n~~이력을 남긴다.~~"]
        kinds = lambda a, b: [i["kind"] for i in specs.compare(book(*a), book(*b))["items"]]
        self.assertEqual(kinds(old, new), ["changed"])
        self.assertEqual(kinds(old, whole), ["struck"])
        self.assertEqual(kinds(whole, whole), [])
        self.assertEqual(kinds(whole, old), ["added"])
        self.assertEqual(kinds(new, gone), [])  # It was already deleted.


class Sheet:
    """A drawn page: every character is a hollow box, and a strike is a line through it."""

    def __init__(self, *lines, box=None):
        self.lines, self.box = lines, box

    def rects(self):
        for i, line in enumerate(self.lines):
            text = line.replace("~~", "")
            width = sum(map(pdf.weight, text)) * 12
            yield line, text, [40, 40 + i * 24, 40 + width, 54 + i * 24]

    def pam(self, dpi):
        scale = dpi / 72
        width, height = int(500 * scale), int(400 * scale)
        body = bytearray(b"\xff" * (width * height * 4))

        def fill(x0, y0, x1, y1, color):
            for y in range(int(y0 * scale), max(int(y1 * scale), int(y0 * scale) + 1)):
                at, end = (y * width + int(x0 * scale)) * 4, (y * width + int(x1 * scale)) * 4
                body[at:end] = bytes(color) * ((end - at) // 4)

        for line, text, (x0, y0, _, y1) in self.rects():
            struck = [i % 2 == 1 for i, part in enumerate(line.split("~~")) for _ in part]
            for char, crossed in zip(text, struck):
                x1 = x0 + pdf.weight(char) * 12
                if not char.isspace():
                    for at in (x0 + 1.5, x1 - 2.5):
                        fill(at, y0 + 2, at + 1, y1 - 2, (0, 0, 0, 255))
                    fill(x0 + 1.5, y1 - 3, x1 - 1.5, y1 - 2, (0, 0, 0, 255))
                if crossed:
                    fill(x0, y0 + 7, x1 + 0.6, y0 + 8, (220, 0, 0, 255))
                x0 = x1
        if self.box:
            fill(*self.box, (0, 0, 0, 255))
        head = f"P7\nWIDTH {width}\nHEIGHT {height}\nDEPTH 4\nMAXVAL 255\nTUPLTYPE RGB_ALPHA\nENDHDR\n"
        return head.encode() + bytes(body)


class PdfTests(Workspace):
    def setUp(self):
        super().setUp()
        self.submit("release", version="2.4")
        self.submit("area", title="Light", features=["F01"])
        self.folder = self.root / "specs"
        self.folder.mkdir(exist_ok=True)
        self.books = {}
        self.real = pdf.launch
        pdf.launch = self.launch
        self.hidden = 0

    def tearDown(self):
        pdf.launch = self.real
        super().tearDown()

    def add(self, version, *sheets):
        file = self.folder / f"Light {version}.pdf"
        file.write_bytes(f"%PDF {version}".encode())
        self.books[file.name] = sheets
        return file

    def launch(self, tool, args, file):
        sheets = self.books[file.name]
        if args[0] == "text":  # Extracted text never tells what is struck.
            extra = "보이지 않는 글자" * self.hidden
            return "\f".join(
                "\n".join(x.replace("~~", "") for x in s.lines) + extra for s in sheets
            ).encode()
        if args[0] == "run":
            steps = json.loads(read_text(Path(args[2])))
            pages = [
                {"lines": [{"text": text, "rect": rect} for _, text, rect in s.rects()]}
                for s in sheets
            ]
            rows = [{"result": [pages[x["args"]["page"] - 1]]} for x in steps[1:]]
            return json.dumps({"ok": True, "steps": [{"result": [{}]}, *rows]}).encode()
        page, dpi, out = int(args[3]), int(args[5]), Path(args[7])
        out.write_bytes(sheets[page - 1].pam(dpi))
        return b""

    def read(self):
        b, _ = records.load(self.root)
        reader = pdf.Reader()
        while True:
            place, data, progress = specs.build(self.root, b, "A01", "pdfcraft-cli", reader)
            if not progress:
                return specs.view(self.root, b, "A01", place, data)

    def test_a_line_through_text_deletes_it(self):
        same = Sheet("1.1 개요 문장", "이 문서는 시험용 자료이다.")
        old = Sheet("2.1 램프 제어", "충전 중에는 램프를 켠다.", "대기 시간은 500 ms 이다.", "이력을 기록한다.")
        new = Sheet("2.1 램프 제어", "~~충전 중에는 램프를 켠다.~~", "대기 시간은 500 ms 이다.", "이력을 기록한다.")
        self.add("2.3", same, old)
        self.add("2.4", same, new)
        found = self.read()
        self.assertEqual([i["kind"] for i in found["items"]], ["struck"])
        self.assertEqual(found["items"][0]["new"], "~~충전 중에는 램프를 켠다.~~")
        self.assertEqual(found["unsure"], [])
        packet = specs.for_coordinator(self.root, records.load(self.root)[0], "A01", "전체")
        self.assertIn("~~충전", packet["items"][0]["new"])
        self.assertIn("취소선", coordinator.POLICY)

    def test_the_analysis_reuses_the_drawn_pages(self):
        self.add("2.3", Sheet("1.1 개요 문장", "이 문서는 시험용 자료이다.", "대기 시간은 500 ms 이다."))
        self.add("2.4", Sheet("1.1 개요 문장", "이 문서는 시험용 자료이다.", "대기 시간은 700 ms 이다."))
        self.read()
        b, _ = records.load(self.root)
        _, place = study.source(self.root, b, "A01", fresh=True)
        with patch.object(pdf, "launch", side_effect=AssertionError("drawn twice")):
            raw, reading, progress = specs.read_pair(place, "pdfcraft-cli", pdf.Reader())
        self.assertIsNone(progress)
        self.assertIn("700 ms", raw[1])
        self.assertEqual(raw, reading["texts"])
        # Another tool, a damaged copy or a changed file is read again.
        kept = next((self.root / "specs/.cache").glob("*.pages.json"))
        for spoil in (
            lambda: kept.write_text(read_text(kept).replace("700", "800"), encoding="utf-8"),
            lambda: self.add(
                "2.4", Sheet("1.1 개요 문장", "이 문서는 시험용 자료이다.", "대기 시간은 900 ms 이다.")
            ).write_bytes(b"%PDF revised"),
        ):
            spoil()
            _, place = study.source(self.root, b, "A01", fresh=True)
            raw, _, _ = specs.read_pair(place, "pdfcraft-cli", pdf.Reader())
            self.assertNotIn("800", raw[1])
        self.assertIn("900 ms", raw[1])

    def test_part_of_a_line_and_a_repeated_strike(self):
        old = Sheet("2.1 램프 제어 기능", "대기 시간은 500 ms 이다.", "~~경고음을 울린다.~~", "이력을 기록한다.")
        new = Sheet("2.1 램프 제어 기능", "대기 시간은 ~~500 ms~~ 700 ms 이다.", "~~경고음을 울린다.~~", "이력을 기록한다.")
        self.add("2.3", old)
        self.add("2.4", new)
        found = self.read()["items"]
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["new"], "대기 시간은 ~~500 ms~~ 700 ms 이다.")

    def test_only_the_drawing_changed(self):
        text = ("3.1 상태 전이 그림", "아래 그림에 나온 순서를 따른다.")
        self.add("2.3", Sheet(*text, box=[100, 200, 200, 240]))
        self.add("2.4", Sheet(*text, box=[100, 200, 260, 240]))
        found = self.read()["items"]
        self.assertEqual([(i["kind"], i["heading"], i["page"]) for i in found], [("figure", text[0], 1)])

    def test_the_check_for_a_company_computer_builds_readable_books(self):
        import pdf_check

        raw = pdf_check.sample(True)
        start = int(raw.rsplit(b"startxref\n", 1)[1].split()[0])
        self.assertTrue(raw[start:].startswith(b"xref"))
        for i, at in enumerate(raw[start:].split(b"\n")[3:13], 1):
            self.assertTrue(raw[int(at.split()[0]) :].startswith(b"%d 0 obj" % i))

    def test_text_without_a_position_is_reported(self):
        self.add("2.3", Sheet("1.1 개요 문장", "이 문서는 시험용 자료이다."))
        self.add("2.4", Sheet("1.1 개요 문장", "이 문서는 시험용 자료이다."))
        self.hidden = 1
        self.assertEqual(self.read()["unsure"], [1])

    def test_shapes_of_letters_are_no_strike(self):
        for text in ("으", "드", "4", "H", "T", "44", "스트"):
            width = 100 / sum(map(pdf.weight, text))
            stroke = [(0, int(width * pdf.weight(text[0]) * 0.96))]
            self.assertNotIn("~~", pdf.strike(text, stroke, 0, 100)[0])
        self.assertEqual(pdf.strike("상태 켜짐", [(0, 100)], 0, 100), ("~~상태 켜짐~~", True))
        # Where a line ends inside a number, a person has to look.
        self.assertFalse(pdf.strike("500600", [(0, 48)], 0, 100)[1])

    def test_the_tool_runs_without_a_shell_and_its_words_stay_out(self):
        file = self.add("2.2", Sheet("가"))
        self.assertEqual(self.real(sys.executable, ["-c", "print('쪽'*0 + 'ok')"], file).strip(), b"ok")
        with self.assertRaises(Problem) as caught:
            self.real(sys.executable, ["-c", "import sys; sys.exit('비밀 문구')"], file)
        self.assertNotIn("비밀", str(caught.exception))
        with self.assertRaisesRegex(Problem, "찾지 못했습니다"):
            self.real("no-such-tool", ["text"], file)
