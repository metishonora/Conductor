"""Local file primitives and validation shared by the coordinator and dashboard."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path, PurePosixPath

BASE = Path(__file__).resolve().parents[1]
STAGES = ("사양", "질의", "PUML", "TOML", "구현", "리뷰", "SIL", "실보드")
ROLES = ("coordinator", "analysis", "implementation", "review", "verification", "summary")
LEVELS = ("Critical", "Major", "Minor")
LIMIT = 512 * 1024


# Device names Windows refuses as a file name, with or without an extension.
# pathlib's is_reserved() was removed in Python 3.15.
RESERVED = {"con", "prn", "aux", "nul", "conin$", "conout$"} | {
    device + n for device in ("com", "lpt") for n in "123456789\u00b9\u00b2\u00b3"
}


def reserved(name):
    return name.split(".", 1)[0].rstrip(" ").casefold() in RESERVED


class Problem(Exception):
    """An actionable, non-secret error suitable for the local console."""


def require(ok, message):
    if not ok:
        raise Problem(message)


def tag(value):
    require(
        isinstance(value, str)
        and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,62}", value)
        and not reserved(value),
        "잘못된 식별자입니다. 영문, 숫자, _ 및 -를 사용하세요.",
    )
    return value


def label(value, what="내용", limit=3000):
    require(
        isinstance(value, str) and value.strip() and len(value) <= limit and "\0" not in value,
        f"{what} 값이 없거나 너무 깁니다.",
    )
    return value.strip()


def relative(value):
    label(value, "파일명", 300)
    parts = value.split("/")
    require(
        all(
            p not in ("", ".", "..")
            and p == p.strip()
            and not p.endswith(".")
            and not p.startswith(".")
            and not reserved(p)
            for p in parts
        )
        and not re.search(r'[\\:*?"<>|\x00-\x1f]', value)
        and PurePosixPath(value).as_posix() == value,
        "허용되지 않은 상대 경로입니다. 모듈 아래 파일을 /로 구분하세요.",
    )
    return value


def now():
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(encode(value).encode("utf-8")).hexdigest()


def unique_pairs(pairs):
    result = {}
    for key, val in pairs:
        require(key not in result, "중복된 JSON 항목이 있습니다.")
        result[key] = val
    return result


def finite(value):
    import math

    n = float(value)
    require(math.isfinite(n), "유효한 JSON 숫자가 아닙니다.")
    return n


def decode(value):
    try:
        data = json.loads(
            value, object_pairs_hook=unique_pairs, parse_constant=finite, parse_float=finite
        )
        # Refuse unpaired surrogate escapes before any file or HTTP response is written.
        encode(data).encode("utf-8")
        return data
    except (ValueError, TypeError, RecursionError) as e:
        raise Problem("JSON을 읽을 수 없습니다.") from e


def read_text(file):
    try:
        return file.read_text(encoding="utf-8-sig")
    except (UnicodeError, OSError) as e:
        raise Problem(f"{file.name} 읽을 수 없음 · UTF-8과 파일 위치를 확인하세요.") from e


def file_move(operation, source, target):
    """Retry only an atomic move rejected by a Windows share/lock violation."""
    for attempt in range(6):
        try:
            return operation(source, target)
        except OSError as exc:
            if getattr(exc, "winerror", None) not in (5, 32, 33) or attempt == 5:
                raise
            time.sleep(0.05 * (attempt + 1))


def atomic(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".pending-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as out:
            out.write(text)
            out.flush()
            os.fsync(out.fileno())
        file_move(os.replace, tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


@contextmanager
def lock(path, wait=True):
    """The OS releases this lock even when the owning process is interrupted."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as stream:
        if stream.tell() == 0:
            stream.write(b"0")
            stream.flush()
        stream.seek(0)
        if os.name == "nt":
            import msvcrt

            def acquire():
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)

            def release():
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            def acquire():
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)

            def release():
                fcntl.flock(stream, fcntl.LOCK_UN)

        start = time.monotonic()
        while True:
            try:
                acquire()
                break
            except OSError:
                if not wait:
                    yield False
                    return
                if time.monotonic() - start > 15:
                    raise Problem("기록이 사용 중입니다. 잠시 후 다시 확인하세요.")
                time.sleep(0.05)
        try:
            yield True
        finally:
            release()


def directory(root, module):
    work = root / "work"
    folder = work / tag(module)
    require(
        folder.is_dir() and folder.resolve() == folder and work.resolve() == work,
        f"{module} 작업 폴더를 확인하세요. 외부 연결은 허용하지 않습니다.",
    )
    return folder


def source(root, module, file):
    folder = directory(root, module)
    target = folder / relative(file)
    require(target.resolve() == target and not target.is_symlink(), "연결된 파일은 사용할 수 없습니다.")
    if not target.exists():
        return None
    require(
        target.is_file() and target.stat().st_nlink == 1 and target.stat().st_size <= LIMIT,
        f"{module}/{file} 파일 종류, 링크 수, 크기를 확인하세요.",
    )
    try:
        raw = target.read_bytes()
        value = raw.decode("utf-8-sig")
    except (OSError, UnicodeError) as e:
        raise Problem(f"{module}/{file} 읽을 수 없음 · UTF-8 텍스트가 필요합니다.") from e
    require("\x00" not in value, "바이너리는 입력할 수 없습니다.")
    return {"text": value, "hash": hashlib.sha256(raw).hexdigest()}


def snapshots(root, paths, allow_missing=False):
    data = {}
    size = 0
    for path in sorted(set(paths)):
        module, _, file = path.partition("/")
        content = source(root, module, file)
        require(allow_missing or content is not None, f"대상 파일이 없습니다 · {path}")
        if content:
            size += len(content["text"].encode())
        require(size <= LIMIT, "한 번에 검토할 텍스트가 512 KiB를 넘습니다. 대상 범위를 나누세요.")
        data[path] = content
    return data


def version(data):
    return digest({k: v["hash"] if v else None for k, v in data.items()})
