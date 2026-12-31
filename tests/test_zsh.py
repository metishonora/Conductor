"""Zsh 5.9, temporary dotfiles and synthetic binaries only. No model requests."""

import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from test_workflow import cli

from engine import launch, process, records, runner
from engine.common import BASE, Problem, atomic, read_text
from engine.desk import Desk

ZSH = shutil.which("zsh")
NODE = shutil.which("node")
# The noise and attempted read must never reach the application or consume its prompt.
RC = r"""
[[ -o interactive && "$CD_TEST_ENV" == loaded ]] || exit 41
print 'SYNTHETIC_PRIVATE_BANNER'
print -ru2 'SYNTHETIC_PRIVATE_STDERR'
read -r ignored && exit 42
cd /
function cd_fixture() {
  local tool="$1"
  shift
  [[ "$1" == --wrapper-option ]] || return 43
  shift
  if [[ " $* " == *' --help '* ]]; then
    print 'SYNTHETIC_HELP_PRIVATE'
    print '  -m, --model <MODEL>'
    case "$tool" in
      codex)
        print '  -c, --config <key=value>'
        print '      --json'
        print '      --skip-git-repo-check'
        print '      --output-schema <PATH>'
        print '      --sandbox <MODE>'
        print '      --ephemeral'
        print '  Explanation: --effort not supported'
        ;;
      claude)
        print '  -p, --print'
        print '  --disallowedTools, --disallowed-tools <tools...>'
        print -l -- --output-format --tools --strict-mcp-config --model --effort --json-schema
        print -l -- --permission-mode --resume --no-session-persistence --disable-slash-commands
        ;;
      agy)
        print '  --input-format  string    Input format (stream-json)'
        print -l -- --output-format --mode --effort --disable-slash-commands --conversation --json-schema
        ;;
    esac
    return 0
  fi
  print -r -- "$tool $*" >> "$CD_TEST_DIR/invoked"
  if [[ -n "$CD_TEST_HOLD" ]]; then
    print -r -- started > "$CD_TEST_DIR/${PWD:t}.started"
    while [[ ! -e "$CD_TEST_DIR/${PWD:t}.release" ]]; do
      sleep 0.05
    done
  fi
  command "$CD_TEST_NODE" "$CD_TEST_FIXTURE" "$@"
}
codex_via_shell() {
  [[ $1 == --no-daemon ]] || return 44
  shift
  cd_fixture codex --wrapper-option "$@"
}
alias codex='codex_via_shell --no-daemon'
alias claude='cd_fixture claude --wrapper-option'
agy() { cd_fixture agy --wrapper-option "$@"; }
"""


# Zsh -i can run title hooks before top-level commands, long after .zshrc.
# Neither their unbroken control sequences nor their fake help is CLI output.
HOOKS = r"""
preexec() { print -rn -- $'\e]0;SYNTHETIC_TITLE\a'; }
_cd_test_hook() { print -rn -- 'SYNTHETIC_PREFIX'; }
preexec_functions=(_cd_test_hook)
TRAPEXIT() { print -r -- $'SYNTHETIC_SUFFIX\n  --output-schema <FILE>'; }
"""


