"""Acceptance across the normal task runner, isolated demo children, and decision storage."""

from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import phase30
from phase30 import check

from engine import agents, drafts, records, runner, trace_cli
from engine.common import Problem, atomic, encode
from engine.desk import Desk
from engine.settings import template


def approve(desk, sid, question, answer, prior=None):
    query = {"op": "impact", "study": sid, "question": question, "answer": answer, "source": "합성 예시"}
    view = desk.trace(query)
    body = {k: v for k, v in query.items() if k != "op"}
    body.update(
        action="answerQuestion",
        confirmed=True,
        stamp=view["stamp"],
        replaces=prior,
        nonce="Answer" + view["stamp"],
    )
    result = desk.action(body)
    check(result == desk.action(body))
    return result


def driver_trial(root, sid):
    """Only for a disposable Beacon workspace. Real subprocesses, pinned to the local fixture."""
    node = Path(shutil.which("node")).resolve().as_posix()
    program = Path(__file__).with_name("fixture.mjs").resolve().as_posix()
    check("'" not in node and "'" not in program)
    config = (
        template("demo").replace("demo-sol", "fixture-codex").replace("demo-sonnet", "fixture-claude")
    )
    for key, value in (
        ("node", node),
        ("codex", program),
        ("claude", program),
        ("antigravity", program),
    ):
        config = config.replace(key + " = ''", key + " = '" + value + "'")
    config = config.replace("approved = false", "approved = true").replace(
        "antigravity_verified = false", "antigravity_verified = true"
    )
    config += '\n[models.test_ag]\ndriver="antigravity"\nid="fixture-antigravity"\nefforts=["high"]\n'
    config += '\n[modules.LightCtrl]\nmodel="sonnet"\n'
    check(not records.load(root)[0]["tasks"] and records.load(root)[0]["mode"] == "cli")
    atomic(root / "config.toml", config)
    desk = Desk(root)
    modules = []
    for name in ("SignalRx", "LightCtrl", "Dimmer"):
        atomic(root / "work" / name / (name + ".c"), "/* Synthetic */\n")
        modules.append({"module": name, "files": [name + ".c"]})
    plan = {"study": sid, "modules": modules}
    view = desk.trace({"op": "plan", **plan})
    desk.action(
        {"action": "assignStudy", "stamp": view["stamp"], "confirmed": True, "nonce": "trial", **plan}
    )
    reply = approve(desk, sid, "Q001", "400 ms")
    check(reply["tasks"] == ["T01", "T02"])
    jobs = runner.run(root, "F01", decision=reply["decision"], live=True)
    check(len(jobs) == 4 and all(j["state"] == "done" for j in jobs))
    before = records.sessions(root)
    for tid in reply["tasks"]:
        row = runner.run_one(root, tid, live=True, redo=True)
        check(row["state"] == "done")
    check(
        len(before) == 2
        and {k: v["id"] for k, v in before.items()}
        == {k: v["id"] for k, v in records.sessions(root).items()}
    )
    # A new provider must continue with the saved report, never with another provider's session.
    row = runner.run_one(root, "T02", {"model": "test_ag", "effort": "high"}, live=True, redo=True)
    check(row["state"] == "done")
    trace = desk.trace({"op": "trace", "study": sid, "requirement": "RX-030"})
    check(not trace["stale"] and not trace["uncertain"] and len(trace["tasks"]) == 2)
    for task in trace["tasks"]:
        check(task["runs"][-1]["changed"] == task["files"] and task["runs"][-2]["resumed"])
        check(task["reviews"][0]["report"]["unverified"] == ["SIL"])
    last = trace["tasks"][1]["runs"][0]
    check(last["handoff_from"] and not last["resumed"] and last["decisions"] == ["D01"])
    check(desk.state()["tasks"][2]["history"] == [])


