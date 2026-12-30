"""Run only the selected CLI, with cancellation scoped to its owning invocation."""

from __future__ import annotations

import os
import re
import signal
import subprocess
import threading
import time
from pathlib import Path

from .common import Problem, atomic, now, require, tag

LOG_LIMIT = 20
# Keep only these codes. Never interpolate stderr into user-visible text or files.
EXIT_CATEGORIES = {
    "wrapper": (
        r"conductor: wrapper missing",
        "Zsh 별칭 또는 함수가 없습니다. 같은 터미널에서 doctor를 실행하세요.",
    ),
    "option": (
        r"(?:unrecognized|unknown|unsupported|invalid|unexpected|no such) (?:command.line )?(?:option|argument|flag|subcommand)|알 수 없는 옵션",
        "CLI 버전과 지원 옵션을 확인하세요.",
    ),
    "auth": (
        r"\b401\b|unauthenticated|unauthorized|(?:invalid|missing) (?:api[ _-]?key|token)|authentication (?:failed|error|required)|not logged in|인증 실패",
        "사내 CLI 로그인과 인증 설정을 확인하세요.",
    ),
    "quota": (
        r"\b429\b|rate[ _-]?limit|too many requests|quota exceeded|요청 한도",
        "호출 한도를 확인한 뒤 다시 시도하세요.",
    ),
    "model": (
        r"\bmodel[_-]not[_-]found\b|(?:unsupported|unknown|invalid) model|model.{0,90}(?:not (?:found|available|supported)|does not exist)|지원하지 않는 모델",
        "사용 가능한 모델 ID와 강도를 확인하세요.",
    ),
    "permission": (
        r"\b403\b|permission denied|access denied|forbidden|operation not permitted|권한 거부",
        "사내 접근 권한과 파일 권한을 확인하세요.",
    ),
    "network": (
        r"econn(?:reset|refused)|etimedout|enotfound|(?:connect(?:ion)?|network|request).{0,24}(?:failed|timeout|timed out|refused|reset|unreachable)|certificate verify failed|could not resolve|연결 실패",
        "사내 서버 주소와 연결 상태를 확인하세요.",
    ),
}


def classify(stderr):
    sample = (stderr[:4096] + b"\n" + stderr[-12288:]).decode("utf-8", errors="ignore")
    for code, (pattern, description) in EXIT_CATEGORIES.items():
        if re.search(pattern, sample, re.IGNORECASE):
            return code, description
    return "exit", "실행 환경과 지원 옵션을 확인하세요."


def stop_file(root, rid):
    return root / ".locks" / (tag(rid) + ".stop")


def log_file(root, rid):
    return root / "logs" / (tag(rid) + ".log")


def failure(path, reason, code=None):
    """Only internal classifications. Never persist stderr, prompt, paths or session IDs."""
    if reason not in EXIT_CATEGORIES and reason not in {
        "timeout",
        "exit",
        "start",
        "response",
        "conflict",
        "stopped",
        "storage",
    }:
        reason = "response"
    try:
        if path.parent.is_symlink() or path.parent.resolve() != path.parent:
            return
        if path.exists():
            return
        message = f"{now()} {reason}"
        if type(code) is int:
            message += f" exit={code}"
        atomic(path, message + "\n")
        entries = [
            f
            for f in path.parent.iterdir()
            if re.fullmatch(r"[WRC][0-9]{4,}\.log", f.name) and f.is_file() and not f.is_symlink()
        ]
        for f in sorted(entries, key=lambda x: x.stat().st_mtime_ns, reverse=True)[LOG_LIMIT:]:
            f.unlink(missing_ok=True)
    except OSError:
        pass


def terminate(proc):
    """Never kill a PID read from a record. Only target this child's process group."""
    if proc.poll() is not None:
        return
    if os.name == "nt":
        path = Path(os.environ["SystemRoot"]) / "System32" / "taskkill.exe"
        try:
            subprocess.run(
                [str(path), "/PID", str(proc.pid), "/T", "/F"],
                stdin=subprocess.DEVNULL,
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=4,
                shell=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            pass
    else:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
            # Allow a short shutdown window, including wrappers around other processes.
            time.sleep(0.2)
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    if proc.poll() is None:
        proc.kill()


def invoke(exe, cwd, stdin, timeout, marker, log):
    """Keep stdin/stdout as pipes. A watcher can stop even a CLI not consuming stdin."""
    require(not marker.exists(), "작업을 시작하기 전에 중지했습니다.")
    flags = (
        {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
        if os.name == "nt"
        else {"start_new_session": True}
    )
    try:
        proc = subprocess.Popen(
            exe,
            cwd=cwd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            shell=False,
            **flags,
        )
    except OSError as e:
        failure(log, "start")
        raise Problem("CLI를 시작할 수 없습니다. 등록된 실행 파일을 확인하세요.") from e

    deadline = time.monotonic() + timeout
    done = threading.Event()
    expired = threading.Event()

    def monitor():
        while not done.wait(0.1):
            if marker.exists() or time.monotonic() >= deadline:
                expired.set()
                terminate(proc)
                return

    watcher = threading.Thread(target=monitor, daemon=True)
    watcher.start()
    with proc:
        try:
            output, stderr = proc.communicate(input=stdin.encode("utf-8"))
        except BaseException:
            terminate(proc)
            raise
        finally:
            done.set()
            watcher.join()
    if marker.exists():
        failure(log, "stopped", proc.returncode)
    elif expired.is_set():
        failure(log, "timeout", proc.returncode)
    elif proc.returncode:
        reason, hint = classify(stderr)
        failure(log, reason, proc.returncode)
        raise Problem(f"CLI 종료 코드 {proc.returncode} · {hint}")
    require(not marker.exists(), "요청에 따라 작업을 중지했습니다.")
    require(not expired.is_set(), "작업 제한 시간 초과 · 변경 파일과 남은 프로세스를 확인하세요.")
    return output
