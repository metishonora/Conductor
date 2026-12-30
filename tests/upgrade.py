"""Read a disposable workspace made with the previous published ZIP using the new ZIP."""

import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
CHECK = r"""
from pathlib import Path
import sys
from engine import records,runner,tickets
from engine.desk import Desk
root=Path(sys.argv[1])
previous=records.sessions(root)
board,decisions=records.load(root)
assert len(previous)==3 and len(board["runs"])==4
before={file:file.read_bytes() for file in [root/"DECISIONS.md",*root.glob("results/*.md"),*root.glob("work/*/*.c")]}
with Desk(root) as desk:
    view=desk.state()
    task=view["tasks"][0]
    assert task["sessions"]["codex"]=="legacy"
    assert len(view["reviews"])==1 and not view["jobs"]
    assert len(decisions)==1 and not view["errors"]
    for resume in (False,True):
        result=runner.run_one(root,"T01",redo=True,simulation={"fix":"synthetic"})
        assert result["state"]=="done"
        row=records.load(root)[0]["runs"][-1]
        assert row["resumed"]==resume
        if not resume:
            assert row["session_notice"]=="legacy"
        assert desk.state()["tasks"][0]["sessions"]["codex"]=="resume"
    data=records.sessions(root)
    assert len(data)==len(previous)+1
    assert all(data[k]==v for k,v in previous.items())
    assert all(file.read_bytes()==content for file,content in before.items())
    assert not tickets.waiting(records.load(root)[0])
with Desk(root) as desk:
    assert not desk.state()["jobs"]
    assert len(desk.state()["reviews"])==1
print("PASS: preserved decisions, reports, work files, old session mappings and previous automatic review")
print("PASS: legacy notice, fresh first run, explicit in-feature resume, restart without duplicates")
"""


def unpack(tmp, version):
    name = "Conductor-Phase" + version
    source = BASE if version == "2.3" else BASE.parent / ("Phase" + version)
    with zipfile.ZipFile(source / (name + ".zip")) as z:
        assert all(p.startswith(name + "/") and ".." not in p.split("/") for p in z.namelist())
        z.extractall(tmp)
    return tmp / name


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp).resolve() / "개발 사본"
        old = unpack(folder, "2.1")
        current = unpack(folder, "2.3")
        workspace = folder / "합성 작업 폴더"
        subprocess.run(
            [sys.executable, "-BS", "conductor.py", "-w", str(workspace), "demo"],
            check=True,
            cwd=old,
            stdout=subprocess.DEVNULL,
            timeout=30,
        )
        subprocess.run(
            [sys.executable, "-BS", "-c", CHECK, str(workspace)], check=True, cwd=current, timeout=30
        )
