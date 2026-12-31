"""Run only the selected CLI, with cancellation scoped to its owning invocation."""

from __future__ import annotations

import errno
import os
import re
import secrets
import signal
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote

from . import win_job
from .common import BASE, Problem, atomic, now, require, tag

ZSH_BRIDGE = BASE / "engine/zsh_bridge.zsh"
LOG_LIMIT = 20
# Keep only these codes. Never interpolate stderr into user-visible text or files.
EXIT_CATEGORIES = {
    "start": ("conductor: child start failed", "등록된 실행 파일과 권한을 확인하세요."),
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
    if os.name == "nt":
        proc.conductor_job.close()
        return
    # On POSIX the group leader can exit before its children close the pipes.
    # Do not reap it (and release its PID) before signalling its own group.
    if proc.returncode is not None:
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
        # Allow a short shutdown window, including wrappers around other processes.
        time.sleep(0.2)
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    if proc.poll() is None:
        proc.kill()


class InvocationError(Problem):
    """Keep the exit status separate from translated, redacted error messages."""

    def __init__(self, message, reason, returncode=None):
        super().__init__(message)
        self.reason = reason
        self.returncode = returncode


class ShellCheckError(Problem):
    """Only fixed stage names and safe hints about the bridge, never its output."""


def is_bridge(exe):
    return exe[1:4] == ["-fi", "+m", ZSH_BRIDGE.as_posix()]


def bridge_payload(raw, token):
    """Discard only shell output outside one unambiguous per-invocation pair."""
    begin = f"conductor:{token}:begin".encode("ascii")
    end = f"conductor:{token}:end".encode("ascii")
    if not raw:
        raise ShellCheckError("NO_OUTPUT · Zsh가 결과를 출력하지 않았습니다.")
    first, last = raw.find(begin), raw.find(end)
    if first == -1:
        raise ShellCheckError("FRAME_START · Zsh가 응답 시작 표시를 보내지 않았습니다.")
    if last == -1:
        raise ShellCheckError("FRAME_END · Zsh가 응답 종료 표시를 보내지 않았습니다.")
    if first >= last or raw.rfind(begin) != first or raw.rfind(end) != last:
        raise ShellCheckError("FRAME_ORDER · Zsh 응답 표시가 중복되거나 순서가 다릅니다.")
    return raw[first + len(begin) : last]


def native_argv(exe):
    # Windows starts a program with one command line. Avoid passing empty
    # arguments and literal JSON quotes through two different parsers.
    if os.name != "nt" or not is_bridge(exe):
        return exe
    return encode_bridge_args(exe)


def encode_bridge_args(exe):
    args = exe[6:]
    require(all("\0" not in arg for arg in args), "Zsh 인수에 잘못된 문자가 있습니다.")
    return [*exe[:6], "--encoded", str(len(args)), *("x" + quote(arg, safe="") for arg in args)]


def _stream(proc, payload, token, on_line):
    """Drain all three pipes concurrently, including on Windows.

    Framing here only selects tentative status events. Keep the original bytes
    for bridge_payload() and the complete final response validator.
    """

    def feed():
        try:
            with proc.stdin:
                proc.stdin.write(payload)
        except BrokenPipeError:
            pass  # A child may exit without consuming its entire input.
        except OSError as exc:
            if os.name != "nt" or exc.errno != errno.EINVAL:
                raise

    def drain_stderr():
        # The classifier uses only the first 4 KiB and last 12 KiB.
        head = tail = b""
        for chunk in iter(lambda: proc.stderr.read1(65536), b""):
            if len(head) < 4096:
                head = (head + chunk)[:4096]
            tail = (tail + chunk)[-12288:]
        return head + tail

    begin = f"conductor:{token}:begin".encode("ascii") if token else None
    end = f"conductor:{token}:end".encode("ascii") if token else None
    inside = not token
    closed = False
    output = bytearray()
    with ThreadPoolExecutor(max_workers=2) as pool:
        writer = pool.submit(feed)
        reader = pool.submit(drain_stderr)
        try:
            for line in proc.stdout:
                output.extend(line)
                if closed:
                    continue
                if not inside:
                    _, marker, line = line.partition(begin)
                    if not marker:
                        continue
                    inside = True
                if end and end in line:
                    line = line.partition(end)[0]
                    closed = True
                if line:
                    on_line(line)
            writer.result()
            stderr = reader.result()
            proc.wait()
        except BaseException:
            terminate(proc)
            raise
    return bytes(output), stderr


def invoke(exe, cwd, stdin, timeout, marker, log, *, on_line=None):
    """Keep stdin/stdout as pipes. A watcher can stop even a CLI not consuming stdin."""
    require(not marker.exists(), "작업을 시작하기 전에 중지했습니다.")
    flags = (
        {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
        if os.name == "nt"
        else {"start_new_session": True}
    )
    argv = native_argv(exe)
    # Only piped bridge calls use framing. Interactive terminals and direct
    # executables retain their original argument and output contracts.
    token = secrets.token_hex(16) if is_bridge(exe) else None
    if token:
        argv = [*argv[:6], "--frame", token, *argv[6:]]
    payload = stdin.encode("utf-8")
    if os.name == "nt":
        argv = win_job.gated(argv)
        payload = b"+" + payload
    try:
        proc = subprocess.Popen(
            argv,
            cwd=cwd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            shell=False,
            **flags,
        )
        if os.name == "nt":
            try:
                proc.conductor_job = win_job.Job(proc)
            except BaseException as exc:
                # The helper is still waiting. No prompt or CLI call has been released.
                with proc:
                    proc.kill()
                if not isinstance(exc, Exception):
                    raise
                failure(log, "start")
                raise InvocationError(
                    "Windows 하위 프로세스 격리 실패 · 실행 권한과 Job Object 정책을 확인하세요.",
                    "start",
                ) from exc
    except OSError as e:
        failure(log, "start")
        raise InvocationError(
            "CLI를 시작할 수 없습니다. 등록된 실행 파일을 확인하세요.", "start"
        ) from e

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
            if on_line is None:
                output, stderr = proc.communicate(input=payload)
            else:
                output, stderr = _stream(proc, payload, token, on_line)
        except BaseException:
            terminate(proc)
            raise
        finally:
            done.set()
            watcher.join()
            if os.name == "nt":
                proc.conductor_job.close()
    if marker.exists():
        failure(log, "stopped", proc.returncode)
    elif expired.is_set():
        failure(log, "timeout", proc.returncode)
    elif proc.returncode:
        reason, hint = classify(stderr)
        failure(log, reason, proc.returncode)
        raise InvocationError(f"CLI 종료 코드 {proc.returncode} · {hint}", reason, proc.returncode)
    require(not marker.exists(), "요청에 따라 작업을 중지했습니다.")
    if expired.is_set():
        raise InvocationError(
            "작업 제한 시간 초과 · 변경 파일과 남은 프로세스를 확인하세요.", "timeout"
        )
    return bridge_payload(output, token) if token else output
