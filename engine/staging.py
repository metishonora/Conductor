"""Isolate worker output, retain reviewable drafts and never overwrite an intervening edit."""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from .common import (
    LIMIT,
    Problem,
    directory,
    file_move,
    relative,
    require,
    snapshots,
    tag,
    version,
)
from .records import paths


def hashes(data):
    return {name: item["hash"] if item else None for name, item in data.items()}


def safe(path):
    require(path.resolve() == path and not path.is_symlink(), "연결된 작업 경로는 사용할 수 없습니다.")
    return path


def checked_bytes(path, expected):
    safe(path)
    require(
        path.is_file() and path.stat().st_nlink == 1 and path.stat().st_size <= LIMIT,
        "일반 파일만 사용할 수 있습니다.",
    )
    raw = path.read_bytes()
    require(
        hashlib.sha256(raw).hexdigest() == expected, "작업 파일이 바뀌었습니다. 현재 내용을 확인하세요."
    )
    return raw


def archive(root, rid):
    return safe(root / "results" / tag(rid))


def stage_for(root, run):
    return safe(root / ".staging" / tag(run["stage_id"]))


def occupied(root, run):
    if not run.get("stage_id"):
        return False
    folder = stage_for(root, run) / "work" / tag(run["module"])
    return folder.exists() or folder.is_symlink()


def cleanup(folder):
    for attempt in range(3):
        try:
            safe(folder)
            shutil.rmtree(folder)
            return True
        except FileNotFoundError:
            return True
        except (OSError, Problem):
            if attempt < 2:
                time.sleep(0.06 * (attempt + 1))
    return False


@contextmanager
def prepare(root, run, task):
    # A clean resume keeps its original project directory. Abandoned paths stay isolated.
    stage = stage_for(root, run)
    folder = safe(stage / "work" / task["module"])
    try:
        folder.mkdir(parents=True, exist_ok=False)
    except FileExistsError as exc:
        raise Problem("이 실행의 임시 폴더가 이미 있습니다. 새 세션을 선택하세요.") from exc
    try:
        for name, expected in run["before"].items():
            if expected is not None:
                dest = safe(stage / "work" / relative(name))
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(checked_bytes(root / "work" / name, expected))
    except (Problem, OSError):
        cleanup(folder)
        raise
    # Cleanup is explicit, only after capture or a successful commit. In particular a
    # storage failure or process interruption must leave the worker copy recoverable.
    yield stage


def extras(stage, task):
    folder = directory(stage, task["module"])
    allowed = set(task["files"] + task["context"])
    found = []
    for item in folder.rglob("*"):
        safe(item)
        name = item.relative_to(folder).as_posix()
        if not item.is_dir() and name not in allowed and not name.startswith("_reference/"):
            found.append(name)
    return sorted(found)


def capture(root, row, task, stage):
    """Keep only validated writable text in a private per-run folder, never in board JSON."""
    if task["role"] != "implementation":
        return
    names = [task["module"] + "/" + file for file in task["files"]]
    saved = {}
    missing = []
    size = 0
    for name in names:
        try:
            item = snapshots(stage, [name], True)[name]
            if not item:
                if row["before"][name] is not None:
                    missing.append(name)
                continue
            if item["hash"] == row["before"][name]:
                continue
            raw = checked_bytes(stage / "work" / name, item["hash"])
            size += len(raw)
            require(size <= LIMIT, "변경본이 너무 큽니다.")
            dest = safe(archive(root, row["id"]) / "draft" / "work" / name)
            if dest.exists():
                checked_bytes(dest, item["hash"])
            else:
                create_exclusive(dest, raw)
            saved[name] = item["hash"]
        except (OSError, Problem):
            missing.append(name)
    if saved:
        row["draft"] = {"files": saved, "state": "available"}
    if missing:
        row["stage_retained"] = True
        row["draft_incomplete"] = True


def collect(stage, task, before):
    current = snapshots(stage, paths(task), True)
    for key, item in current.items():
        require(item or before[key] is None, "파일 삭제는 지원하지 않습니다. 원본을 유지했습니다.")
    return current


def draft_data(root, row, task):
    draft = row.get("draft", {})
    names = draft.get("files", {})
    allowed = {task["module"] + "/" + f for f in task["files"]}
    require(
        task["role"] == "implementation"
        and draft.get("state") == "available"
        and names
        and set(names) <= allowed,
        "비교할 변경본이 없습니다.",
    )
    base = archive(root, row["id"]) / "draft"
    data = snapshots(base, names)
    require(hashes(data) == names, "보관한 변경본이 바뀌었습니다. 적용하지 않았습니다.")
    return data


def place(path, raw):
    create_exclusive(path, raw)


def create_exclusive(path, raw):
    """Publish only to a vacant name. An editor creating path wins the race."""
    path.parent.mkdir(parents=True, exist_ok=True)
    safe(path)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".conductor-")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        if os.name == "nt":
            file_move(os.rename, tmp, path)  # Windows rename refuses an existing target.
        else:
            os.link(tmp, path)  # POSIX rename would replace a newly saved user edit.
    except FileExistsError as exc:
        raise Problem("적용 직전에 파일이 바뀌었습니다. 새로 저장된 내용을 유지했습니다.") from exc
    finally:
        Path(tmp).unlink(missing_ok=True)


