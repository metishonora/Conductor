"""Phase 3.0 acceptance with fully synthetic inputs. Python 3.9+, offline, no dependencies."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine import records, study
from engine.common import Problem, atomic, read_text

EXPECTED = {
    "RX-030": ("modified", [2], [2], ["SignalRx", "LightCtrl"]),
    "RX-050": ("struck", [2], [2], ["SignalRx"]),
    "DIM-040": ("modified", [4], [4], ["Dimmer"]),
    "DIM-050": ("added", [], [4], ["Dimmer"]),
    "DIM-060": ("deleted", [4], [], ["Dimmer"]),
    "MIR-030": ("modified", [7], [7], ["MirrorCtrl"]),
    "MIR-050": ("added", [], [7], ["MirrorCtrl"]),
}


def check(value):
    if not value:
        raise AssertionError("unexpected synthetic result")


def golden(data, *, drawn=False):
    check(data["pages"] == [7, 7] and data["comparison"] == "available")
    check(
        [m["name"] for m in data["modules"]]
        == ["SignalRx", "LightCtrl", "Dimmer", "DoorLock", "MirrorCtrl"]
    )
    check(all(all(m[k] for k in ("role", "input", "output", "state")) for m in data["modules"]))
    check(all(r["evidence"] for r in data["requirements"]))
    check({"SYS-001", "SYS-002"} <= set(data["common"]))
    check(len(data["changes"]) == len(EXPECTED) + int(drawn))
    for item in data["changes"]:
        if item["kind"] == "figure":
            check(drawn)
            continue
        before = sorted({r["page"] for r in item["before"]})
        after = sorted({r["page"] for r in item["after"]})
        check(EXPECTED[item["id"]] == (item["kind"], before, after, item["modules"]))
        check(all(r["version"] == "1.0" for r in item["before"]))
        check(all(r["version"] == "2.0" for r in item["after"]))
    check({x["id"] for x in data["changes"] if x["kind"] != "figure"} == set(EXPECTED))
    check(not {"RX-050", "DIM-060"}.intersection(r["id"] for r in data["requirements"]))
    check([q["origin"] for q in data["questions"]] == ["conflict", "figure", "missing", "missing"])
    check([q["required"] for q in data["questions"]] == [True, True, True, False])
    check(data["questions"][0]["modules"] == ["SignalRx", "LightCtrl"])
    check(data["questions"][0]["requirements"] == ["RX-030"])
    check(
        data["interfaces"]
        == [
            {
                "signal": "RxValid",
                "producer": "SignalRx",
                "consumer": "LightCtrl",
                "output": "RX-020",
                "input": "LC-010",
            }
        ]
    )


def exercise(root):
    area = study.sample(root)
    data = study.run(root, area)
    golden(data)
    yield "S1"
    doc = study.inspect(root, {"area": area, "op": "questions", "questions": ["Q001"]})["markdown"]
    check("400 ms" in doc and "500 ms" in doc and "v2.0 · 2쪽" in doc and "Q002" not in doc)
    check(study.run(root, area) == data and len(records.load(root)[0]["studies"]) == 1)
    yield "S2"
    file = root / "specs/Beacon 2.0.txt"
    atomic(file, read_text(file).replace("400 ms", "450 ms"))
    check(study.inspect(root, {"area": area, "op": "get"})["stale"])
    try:
        study.load(root, records.load(root)[0], data["id"], verify=True)
    except Problem:
        pass
    else:
        raise AssertionError("stale revision accepted")
    check(study.run(root, area)["id"] != data["id"])
    yield "S3"
    (root / "specs/Beacon 1.0.txt").unlink()
    single = study.run(root, area)
    check("비교 불가" in study.markdown(single) and not single["changes"])
    check(single["pages"] == [0, 7] and all(r["change"] == "unknown" for r in single["requirements"]))
    yield "S4"


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="conductor-30-") as tmp:
        for code in exercise(Path(tmp).resolve() / "오프라인 사양"):
            print(code, "O", flush=True)
