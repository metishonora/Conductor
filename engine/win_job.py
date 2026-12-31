"""Windows invocation boundary. The selected CLI cannot run before job assignment."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from pathlib import Path


def gated(argv):
    return [sys.executable, "-ISB", str(Path(__file__).resolve()), *argv]


def child():
    # os.read avoids buffering any of the CLI's UTF-8 prompt. The isolated helper
    # starts only our argv, never a shell command string or a saved PID.
    if os.read(0, 1) != b"+":
        return 125
    try:
        return subprocess.call(sys.argv[1:], stdin=sys.stdin, stdout=sys.stdout, stderr=sys.stderr)
    except OSError:
        sys.stderr.write("conductor: child start failed\n")
        return 126


class Job:
    """One unnamed, non-inheritable handle. Close kills only this invocation's descendants."""

    def __init__(self, proc):
        import ctypes as c
        from ctypes.wintypes import BOOL, DWORD, HANDLE, LPVOID

        class BasicLimits(c.Structure):
            _fields_ = [
                ("times", c.c_longlong * 2),
                ("flags", DWORD),
                ("working_set", c.c_size_t * 2),
                ("processes", DWORD),
                ("affinity", c.c_size_t),
                ("priority", DWORD),
                ("scheduling", DWORD),
            ]

        class ExtendedLimits(c.Structure):
            _fields_ = [
                ("basic", BasicLimits),
                ("io", c.c_ulonglong * 6),
                ("memory", c.c_size_t * 4),
            ]

        api = c.WinDLL("kernel32", use_last_error=True)
        create = api.CreateJobObjectW
        create.argtypes, create.restype = (LPVOID, c.c_wchar_p), HANDLE
        limit = api.SetInformationJobObject
        limit.argtypes, limit.restype = (HANDLE, c.c_int, LPVOID, DWORD), BOOL
        attach = api.AssignProcessToJobObject
        attach.argtypes, attach.restype = (HANDLE, HANDLE), BOOL
        self.release = api.CloseHandle
        self.release.argtypes, self.release.restype = (HANDLE,), BOOL
        self.lock = threading.Lock()
        self.handle = create(None, None)
        if not self.handle:
            raise c.WinError(c.get_last_error())
        try:
            info = ExtendedLimits()
            info.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            # CPython retains the kernel handle even if the helper exits early.
            process = getattr(proc, "_handle", None)
            if not process or not limit(self.handle, 9, c.byref(info), c.sizeof(info)):
                raise c.WinError(c.get_last_error())
            if not attach(self.handle, int(process)):
                raise c.WinError(c.get_last_error())
        except BaseException:
            self.close()
            raise

    def close(self):
        with self.lock:
            if self.handle:
                self.release(self.handle)
                self.handle = None


if __name__ == "__main__":
    sys.exit(child())
