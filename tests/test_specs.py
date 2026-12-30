"""Comparing specifications needs no model. The coordinator and threads receive exact wording."""

import json
import sys

from engine import agents, coordinator, records, runner, specs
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

    def test_the_configured_tool_reads_a_pdf_without_a_shell(self):
        file = self.folder / "Light 2.2.pdf"
        file.write_bytes("쪽 하나\f쪽 둘".encode())
        read = "import sys; sys.stdout.buffer.write(open(sys.argv[1],'rb').read())"
        command = [sys.executable, "-c", read, "{pdf}"]
        self.assertEqual(specs.text(self.root, file, command), "쪽 하나\f쪽 둘")
        file.touch()
        secret = [sys.executable, "-c", "import sys; sys.exit('비밀 문구')", "{pdf}"]
        with self.assertRaises(Problem) as caught:
            specs.text(self.root, file, secret)
        self.assertNotIn("비밀", str(caught.exception))
        with self.assertRaisesRegex(Problem, "찾지 못했습니다"):
            specs.text(self.root, file, ["no-such-tool", "{pdf}"])