def exercise(root):
    info = trace_cli.sample(root)
    sid = info["study"]
    desk = Desk(root)

    def states():
        return [t["state"] for t in desk.state()["tasks"]]

    check(states() == ["question", "question", "ready", "question", "question"])
    view = desk.trace({"op": "impact", "study": sid, "question": "Q001"})
    check([t["task"] for t in view["tasks"]] == ["T01", "T02"] and not view["uncertain"])
    first = approve(desk, sid, "Q001", "400 ms 기준")
    check(first["tasks"] == ["T01", "T02"])
    check(states() == ["ready", "ready", "ready", "question", "question"])
    yield "T1"

    real = agents.call
    packets = {}

    def worker(root, settings, mode, run, packet, previous, simulation):
        check(mode == "demo")
        packets[run["id"]] = packet
        if run["role"] == "implementation":
            check(packet["decisions"][0]["id"] == "D01")
            atomic(run["_cwd"] / packet["task"]["files"][0], "/* Synthetic 400 ms */\n")
        return real(root, settings, mode, run, packet, previous, simulation)

    with patch.object(agents, "call", side_effect=worker):
        jobs = runner.run(root, "F01", decision=first["decision"])
    check(len(jobs) == 4 and all(r["state"] == "done" for r in jobs))
    check({j["module"] for j in jobs} == {"SignalRx", "LightCtrl"})
    for row in jobs:
        packet = packets[row["id"]]
        if row["role"] == "review":
            check(set(packet) == {"files", "instructions", "output"})
            check(sid not in encode(packet) and "D01" not in encode(packet))
        else:
            context = packet["specification"]
            check(context["id"] == sid and "SYS-001" in encode(context["common"]))
            check("MIR-030" not in encode(packet) and "DIM-040" not in encode(packet))
            if row["module"] == "LightCtrl":
                check("RX-030" in encode(context["dependencies"]) and "RX-040" not in encode(context))
    check(not runner.run(root, "F01", decision="D01"))
    yield "T2"

    source = root / "work/LightCtrl/LightCtrl.c"
    before = source.read_bytes()
    started = threading.Event()
    release = threading.Event()

    def hold(root, settings, mode, run, packet, previous, simulation):
        atomic(run["_cwd"] / "LightCtrl.c", "/* Retired answer */\n")
        started.set()
        check(release.wait(10))
        return real(root, settings, mode, run, packet, previous, simulation)

    with patch.object(agents, "call", side_effect=hold), ThreadPoolExecutor(1) as pool:
        active = pool.submit(runner.run_one, root, "T02", redo=True)
        try:
            check(started.wait(5))
            second = approve(desk, sid, "Q001", "500 ms로 변경", "D01")
            current = desk.state()["tasks"]
            check(current[0]["state"] == "changed")
            check(current[1]["state"] == "running" and current[1]["decisionChanged"])
            check([t["state"] for t in current[2:]] == ["ready", "question", "question"])
        finally:
            release.set()
        result = active.result(timeout=8)
        check(result["state"] == "failed" and "결정" in result["error"])
    check(source.read_bytes() == before and "결정" in drafts.compare(root, result["id"])["reason"])
    check(states() == ["changed", "changed", "ready", "question", "question"])
    yield "T3"

    with patch.object(agents, "call", wraps=real) as calls:
        again = runner.run(root, "F01", decision=second["decision"])
    check({j["module"] for j in again} == {"SignalRx", "LightCtrl"})
    for call in calls.call_args_list:
        _, _, _, run, packet, _, _ = call.args
        if run["role"] == "implementation":
            check([d["id"] for d in packet["decisions"]] == ["D02"])
            check(packet["handoff"] and packet["handoff_from"])
    check(states() == ["done", "done", "ready", "question", "question"])
    try:
        runner.run(root, "F01", decision="D01")
    except Problem:
        pass
    else:
        raise AssertionError("retired answer was accepted")
    yield "T4"

    trace = Desk(root).trace({"op": "trace", "study": sid, "requirement": "RX-030"})
    check([d["id"] for d in trace["decisions"]] == ["D01", "D02"])
    check(trace["decisions"][1]["replaces"] == "D01")
    check(len(trace["tasks"]) == 2 and not trace["stale"])
    for task in trace["tasks"]:
        check(task["runs"][-1]["changed"] == task["files"])
        check(task["runs"][-1]["decisions"] == ["D01"])
        check(task["runs"][0]["decisions"] == ["D02"])
        check(task["runs"][0]["verification"] == "unverified")
        check(task["reviews"] and task["reviews"][0]["report"])
    check(len(records.load(root)[1]) == 2)
    optional = approve(desk, sid, "Q004", "진단 이름 유지")
    check(optional["tasks"] == ["T05"] and states()[-1] == "question")
    approve(desk, sid, "Q003", "300 ms")
    check(states()[-2:] == ["question", "ready"])
    yield "T5"


def cases(prefix, sequence):
    number = 1
    try:
        for code in sequence:
            check(code == prefix + str(number))
            print(code, "O", flush=True)
            number += 1
    except Exception:  # noqa: BLE001 - only fixed identifiers leave the test workspace
        print(prefix + str(number), "X", flush=True)
        return False
    return True


def main(complete):
    if complete:
        import windows

        if windows.main():
            return 1
    with tempfile.TemporaryDirectory(prefix="conductor-31-") as tmp:
        base = Path(tmp).resolve()
        if complete and not cases("S", phase30.exercise(base / "사양 분석")):
            return 1
        if not cases("T", exercise(base / "구현 인계")):
            return 1
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--all", action="store_true", help="Include Windows, Phase 2.4 and Phase 3.0")
    args = parser.parse_args()
    try:
        sys.exit(main(args.all))
    except Exception as exc:  # noqa: BLE001 - local acceptance prints only non-sensitive statuses
        print("X", type(exc).__name__)
        sys.exit(1)
