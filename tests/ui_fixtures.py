"""Create only disposable, offline variants for browser tests."""

from __future__ import annotations

import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import conductor
from engine import dashboard, records, runner
from engine.common import atomic, read_text


def snapshots(directory):
    def export(root, name):
        dashboard.render(root, *records.load(root))
        (root / "Conductor.html").replace(directory / (name + ".html"))

    with TemporaryDirectory() as tmp:
        root = Path(tmp).resolve() / "empty"
        records.init(root, "Trial", "cli")
        export(root, "empty")
        root = Path(tmp).resolve() / "study"
        records.init(root, "BodyControl", "demo")
        conductor.sample(root, False)
        runner.run(root, "F01", simulations={"review": {"fail": True}})
        export(root, "failed-review")
        runner.review(root, "F01")
        src = root / "work/SignalRx/SignalRx.c"
        atomic(src, read_text(src).replace("> 500U", ">= 500U"))
        runner.review(root, "F01")
        export(root, "previous")
        b, ds = records.load(root)
        b["project"] = "TrialProject" * 5
        records.save(root, b)
        records.decide(
            root, b, ds, "D02", "</script><img src=x> 결정 시험", "합성 기록", ["T01", "T02"], "D01"
        )
        export(root, "long")
        dashboard.damaged(root)
        (root / "Conductor.html").replace(directory / "damaged.html")


if __name__ == "__main__":
    snapshots(Path(sys.argv[1]))