def moved(root, row, name, area="before"):
    return safe(archive(root, row["id"]) / area / relative(name))


def restore_absent(root, row, name):
    """Only fill a gap left by a move. Never rewrite a name now owned by the user."""
    dest = safe(root / "work" / relative(name))
    prior = moved(root, row, name)
    if dest.exists() or not prior.exists():
        return
    require(prior.is_file() and prior.stat().st_nlink == 1, "기존 파일의 보관 위치를 확인하세요.")
    # The moved file may contain the *user's* last-second edit, not the earlier snapshot.
    create_exclusive(dest, prior.read_bytes())
    shutil.copymode(prior, dest)


def rollback(root, row, applied):
    for name in reversed(applied):
        path = root / "work" / name
        try:
            if snapshots(root, [name], True)[name] is None:
                restore_absent(root, row, name)
                continue
            expected = row["publication"]["after"][name]
            if hashes(snapshots(root, [name]))[name] != expected:
                continue
            swap = moved(root, row, name, "rolled-back")
            swap.parent.mkdir(parents=True, exist_ok=True)
            require(not swap.exists(), "복구 사본을 확인하세요.")
            file_move(os.rename, path, swap)
            if hashlib.sha256(swap.read_bytes()).hexdigest() != expected:
                create_exclusive(path, swap.read_bytes())
                continue
            restore_absent(root, row, name)
        except (OSError, Problem):
            # Keep displaced bytes and let reconciliation report the exact disk state.
            row["restore_warning"] = True


def publish(root, row, task, original, staged):
    """Move out the actual prior file, compare it, then create without replacement."""
    names = row["publication"]["paths"]
    if not names:
        return
    source = archive(root, row.get("draft_from", row["id"])) / "draft" / "work"
    after = {name: checked_bytes(source / name, staged[name]["hash"]) for name in names}
    expected = dict(original)
    applied = []
    try:
        for name in names:
            require(
                version(snapshots(root, paths(task), True)) == version(expected),
                "적용 전 파일 변경을 감지했습니다. 원본을 확인하세요.",
            )
            dest = safe(root / "work" / name)
            prior = moved(root, row, name)
            if original[name]:
                prior.parent.mkdir(parents=True, exist_ok=True)
                require(not prior.exists(), "기존 백업을 덮어쓸 수 없습니다.")
                file_move(os.rename, dest, prior)
            try:
                if original[name]:
                    checked_bytes(prior, original[name]["hash"])
                place(dest, after[name])
                applied.append(name)
                if original[name]:
                    shutil.copymode(prior, dest)
            except (OSError, Problem):
                if original[name] and not dest.exists():
                    restore_absent(root, row, name)
                raise
            expected[name] = staged[name]
        require(
            version(snapshots(root, paths(task), True)) == version(staged),
            "적용 중 파일이 바뀌었습니다. 현재 내용을 확인하세요.",
        )
        confirm_backup(root, row)
    except (OSError, Problem):
        rollback(root, row, applied)
        raise


def confirm_backup(root, row):
    if row.get("stage_id") or row.get("draft_from"):
        for name in row["publication"]["paths"]:
            if row["before"][name]:
                checked_bytes(moved(root, row, name), row["before"][name])


def reconcile(root, row, task):
    """Classify the disk after a crash or failed apply, without retrying the proposed write."""
    journal = row["publication"]
    allowed = {task["module"] + "/" + f for f in task["files"]}
    require(set(journal["paths"]) <= allowed, "적용 파일 범위가 다릅니다.")
    for name in journal["paths"]:
        if row["before"].get(name):
            restore_absent(root, row, name)
    actual = hashes(snapshots(root, paths(task), True))
    row["changed"] = [k for k, v in actual.items() if v != row["before"][k]]
    if actual == journal["after"]:
        state = "applied"
    elif actual == row["before"]:
        state = "unchanged"
    elif all(v in (row["before"][k], journal["after"][k]) for k, v in actual.items()):
        state = "partial"
    else:
        state = "conflict"
    journal["state"] = state
    if state in ("partial", "conflict"):
        row["superseded"] = True
    return state


def remove_draft(root, row):
    """Remove manifest entries only. Roll back earlier removals if a later file is locked."""
    removed = {}
    try:
        base = safe(archive(root, row["id"]) / "draft" / "work")
        contents = {
            safe(base / relative(name)): checked_bytes(base / relative(name), sha)
            for name, sha in row["draft"]["files"].items()
        }
        for path, raw in contents.items():
            path.unlink()
            removed[path] = raw
        for path in contents:
            folder = path.parent
            while folder != base.parent.parent:
                try:
                    folder.rmdir()
                except OSError:
                    break
                folder = folder.parent
        return True
    except (OSError, Problem):
        for path, raw in removed.items():
            try:
                create_exclusive(path, raw)
            except (OSError, Problem):
                continue
        return False
