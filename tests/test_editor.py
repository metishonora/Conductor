"""Which folder and file an editor is asked to open. No editor starts here."""

import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from engine import editor, records
from engine.common import Problem
from test_console import Workspace

NAME = "SignalRx/SignalRx.c"


def repository(folder, *names, text=None):
    for name in names:
        file = folder / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(text or b"int other;\n")
    for args in (["init", "-q"], ["add", "-A"]):
        subprocess.run(["git", *args], cwd=folder, check=True, stdout=subprocess.DEVNULL)


@unittest.skipUnless(shutil.which("git"), "Requires git for the synthetic repository")
class EditorTests(Workspace):
    def setUp(self):
        super().setUp()
        self.file = self.root / "work" / NAME
        self.repo = self.root.parent / "실제 저장소"
        self.repo.mkdir()

    def plan(self, line=7, repo="", name=NAME):
        return editor.plan(self.root, records.load(self.root)[0], name, line, str(repo))

    def test_without_history_the_work_folder_opens_and_says_what_to_set(self):
        folder, files, message = self.plan()
        self.assertEqual((folder, files), (self.root / "work", [f"{self.file}:7"]))
        self.assertIn("[editor] repo", message)

    def test_a_repository_around_the_module_is_the_workspace(self):
        repository(self.file.parent)
        self.assertEqual(self.plan()[0], self.file.parent)

    def test_the_configured_repository_opens_its_own_copy(self):
        repository(self.repo, "src/" + NAME, "old/Other/SignalRx.c", text=self.file.read_bytes())
        folder, files, _ = self.plan(repo=self.repo)
        self.assertEqual((folder, files), (self.repo, [f"{self.repo / 'src' / NAME}:7"]))

    def test_a_changed_copy_opens_beside_the_original(self):
        repository(self.repo, "src/" + NAME)
        _, files, message = self.plan(repo=self.repo)
        self.assertEqual(files, [f"{self.repo / 'src' / NAME}:1", f"{self.file}:7"])
        self.assertIn("달라요", message)

    def test_an_ambiguous_original_is_not_guessed(self):
        repository(self.repo, "a/" + NAME, "b/" + NAME)
        self.assertEqual(self.plan(repo=self.repo)[1], [f"{self.file}:7"])

    def test_only_registered_files_and_real_lines(self):
        for name in ("../config.toml", "SignalRx/none.c", "/etc/passwd", None):
            with self.assertRaises(Problem):
                self.plan(name=name)
        for line in (0, -1, True, "7", 10**9):
            with self.assertRaises(Problem):
                self.plan(line=line)

    def test_a_shell_wrapper_is_refused(self):
        wrapper = self.root / "code.cmd"
        wrapper.write_text("")
        for app in (str(wrapper), "code"):
            with self.assertRaises(Problem):
                editor.find(app)
        self.assertEqual(editor.find(sys.executable), sys.executable)

    def test_a_click_reaches_the_program_as_separate_arguments(self):
        with patch.object(editor, "find", return_value="/x/code"), patch.object(
            editor.subprocess, "Popen"
        ) as start:
            self.desk.show({"file": NAME, "line": 7})
        self.assertEqual(
            start.call_args[0][0],
            ["/x/code", str(self.root / "work"), "--goto", f"{self.file}:7"],
        )
        self.assertNotIn("shell", start.call_args[1])


if __name__ == "__main__":
    unittest.main()
