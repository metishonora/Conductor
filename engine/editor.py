"""Open a registered file in the person's editor, together with the repository that holds its history."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path

from . import records
from .common import BASE, require

LAST_LINE = 10_000_000


def find(configured=""):
    """A program that accepts VS Code's arguments: a folder, then --goto file:line."""
    if configured:
        exe = Path(configured)
        require(
            exe.is_absolute() and exe.is_file() and exe.suffix.lower() not in {".bat", ".cmd", ".ps1"},
            "config.toml의 [editor] app에는 Code.exe 같은 실행 파일의 절대 경로를 적으세요.",
        )
        return str(exe)
    found = shutil.which("code")
    places = [Path(found)] if found else []
    if os.name == "nt":
        # PATH holds a batch wrapper. The program itself is two folders up.
        places = [p.parent.parent / "Code.exe" for p in places]
        for key, rest in (("LOCALAPPDATA", "Programs"), ("PROGRAMFILES", "")):
            if os.environ.get(key):
                places.append(Path(os.environ[key], rest, "Microsoft VS Code", "Code.exe"))
    elif sys.platform == "darwin":
        app = "Applications/Visual Studio Code.app/Contents/Resources/app/bin/code"
        places += [Path("/", app), Path.home() / app]
    exe = next((p for p in places if p.is_file()), None)
    require(
        exe,
        "VS Code를 찾지 못했습니다. config.toml의 [editor] app에 Code.exe의 절대 경로를 적으세요.",
    )
    return str(exe)


def history(file):
    """The nearest repository around a file, except the one that Conductor itself came in."""
    for folder in file.parents:
        if (folder / ".git").exists():
            return None if folder.resolve() == BASE.resolve() else folder
    return None


def twin(repo, name):
    """The tracked file in the real repository that a workspace file was copied from."""
    try:
        done = subprocess.run(
            ["git", "-C", str(repo), "ls-files", "-z"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    listed = done.stdout.decode("utf-8", errors="replace").split("\0") if done.returncode == 0 else []
    for ending in (name, name.rpartition("/")[2]):  # Module and file first, then the name alone.
        same = [p for p in listed if p == ending or p.endswith("/" + ending)]
        if same:
            return repo / same[0] if len(same) == 1 and (repo / same[0]).is_file() else None
    return None


def plan(root, b, name, line, repo=""):
    """Which folder and files to open, and what to tell the person."""
    require(
        isinstance(name, str) and any(name in records.paths(t) for t in b["tasks"]),
        "등록된 파일만 열 수 있어요.",
    )
    require(line is None or type(line) is int and 0 < line <= LAST_LINE, "줄 번호를 확인하세요.")
    work = root / "work"
    file = work / name
    require(file.is_file() and file.resolve() == file, f"{name} 파일이 작업 폴더에 없어요.")
    here = f"{file}:{line or 1}"
    short = file.name
    if repo:
        repo = Path(repo)
        require(
            repo.is_absolute() and repo.is_dir(),
            "config.toml의 [editor] repo에 있는 폴더를 찾지 못했습니다.",
        )
        origin = twin(repo, name)
        if origin is None:
            return repo, [here], f"저장소에서 {short}의 원본을 하나로 정하지 못해 작업 파일을 열었어요."
        if origin.read_bytes() == file.read_bytes():
            return repo, [f"{origin}:{line or 1}"], f"저장소에서 {short}를 열었어요."
        return repo, [f"{origin}:1", here], f"{short}의 저장소 원본과 작업 파일을 함께 열었어요. 내용이 달라요."
    folder = history(file)
    if folder:
        return folder, [here], f"저장소와 {short}를 열었어요."
    return work, [here], (
        f"{short}를 열었어요. git 기록을 함께 보려면 config.toml의 [editor] repo에 저장소 경로를 적으세요."
    )


def launch(exe, folder, files):
    env = {k: v for k, v in os.environ.items() if k != "ELECTRON_RUN_AS_NODE"}
    try:
        proc = subprocess.Popen(
            [exe, str(folder), "--goto", *files],
            cwd=folder,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=os.name != "nt",
        )
    except OSError:
        require(False, "편집기를 실행하지 못했습니다. config.toml의 [editor] app을 확인하세요.")
    # The editor outlives this request. Only collect its exit status.
    threading.Thread(target=proc.wait, daemon=True).start()
