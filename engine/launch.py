"""Launch an explicitly selected Zsh wrapper. Never fall back to the bare CLI."""

from __future__ import annotations

import os
import re
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from .common import Problem, require
from .process import ZSH_BRIDGE, InvocationError, ShellCheckError, invoke

NAMES = {"codex": "codex", "claude": "claude", "antigravity": "agy"}
HELP_TIMEOUT = 12


def find_zsh(configured=""):
    """Ignore relative PATH entries and shell wrappers, including Windows PATHEXT shims."""
    require(isinstance(configured, str), "cli.zsh에는 Zsh 실행 파일의 절대 경로를 지정하세요.")
    binary = "zsh.exe" if os.name == "nt" else "zsh"
    if configured:
        candidates = [Path(configured)]
    else:
        candidates = [Path(os.environ.get("SHELL", ""))]
        candidates.extend(Path(folder.strip('"')) / binary for folder in os.get_exec_path() if folder)
        if os.name == "nt":
            candidates.extend(
                Path(os.environ[key]) / "Git/usr/bin/zsh.exe"
                for key in ("ProgramFiles", "ProgramW6432")
                if key in os.environ
            )
        else:
            candidates.extend([Path("/bin/zsh"), Path("/usr/bin/zsh")])
    for path in candidates:
        if (
            path.name.lower() == binary
            and path.is_absolute()
            and path.is_file()
            and os.access(path, os.X_OK)
            and (configured or path.parent.resolve() != Path.cwd().resolve())
        ):
            return str(path)
    raise Problem("Zsh를 찾지 못했습니다. 평소 쓰는 Zsh에서 실행하거나 cli.zsh를 확인하세요.")


def command(shell, driver, operation="run"):
    require(driver in NAMES, "지원하지 않는 CLI입니다.")
    require(operation in ("check", "help", "run"), "실행 방식을 확인하세요.")
    require(ZSH_BRIDGE.is_file(), "Zsh 연결 스크립트가 없습니다. Git 작업 트리를 확인하세요.")
    return [shell, "-fi", "+m", ZSH_BRIDGE.as_posix(), operation, NAMES[driver]]


@contextmanager
def scratch(prefix):
    # A Windows child may briefly retain its cwd. Retry removal only, never the CLI.
    folder = tempfile.TemporaryDirectory(prefix=prefix)
    completed = False
    try:
        yield folder.name
        completed = True
    finally:
        delays = (0, 0.05, 0.15, 0.3)
        for delay in delays:
            if delay:
                time.sleep(delay)
            try:
                folder.cleanup()
                break
            except OSError as exc:
                if getattr(exc, "winerror", None) not in (5, 32, 145) or delay == delays[-1]:
                    if completed:
                        raise
                    break  # Preserve the original invocation failure.


def _probe(argv, stdin="", marker=None, timeout=HELP_TIMEOUT):
    # Neither help output nor startup messages are a shareable diagnostic.
    with scratch("conductor-doctor-") as tmp:
        folder = Path(tmp)
        raw = invoke(
            argv,
            folder,
            stdin,
            min(timeout, HELP_TIMEOUT),
            marker or folder / "stop",
            folder / "probe.log",
        )
        # A native and a POSIX text layer can both translate newlines.
        return re.sub(r"\r+\n", "\n", raw.decode("utf-8-sig", errors="replace"))


def check_shell(shell):
    # Separate the empty --tools value, JSON quotes, Unicode and stdin.
    args = ["", '{"text":"a b"}', "한글"]
    stdin = "입력 확인"
    if not ZSH_BRIDGE.is_file():
        raise ShellCheckError("BRIDGE · Git에서 engine/zsh_bridge.zsh 파일을 확인하세요.")
    try:
        raw = _probe(command(shell, "codex", "check") + args, stdin + "\n")
    except InvocationError as exc:
        if exc.reason == "timeout":
            raise ShellCheckError(
                f"TIMEOUT · Zsh 초기화와 입출력이 {HELP_TIMEOUT}초를 넘었습니다."
            ) from None
        if exc.reason == "start":
            raise ShellCheckError("START · Zsh 실행 파일과 실행 권한을 확인하세요.") from None
        advice = {
            116: "STDIN · Zsh에서 표준 입력 한 줄을 읽지 못했습니다.",
            117: "ARGV · Windows에서 전달한 인수의 개수나 형식이 달라졌습니다.",
            118: "ZSHENV · .zshenv가 실패 상태로 끝났습니다. 마지막 명령을 확인하세요.",
            119: "ZSHRC · .zshrc가 실패 상태로 끝났습니다. 마지막 명령을 확인하세요.",
            120: "HOME · ZDOTDIR 또는 HOME에 절대 경로가 필요합니다.",
            121: "CWD · 초기화 후 원래 작업 폴더로 돌아갈 수 없습니다.",
        }
        raise ShellCheckError(
            advice.get(exc.returncode, f"EXIT · Zsh가 코드 {exc.returncode}로 종료됐습니다.")
        ) from None
    if not raw:
        raise ShellCheckError("NO_OUTPUT · Zsh가 점검 결과를 출력하지 않았습니다.")
    if not raw.startswith("conductor:check\n"):
        raise ShellCheckError("OUTPUT_HEAD · 진단 구간의 첫 줄이 예상과 다릅니다.")
    if not raw.endswith("\nconductor:end\n"):
        raise ShellCheckError("OUTPUT_TAIL · 진단 구간의 마지막 줄이 예상과 다릅니다.")
    fields = raw.split("\n")[1:-2]
    if len(fields) != 4:
        raise ShellCheckError("ARGV · Zsh에서 받은 인수나 출력 줄 수가 다릅니다.")
    for value, expected, hint in zip(
        fields,
        [*args, stdin],
        (
            "EMPTY · 빈 인수가 유지되지 않았습니다.",
            "JSON · JSON 따옴표나 공백이 달라졌습니다.",
            "UTF8 · 한글 인수가 달라졌습니다.",
            "STDIN · 표준 입력의 한글 또는 줄바꿈이 달라졌습니다.",
        ),
    ):
        if value != expected:
            raise ShellCheckError(hint)


