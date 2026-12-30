"""Launch an explicitly selected Zsh wrapper. Never fall back to the bare CLI."""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

from .common import BASE, Problem, require
from .process import invoke

NAMES = {"codex": "codex", "claude": "claude", "antigravity": "agy"}
BRIDGE = BASE / "engine/zsh_bridge.zsh"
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
    require(BRIDGE.is_file(), "Zsh 연결 스크립트가 없습니다. Git 작업 트리를 확인하세요.")
    return [shell, "-fi", "+m", BRIDGE.as_posix(), operation, NAMES[driver]]


def _probe(argv, stdin="", marker=None, timeout=HELP_TIMEOUT):
    # Neither help output nor startup messages are a shareable diagnostic.
    with tempfile.TemporaryDirectory(prefix="conductor-doctor-") as tmp:
        folder = Path(tmp)
        return (
            invoke(
                argv,
                folder,
                stdin,
                min(timeout, HELP_TIMEOUT),
                marker or folder / "stop",
                folder / "probe.log",
            )
            .decode("utf-8-sig", errors="replace")
            .replace("\r\n", "\n")
        )


def check_shell(shell):
    # Empty --tools, quoted JSON, non-ASCII paths and stdin must survive the native/MSYS boundary.
    value = '{"text":"한글 a b"}'
    raw = _probe(command(shell, "codex", "check") + ["", value], "입력 확인\n")
    require(
        raw == f"2::{value}\n입력 확인\n",
        "Zsh 초기화 출력, 인수 또는 UTF-8 표준 입력을 확인하세요.",
    )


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
