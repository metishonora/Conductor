"""Portable SUT probes, with a separate real Windows handle test."""

import json
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import skipUnless
from unittest.mock import Mock, patch

from test_console import Workspace

from engine import agents, common, process, records, runner, win_job
from engine.common import Problem


def busy(code=32):
    exc = PermissionError("synthetic locked file")
    exc.winerror = code
    return exc


def command(script, *args):
    return [sys.executable, "-ISB", "-c", script, *args]


class WindowsChecks(Workspace):
    def test_arguments_and_stdin(self):
        args = ["", "공백 & % |", '{"예시":"\\n"}', "a\\b\\"]
        payload = "가나다\r\n둘째 줄\n" * 5000
        argv = command(
            "import json,sys; print(json.dumps(sys.argv[1:])); "
            "sys.stdout.flush(); sys.stdout.buffer.write(sys.stdin.buffer.read())",
            *args,
        )
        for exe, data in ((argv, payload), (win_job.gated(argv), "+" + payload)):
            raw = process.invoke(exe, self.root, data, 10, self.root / "stop", self.root / "log")
            received, output = raw.split(b"\n", 1)
            self.assertEqual(json.loads(received), args)
            self.assertEqual(output, payload.encode())
        self.assertNotIn(b"\r", process.ZSH_BRIDGE.read_bytes())

    def test_helper_denied_before_prompt(self):
        flag = self.root / "started"
        argv = command("from pathlib import Path; Path('started').touch()")
        for data in (b"", b"invalid"):
            result = subprocess.run(
                win_job.gated(argv),
                input=data,
                check=False,
                cwd=self.root,
                capture_output=True,
                timeout=8,
            )
            self.assertEqual(result.returncode, 125)
            self.assertFalse(flag.exists())
            self.assertFalse(result.stdout or result.stderr)

    def test_stop_one_wrapper_after_leader_exit(self):
        started = threading.Event()
        stop = self.root / "a.stop"
        child = "import time; print('ready', flush=True); time.sleep(12)"
        parent = command(
            "import subprocess,sys; "
            "subprocess.Popen(sys.argv[1:], stdout=sys.stdout, stderr=sys.stderr)",
            *command(child),
        )
        sibling = command("import time; time.sleep(1); print('ok')")
        with ThreadPoolExecutor(2) as pool:
            task = pool.submit(
                process.invoke,
                parent,
                self.root,
                "",
                8,
                stop,
                self.root / "a.log",
                on_line=lambda line: started.set(),
            )
            self.assertTrue(started.wait(5))
            other = pool.submit(
                process.invoke, sibling, self.root, "", 8, self.root / "b.stop", self.root / "b.log"
            )
            time.sleep(0.25)
            self.assertFalse(task.done())
            stop.touch()
            with self.assertRaisesRegex(Problem, "중지"):
                task.result(timeout=4)
            self.assertEqual(other.result(timeout=6).strip(), b"ok")
        self.assertIn("stopped", (self.root / "a.log").read_text())
        self.assertFalse((self.root / "b.log").exists())

    def test_job_denial_does_not_start_cli(self):
        script = "from pathlib import Path; Path('started').touch()"
        with (
            patch.object(process, "os") as system,
            patch.object(subprocess, "CREATE_NEW_PROCESS_GROUP", 0, create=True),
            patch.object(win_job, "Job", side_effect=OSError("synthetic policy")),
            self.assertRaisesRegex(process.InvocationError, "Job Object"),
        ):
            system.name = "nt"
            process.invoke(
                command(script), self.root, "private", 5, self.root / "stop", self.root / "log"
            )
        self.assertFalse((self.root / "started").exists())
        self.assertNotIn("private", (self.root / "log").read_text())

    def test_retry_only_file_move(self):
        for error in (5, 32, 33):
            op = Mock(side_effect=[busy(error), None])
            with patch.object(common.time, "sleep"):
                common.file_move(op, "a", "b")
            self.assertEqual(op.call_count, 2)
        for exc in (busy(123), FileExistsError(), OSError(), FileNotFoundError()):
            op = Mock(side_effect=exc)
            with self.assertRaises(type(exc)):
                common.file_move(op, "a", "b")
            self.assertEqual(op.call_count, 1)

    def exercise_publication(self, action):
        original = self.file.read_bytes()
        counter = 0
        rename = os.rename

        def move(src, dest):
            nonlocal counter
            if Path(src) == self.file:
                counter += 1
                if action == "locked" or counter == 1:
                    if action == "edited":
                        self.file.write_bytes(b"user edit")
                    raise busy()
            return rename(src, dest)

        def cli(root, settings, mode, run, *args):
            (run["_cwd"] / self.file.name).write_bytes(b"proposed")
            report = {
                "state": "done",
                "summary": "test",
                "remaining": "none",
                "attempts": "none",
                "verification": "unverified",
                "evidence": "synthetic",
            }
            return "offline-fixture", report, {"model": None, "effort": None}

        with (
            patch.object(os, "rename", side_effect=move),
            patch.object(agents, "call", side_effect=cli) as called,
        ):
            result = runner.run_one(self.root, "T01", simulation={"fix": "fixture"})
        self.assertEqual(called.call_count, 1)
        self.assertEqual(counter, 6 if action == "locked" else 2)
        self.assertEqual(result["state"], "done" if action == "transient" else "failed")
        actual = {"edited": b"user edit", "transient": b"proposed", "locked": original}
        self.assertEqual(self.file.read_bytes(), actual[action])
        if action != "transient":
            self.assertEqual(records.sessions(self.root), {})
            self.assertEqual(self.load()["runs"][-1]["draft"]["state"], "available")

    def test_transient_lock(self):
        self.exercise_publication("transient")

    def test_persistent_lock(self):
        self.exercise_publication("locked")

    def test_intervening_edit_during_retry(self):
        self.exercise_publication("edited")

    @skipUnless(os.name == "nt", "requires Windows file sharing")
    def test_native_windows_handles(self):
        original = self.file.read_bytes()
        with self.file.open("rb") as held:
            with self.assertRaises(PermissionError):
                os.replace(self.file, self.root / "denied.c")
            timer = threading.Timer(0.15, held.close)
            timer.start()
            try:
                common.atomic(self.file, "한글\n")
            finally:
                timer.join()
        self.assertNotEqual(self.file.read_bytes(), original)
        self.assertEqual(self.file.read_bytes(), "한글\n".encode())
        with self.file.open("rb"), self.assertRaises(PermissionError):
            common.atomic(self.file, "cannot replace")
        self.assertEqual(self.file.read_bytes(), "한글\n".encode())
        self.assertFalse(list(self.file.parent.glob(".pending-*")))