class Options(unittest.TestCase):
    def test_windows_cleanup_retries_only_removal(self):
        busy = PermissionError("private")
        busy.winerror = 32
        with patch.object(launch.tempfile, "TemporaryDirectory") as make:
            folder = make.return_value
            folder.cleanup.side_effect = [busy, None]
            with launch.scratch("test-") as path:
                self.assertEqual(path, folder.name)
            self.assertEqual(folder.cleanup.call_count, 2)
            folder.cleanup.side_effect = OSError("private")
            with self.assertRaisesRegex(Problem, "original"), launch.scratch("test-"):
                raise Problem("original")

    def test_only_one_complete_response_is_accepted(self):
        key = "a" * 32
        begin = f"conductor:{key}:begin".encode()
        end = f"conductor:{key}:end".encode()
        payload = b'\xef\xbb\xbf{"x":"conductor:end"}\r\nSYNTHETIC_INSIDE'
        response = begin + payload + end
        self.assertEqual(process.bridge_payload(b"\xffSYNTHETIC" + response + b"\x1b[0m", key), payload)
        for raw, code in (
            (b"", "NO_OUTPUT"),
            (end, "FRAME_START"),
            (begin, "FRAME_END"),
            (end + begin, "FRAME_ORDER"),
            (response + end, "FRAME_ORDER"),
            (response * 2, "FRAME_ORDER"),
            (begin + response, "FRAME_ORDER"),
            (response.replace(key.encode(), b"b" * 32), "FRAME_START"),
        ):
            with self.subTest(code=code):
                with self.assertRaisesRegex(launch.ShellCheckError, "^" + code) as error:
                    process.bridge_payload(raw, key)
                self.assertNotIn("SYNTHETIC", str(error.exception))

    def test_check_accepts_translated_windows_newlines(self):
        sample = 'conductor:check\n\n{"text":"a b"}\n한글\n입력 확인\nconductor:end\n'
        for newline in ("\r\n", "\r\r\n"):
            raw = sample.replace("\n", newline).encode("utf-8-sig")
            with patch.object(launch, "invoke", return_value=raw):
                launch.check_shell("zsh")

    def test_d0_faults_are_distinct_and_redacted(self):
        ok = 'conductor:check\n\n{"text":"a b"}\n한글\n입력 확인\nconductor:end\n'
        cases = {
            "NO_OUTPUT": "",
            "OUTPUT_HEAD": "SYNTHETIC\n" + ok,
            "OUTPUT_TAIL": ok + "SYNTHETIC",
            "ARGV": ok.replace("\n\n", "\n"),
            "EMPTY": ok.replace("\n\n", "\nSYNTHETIC\n"),
            "JSON": ok.replace('"', ""),
            "UTF8": ok.replace("한글", "??"),
            "STDIN": ok.replace("입력 확인", "SYNTHETIC"),
        }
        for code, raw in cases.items():
            with self.subTest(code=code), patch.object(launch, "_probe", return_value=raw):
                with self.assertRaisesRegex(launch.ShellCheckError, "^" + code + " ·") as error:
                    launch.check_shell("zsh")
                self.assertNotIn("SYNTHETIC", str(error.exception))
        for reason in ("start", "timeout"):
            exc = process.InvocationError("SYNTHETIC", reason)
            with patch.object(launch, "_probe", side_effect=exc):
                with self.assertRaisesRegex(launch.ShellCheckError, "^" + reason.upper()) as error:
                    launch.check_shell("zsh")
                self.assertNotIn("SYNTHETIC", str(error.exception))

    def test_windows_only_encodes_bridge_arguments(self):
        direct = ["claude.exe", "-p", "--tools", "", "--json-schema", '{"text":"한글"}']
        bridge = launch.command("zsh.exe", "claude") + direct[1:]
        with patch.object(process, "os") as host:
            host.name = "nt"
            self.assertEqual(process.native_argv(direct), direct)
            wrapped = process.native_argv(bridge)
            self.assertEqual(wrapped[:6], bridge[:6])
            self.assertEqual(wrapped[6:8], ["--encoded", "5"])
            self.assertEqual(wrapped[10], "x")
            for token in wrapped[8:]:
                self.assertRegex(token, r"^x[a-zA-Z0-9_.%~-]*$")
            with self.assertRaises(Problem):
                process.native_argv(bridge + ["bad\0value"])
            host.name = "posix"
            self.assertEqual(process.native_argv(bridge), bridge)

    def test_no_silent_loss_of_effort_or_review_protection(self):
        self.assertEqual(
            launch.codex_options({"--effort", "--no-read-memories", "--web-search"}, "high", True),
            ["--effort", "high", "--no-read-memories", "--web-search", "disabled"],
        )
        self.assertEqual(
            launch.codex_options({"--config", "--web-search"}, "low", True),
            [
                "--config",
                'model_reasoning_effort="low"',
                "--config",
                "memories.use_memories=false",
                "--web-search",
                "disabled",
            ],
        )
        with self.assertRaises(Problem):
            launch.codex_options(set(), "medium")
        with self.assertRaises(Problem):
            launch.codex_options({"--effort"}, "medium", True)
        with self.assertRaisesRegex(Problem, "--ephemeral"):
            launch.verify_options(
                "codex",
                {
                    "--json",
                    "--config",
                    "--model",
                    "--sandbox",
                    "--skip-git-repo-check",
                    "--output-schema",
                },
                review=True,
            )

    def test_reject_explicit_non_zsh_paths_without_search(self):
        for path in (sys.executable, "zsh", "/missing/zsh", "zsh.cmd", "../zsh", True):
            with self.assertRaises(Problem):
                launch.find_zsh(path)

    def test_only_fixed_commands(self):
        with self.assertRaises(Problem):
            launch.command("zsh", "codex; echo test")

    def test_resume_flags_are_separate_and_schema_can_be_disabled(self):
        flags = {"--json", "--model", "--skip-git-repo-check", "--config"}
        launch.verify_options("codex", flags, resume=True, schema=False)
        with self.assertRaisesRegex(Problem, "--output-schema"):
            launch.verify_options("codex", flags, resume=True)
        with self.assertRaisesRegex(Problem, "--sandbox"):
            launch.verify_options("codex", flags, schema=False)