def inspect_cli(shell, driver, resume=False, *, marker=None, timeout=HELP_TIMEOUT):
    args = ["exec"] if driver == "codex" else []
    if resume:
        args.append("resume")
    raw = _probe(command(shell, driver, "help") + args + ["--help"], marker=marker, timeout=timeout)
    kind, _, body = raw.partition("\n")
    require(kind in ("conductor:alias", "conductor:function"), "Zsh 시작 출력이나 래퍼를 확인하세요.")
    # Only option declarations count. Descriptions can mention unsupported flags.
    body = re.sub(r"\x1b\[[0-9;]*m", "", body)
    flags = set()
    for line in body.splitlines():
        match = re.match(r"^\s*(-[a-zA-Z]\b[,\s]*)?(--[a-zA-Z][\w-]*)?(?=[,\s=]|$)", line)
        if match:
            if match[1]:
                flags.add(match[1][:2])
            if match[2]:
                flags.add(match[2])
    if re.search(r"\bstream-json\b", body):
        flags.add("stream-json")
    return kind.split(":")[1], flags


def codex_options(flags, effort, review=False):
    """Select each option independently. -c values are per invocation, never saved."""
    options = []

    def add(flag, args, setting):
        if flags is None or flag in flags:
            options.extend([flag, *args])
        else:
            require("-c" in flags or "--config" in flags, f"Codex에 {flag} 또는 -c 옵션이 필요합니다.")
            options.extend(["-c" if "-c" in flags else "--config", setting])

    add("--effort", [effort], f'model_reasoning_effort="{effort}"')
    if review:
        add("--no-read-memories", [], "memories.use_memories=false")
        add("--web-search", ["disabled"], 'web_search="disabled"')
    return options


def verify_options(
    driver, flags, *, resume=False, schema=True, review=False, write=False, interactive=False
):
    required = {"--model"}
    if driver == "codex":
        required.update(["--json", "--skip-git-repo-check"])
        if not resume:
            required.add("--sandbox")
        if review:
            required.add("--ephemeral")
        if schema:
            required.add("--output-schema")
        codex_options(flags, "medium", review)
    elif driver == "claude" and interactive:
        required.update(["--effort", "--disallowedTools"])
    elif driver == "claude":
        required.update(["--effort", "--tools", "--output-format", "--strict-mcp-config", "-p"])
        required.add("--disable-slash-commands")
        if resume:
            required.add("--resume")
        if write:
            required.add("--permission-mode")
        if review:
            required.add("--no-session-persistence")
    else:
        require(driver == "antigravity", "지원하지 않는 CLI입니다.")
        required.update(
            [
                "--input-format",
                "--output-format",
                "stream-json",
                "--mode",
                "--disable-slash-commands",
                "--effort",
            ]
        )
        if resume:
            required.add("--conversation")
    if schema and driver != "codex":
        required.add("--json-schema")
    missing = sorted(required - flags)
    require(not missing, "CLI 도움말에 필요한 옵션이 없습니다 · " + ", ".join(missing))


def preflight(settings, exe, driver, marker, **options):
    # Only the explicitly selected Zsh route runs help. Existing direct integrations
    # keep their original argument contract, including custom CLI entry points.
    if settings.launcher == "direct":
        return None
    _, flags = inspect_cli(
        exe[0], driver, options.get("resume", False), marker=marker, timeout=settings.timeout
    )
    verify_options(driver, flags, **options)
    return flags