@unittest.skipUnless(ZSH, "Zsh required for isolated wrapper tests")
class Shell(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="conductor-zsh-")
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve() / "별칭 시험"
        self.root = self.home / "작업 공간"
        self.config = self.root / "config.toml"
        self.rc = self.home / ".zshrc"
        self.trace = self.home / "invoked"
        atomic(self.home / ".zshenv", "export CD_TEST_ENV=loaded\n")
        atomic(self.rc, RC)
        env = patch.dict(
            os.environ,
            {
                "HOME": self.home.as_posix(),
                "ZDOTDIR": self.home.as_posix(),
                "SHELL": ZSH,
                "CD_TEST_DIR": self.home.as_posix(),
                "CD_TEST_NODE": Path(NODE or "node").as_posix(),
                "CD_TEST_FIXTURE": (BASE / "tests/fixture.mjs").as_posix(),
                "CD_TEST_HOLD": "",
                "CONDUCTOR_TEST_CODEX": "config",
            },
        )
        env.start()
        self.addCleanup(env.stop)
        cli(self.root, "init", "Trial", "--sample", "--zsh")
        cfg = read_text(self.config)
        self.assertIn("launcher = 'zsh'", cfg)
        self.assertIn("approved = false", cfg)
        for model in ("codex", "claude"):
            cfg = cfg.replace('id = ""', f'id = "fixture-{model}"', 1)
        self.cfg = cfg.replace("efforts = []", 'efforts = ["low","medium","high"]').replace(
            "approved = false", "approved = true"
        )
        atomic(self.config, self.cfg)

    def doctor(self, *args, code=0):
        p = subprocess.run(
            [sys.executable, "-BS", str(BASE / "conductor.py"), *args, "doctor"],
            cwd=self.home,
            capture_output=True,
            timeout=25,
            check=False,
        )
        output = (p.stdout + p.stderr).decode("utf-8")
        self.assertEqual(p.returncode, code, output)
        for secret in (
            "SYNTHETIC",
            "fixture-",
            "cd_fixture",
            str(self.home),
            self.home.as_posix(),
            "Traceback",
        ):
            self.assertNotIn(secret, output)
        return output

    def test_standalone_and_configured_doctor_do_not_start_tasks(self):
        before = {f: f.read_bytes() for f in self.root.rglob("*") if f.is_file()}
        for args in [(), ("-w", str(self.root))]:
            out = self.doctor(*args)
            for expected in (
                "D0 O",
                "D1 O",
                "D2 O",
                "D3 O",
                "D4 O",
                "alias",
                "function",
                "effort config",
                "DOCTOR OK",
            ):
                self.assertIn(expected, out)
            self.assertEqual("D5 O" in out, bool(args))
        self.assertFalse((self.home / "workspace").exists())
        self.assertFalse(self.trace.exists())
        self.assertEqual(before, {f: f.read_bytes() for f in self.root.rglob("*") if f.is_file()})

    def test_terminal_hooks_are_outside_diagnosis_and_help(self):
        atomic(self.rc, RC + HOOKS + "TRAPDEBUG() { print -rn -- SYNTHETIC_DEBUG; }\n")
        out = self.doctor()
        for code in range(5):
            self.assertIn(f"D{code} O", out)
        self.assertIn("DOCTOR OK", out)
        self.assertFalse(self.trace.exists())
        # An option printed by the shell at exit must not satisfy a required flag.
        atomic(self.rc, RC.replace("--output-schema", "--absent") + HOOKS)
        self.assertIn("D1 X", self.doctor(code=1))

    def test_exec_wrapper_bytes_and_nonzero_exit_survive_hooks(self):
        atomic(
            self.rc,
            HOOKS
            + r"""
alias codex='exec cat'
agy() { print -rn -- SYNTHETIC_INCOMPLETE; exit 47; }
""",
        )

        def call(driver):
            return process.invoke(
                launch.command(ZSH, driver),
                self.home,
                "한글 no newline",
                5,
                self.home / "stop",
                self.home / "failure.log",
            )

        self.assertEqual(call("codex"), "한글 no newline".encode())
        with self.assertRaises(process.InvocationError) as error:
            call("antigravity")
        self.assertEqual(error.exception.returncode, 47)
        self.assertNotIn("SYNTHETIC", str(error.exception))
        self.assertNotIn("SYNTHETIC", read_text(self.home / "failure.log"))

    @unittest.skipUnless(NODE, "Node required for the synthetic agent")
    def test_encoded_worker_preserves_payload_and_rejects_noise_inside_it(self):
        atomic(self.rc, RC + HOOKS)
        with patch.object(process, "native_argv", process.encode_bridge_args):
            self.run_and_resume("sol")
            # Text emitted inside the wrapper still invalidates its JSON stream.
            atomic(
                self.rc,
                RC.replace(
                    'command "$CD_TEST_NODE"', 'print SYNTHETIC_INVALID\n  command "$CD_TEST_NODE"'
                )
                + HOOKS,
            )
            job = runner.run_one(self.root, "T02", live=True)
            self.assertEqual(job["state"], "failed")
            self.assertNotIn("SYNTHETIC", job["error"])
            self.assertEqual(len(records.sessions(self.root)), 1)

    def test_absent_wrapper_does_not_fall_back_to_executable(self):
        # Put a synthetic standalone CLI first on PATH. It must never be called.
        fallback = self.home / "codex"
        atomic(fallback, '#!/bin/sh\necho fallback > "$CD_TEST_DIR/invoked"\n')
        fallback.chmod(0o700)
        atomic(self.rc, RC.replace("alias codex=", "alias other="))
        with patch.dict(os.environ, PATH=str(self.home) + os.pathsep + os.environ["PATH"]):
            self.assertIn("D1 X", self.doctor(code=1))
            job = runner.run_one(self.root, "T01", live=True)
            self.assertEqual(job["state"], "failed")
            self.assertIn("별칭", job["error"])
        self.assertFalse(self.trace.exists())
        self.assertFalse(records.sessions(self.root))

    def test_approved_and_live_gates_precede_any_startup(self):
        atomic(self.rc, 'print -r -- bad > "$CD_TEST_DIR/invoked"\n')
        with self.assertRaises(Problem):
            runner.run_one(self.root, "T01", live=False)
        atomic(self.config, self.cfg.replace("approved = true", "approved = false"))
        with self.assertRaises(Problem):
            runner.run_one(self.root, "T01", live=True)
        self.doctor("--live", code=2)
        self.assertFalse(self.trace.exists())

    def test_optional_agy_only_blocks_when_enabled(self):
        atomic(self.rc, RC.replace("agy()", "other()"))
        self.assertIn("D4 선택", self.doctor())
        atomic(
            self.config,
            self.cfg.replace("antigravity_verified = false", "antigravity_verified = true"),
        )
        self.assertIn("D4 X", self.doctor("-w", str(self.root), code=1))
        self.assertFalse(self.trace.exists())

    def test_schema_option_and_unsupported_flag(self):
        atomic(self.rc, RC.replace("--output-schema", "--unsupported"))
        self.assertIn("--output-schema", self.doctor(code=1))
        job = runner.run_one(self.root, "T01", live=True)
        self.assertEqual(job["state"], "failed")
        self.assertIn("--output-schema", job["error"])
        atomic(self.config, self.cfg.replace("output_schema = true", "output_schema = false"))
        self.assertIn("D5 O", self.doctor("-w", str(self.root)))
        self.assertFalse(self.trace.exists())

    def test_help_on_stderr_and_colored_flags(self):
        atomic(
            self.rc,
            RC.replace(
                "print '  -m, --model <MODEL>'", r"print -ru2 -- $'\e[32m  -m, --model <MODEL>\e[0m'"
            ),
        )
        self.assertIn("DOCTOR OK", self.doctor())

    def test_d0_profile_short_circuit_and_empty_exit(self):
        atomic(self.rc, "exit 0\n")
        self.assertIn("D0 X · NO_OUTPUT", self.doctor(code=1))
        atomic(self.home / ".zshenv", "print SYNTHETIC >&2\nreturn 1\n")
        out = self.doctor(code=1)
        self.assertIn("D0 X · ZSHENV", out)
        self.assertNotIn("D1 ", out)
        self.assertFalse(self.trace.exists())

    def test_d0_uses_actual_argument_expansion_despite_ksh_arrays(self):
        atomic(self.rc, RC + "setopt ksharrays\n")
        self.assertIn("DOCTOR OK", self.doctor())
        with patch.object(process, "native_argv", process.encode_bridge_args):
            launch.check_shell(ZSH)
            self.assertEqual(launch.inspect_cli(ZSH, "codex")[0], "alias")

    def test_windows_argument_roundtrip_and_unmodified_stdin(self):
        atomic(
            self.rc,
            r"""codex() {
  builtin printf '%s\0' "$@"
  cat
}
""",
        )
        args = [
            "",
            '{"name":"한글 공백 & 😀","a":[1,2]}',
            "100%20%00",
            r"\x41\c",
            "x\n\n",
            '"',
            "C:\\한글 폴더\\file\\",
            "$(touch SHOULD_NOT_EXIST)",
            "Edit(/work/**)",
            "~user",
            "-",
        ]
        cmd = process.encode_bridge_args(launch.command(ZSH, "codex") + args)
        payload = b"same stdin\n"
        p = subprocess.run(
            cmd, check=False, cwd=self.home, input=payload, capture_output=True, timeout=8
        )
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stdout, b"".join(x.encode() + b"\0" for x in args) + payload)
        self.assertFalse((self.home / "SHOULD_NOT_EXIST").exists())

    def test_malformed_windows_tokens_stop_before_profile(self):
        atomic(self.rc, 'print -r bad > "$CD_TEST_DIR/invoked"\n')
        prefix = launch.command(ZSH, "codex", "check") + ["--encoded"]
        for bad in [["2", "x"], ["1", "x%2"], ["1", "x%00"], ["1", "x\\c"], ["1", "x%QQ"]]:
            with self.subTest(bad=bad):
                p = subprocess.run(
                    prefix + bad, check=False, cwd=self.home, input=b"", capture_output=True, timeout=8
                )
                self.assertEqual(p.returncode, 117)
        self.assertFalse(self.trace.exists())

    def test_startup_failure_blocks_even_an_existing_alias(self):
        atomic(self.rc, RC + "return 1\n")
        self.assertIn("D0 X · ZSHRC", self.doctor(code=1))
        self.assertEqual(runner.run_one(self.root, "T01", live=True)["state"], "failed")
        self.assertFalse(self.trace.exists())

    def test_relative_dot_directory_is_rejected(self):
        with patch.dict(os.environ, ZDOTDIR="."):
            self.assertIn("D0 X · HOME", self.doctor(code=1))

    def test_config_roles_and_unapproved_status(self):
        atomic(self.config, self.cfg.replace("approved = true", "approved = false"))
        self.assertIn("실행 잠김", self.doctor("-w", str(self.root)))
        atomic(self.config, self.cfg.replace('effort = "low"', 'effort = "bad"'))
        self.assertIn("D5 X", self.doctor("-w", str(self.root), code=1))
        self.assertFalse(self.trace.exists())

    def test_bound_help_timeout_no_request(self):
        atomic(self.rc, RC.replace("print 'SYNTHETIC_HELP_PRIVATE'", "sleep 8"))
        atomic(self.config, self.cfg.replace("timeout_seconds = 1200", "timeout_seconds = 1"))
        start = time.monotonic()
        row = runner.run_one(self.root, "T01", live=True)
        self.assertLess(time.monotonic() - start, 6)
        self.assertEqual(row["state"], "failed")
        self.assertIn("시간", row["error"])
        self.assertFalse(self.trace.exists())

    def test_bad_config_or_dotfile_does_not_leak(self):
        atomic(self.config, "SYNTHETIC = 'do not print'")
        self.assertIn("D5 X", self.doctor("-w", str(self.root), code=1))
        atomic(self.rc, "print SYNTHETIC >&2\nexit 81\n")
        self.assertIn("D0 X · EXIT · Zsh가 코드 81", self.doctor(code=1))

    def test_argv_are_not_reparsed_and_profile_cannot_consume_input(self):
        atomic(
            self.rc,
            RC
            + """
unalias codex
codex() { print -rl -- "$@"; cat; }
""",
        )
        args = ['{"k":"한글 & spaces"}', "", "$(touch SHOULD_NOT_EXIST)", "; echo NO", "*", "'x'"]
        argv = launch.command(ZSH, "codex") + args
        p = subprocess.run(
            argv, cwd=self.home, input=b'{"test":true}\n', capture_output=True, timeout=8, check=False
        )
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stdout.decode().splitlines(), [*args, '{"test":true}'])
        self.assertFalse((self.home / "SHOULD_NOT_EXIST").exists())

    @unittest.skipUnless(NODE, "Node required for the synthetic agent")
    def test_parallel_workers_config_overrides_independent_review_and_reverse_resume(self):
        self.assertTrue(all(x["state"] == "done" for x in runner.run(self.root, "F01", live=True)))
        before = records.sessions(self.root)
        self.assertEqual(len(before), 2)
        for key in ("T02", "T01"):
            result = runner.run_one(self.root, key, live=True, redo=True, overrides={"effort": "low"})
            self.assertEqual(result["state"], "done", result)
        rows = records.load(self.root)[0]["runs"]
        self.assertEqual(len(rows), 6)
        for module in ("SignalRx", "LightCtrl"):
            self.assertEqual(
                [r["role"] for r in rows if r["module"] == module],
                ["implementation", "review", "implementation"],
            )
        self.assertEqual([r["task"] for r in rows[-2:]], ["T02", "T01"])
        self.assertEqual([r["resumed"] for r in rows], [False, False, False, False, True, True])
        self.assertEqual(
            {k: v["id"] for k, v in before.items()},
            {k: v["id"] for k, v in records.sessions(self.root).items()},
        )
        trace = read_text(self.trace)
        self.assertEqual(trace.count('model_reasoning_effort="low"'), 2)
        self.assertEqual(trace.count("memories.use_memories=false"), 2)
        self.assertNotIn("--last", trace)
        self.assertFalse((self.root / "logs").exists())

    @unittest.skipUnless(NODE, "Node required for the synthetic agent")
    def test_interactive_coordinator_requires_edit_guard(self):
        atomic(self.rc, RC.replace("--disallowedTools,", "--unknown,"))
        out = cli(self.root, "--live", "coordinator", expect=2)
        self.assertIn("--disallowedTools", out)
        self.assertFalse(self.trace.exists())
        atomic(self.rc, RC)
        cli(self.root, "--live", "coordinator")
        self.assertIn("--disallowedTools Edit(/work/**)", read_text(self.trace))

    @unittest.skipUnless(NODE, "Node required for the synthetic agent")
    def test_two_module_live_proposal(self):
        desk = Desk(self.root, live=True)
        desk.action(
            {
                "action": "chat",
                "tasks": [],
                "nonce": "l2-01",
                "stamps": {},
                "text": "SignalRx와 LightCtrl 경계값 점검 작업을 모듈별로 등록해줘. 구현 담당은 Codex로 지정해줘.",
            }
        )
        self.assertTrue(desk.talk())
        state = desk.state()
        msg = state["messages"][-1]
        self.assertEqual(msg["state"], "done", msg)
        tasks = msg["proposal"]["plan"]["tasks"]
        self.assertEqual([t["files"] for t in tasks], [["SignalRx.c"], ["LightCtrl.c"]])
        self.assertFalse(state["jobs"])

    @unittest.skipUnless(NODE, "Node required for the synthetic agent")
    def test_coordinator_empty_tools_and_claude_resume(self):
        desk = Desk(self.root, live=True)
        task = desk.state()["tasks"][0]
        desk.action(
            {
                "action": "chat",
                "tasks": ["T01"],
                "nonce": "cli-01",
                "stamps": {"T01": task["stamp"]},
                "text": "점검 작업 등록",
            }
        )
        desk.talk()
        response = desk.state()["messages"][-1]
        self.assertEqual(response["state"], "done", response)
        self.assertEqual(response["proposal"]["action"], "plan")
        self.run_and_resume("sonnet")

    @unittest.skipUnless(NODE, "Node required for the synthetic agent")
    def test_agy_function_stream_and_explicit_conversation(self):
        cfg = self.cfg.replace("antigravity_verified = false", "antigravity_verified = true")
        atomic(
            self.config,
            cfg
            + '\n[models.hydrogen]\ndriver="antigravity"\nid="fixture-antigravity"\nefforts=["high"]\n',
        )
        self.run_and_resume("hydrogen")
        self.assertIn("--conversation", read_text(self.trace))

    def run_and_resume(self, model):
        options = {"model": model, "effort": "high"}
        for redo in (False, True):
            job = runner.run_one(self.root, "T01", options, live=True, redo=redo)
            self.assertEqual(job["state"], "done", job)
            self.assertEqual(records.load(self.root)[0]["runs"][-1]["resumed"], redo)
        review = runner.review(self.root, files=["SignalRx/SignalRx.c"], overrides=options, live=True)
        self.assertEqual(review["state"], "done", review)

    @unittest.skipUnless(NODE, "Node required for the synthetic agent")
    def test_cancel_one_zsh_worker_while_the_other_finishes(self):
        with patch.dict(os.environ, CD_TEST_HOLD="yes"), ThreadPoolExecutor(2) as pool:
            a, b = [pool.submit(runner.run_one, self.root, tid, live=True) for tid in ("T01", "T02")]
            try:
                until = time.monotonic() + 8
                while time.monotonic() < until and len(list(self.home.glob("*.started"))) < 2:
                    time.sleep(0.04)
                self.assertEqual(len(list(self.home.glob("*.started"))), 2)
                with records.transaction(self.root) as (board, _):
                    rid = next(r["id"] for r in runner.active(board) if r["task"] == "T01")
                self.assertEqual(runner.stop(self.root, rid)["state"], "stopped")
                self.assertFalse(b.done())
            finally:
                for module in ("LightCtrl", "SignalRx"):
                    (self.home / (module + ".release")).touch()
            self.assertEqual(a.result(timeout=5)["state"], "stopped")
            self.assertEqual(b.result(timeout=5)["state"], "done")
        self.assertEqual(len(records.sessions(self.root)), 1)
