"""Offline installation check. Only a disposable synthetic workspace is touched."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from pathlib import Path
from threading import Thread

from conductor import sample
from engine import dashboard, records, runner, staging, tickets
from engine.common import BASE, Problem, atomic, read_text, require
from engine.desk import Desk
from engine.server import Console
from engine.settings import Settings


def check(value):
    require(value, "unexpected result")


def cli(root, *args):
    cp = subprocess.run(
        [sys.executable, "-B", "-S", str(BASE / "conductor.py"), "-w", str(root), *args],
        capture_output=True,
        check=False,
        timeout=20,
    )
    check(cp.returncode == 0)
    return cp.stdout.decode("utf-8")


def offline(root):
    records.init(root, "Offline", "demo")
    sample(root, False)
    check(Settings(root).resolve("implementation")["effort"] == "medium")
    try:
        Settings(root).resolve("implementation", overrides={"effort": "unknown"})
    except Problem:
        pass
    else:
        raise Problem("invalid profile")
    yield "P1"

    # Keep a real child alive long enough for a different process to request a stop.
    with ThreadPoolExecutor(1) as pool:
        pending = pool.submit(runner.run_one, root, "T01", simulation={"delay": 15})
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline:
            active = runner.active(records.load(root)[0])
            if active:
                break
            time.sleep(0.05)
        check(len(active) == 1)
        check('"stopped"' in cli(root, "stop", active[0]["id"]))
        check(pending.result(timeout=6)["state"] == "stopped")
    check(not records.sessions(root))
    yield "P2"

    cli(root, "run", "F01", "--task", "T01", "--redo", "--effort", "high")
    check([r["module"] for r in records.load(root)[0]["runs"] if r["role"] == "review"] == ["SignalRx"])
    cli(root, "run", "F01", "--task", "T02")
    b, ds = records.load(root)
    view = dashboard.build_model(root, b, ds)
    check([r["review_tasks"] for r in view["reviews"]] == [["T02"], ["T01"]])
    check(all(len(r["report"]["findings"]) == 1 for r in view["reviews"]))
    check(len(records.sessions(root)) == 2 and (root / "Conductor.html").is_file())
    yield "P3"

    sessions = records.sessions(root)
    for task in ("T02", "T01"):
        cli(root, "run", "F01", "--task", task, "--redo")
    b, ds = records.load(root)
    check(all(r["resumed"] for r in b["runs"][-2:]))
    check(all(entry["id"] == records.sessions(root)[key]["id"] for key, entry in sessions.items()))
    check(b["runs"][-1]["requested"]["effort"] == "medium")
    check(len(dashboard.build_model(root, b, ds)["reviews"]) == 2)
    yield "P4"

    file = root / "work/SignalRx/SignalRx.c"
    atomic(file, read_text(file).replace("> 500U", ">= 500U"))
    check('"stale":true' in cli(root, "status"))
    cli(root, "review", "--files", "SignalRx/SignalRx.c")
    view = dashboard.build_model(root, *records.load(root))
    check(view["tasks"][0]["state"] == "changed")
    check(not view["reviews"][0]["report"]["findings"] and view["reviews"][2]["stale"])
    yield "P5"

    with Desk(root, delay=0.05) as desk, Console(desk, 0) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        try:

            def request(route, method="GET", payload=None):
                conn = HTTPConnection("127.0.0.1", server.server_port, timeout=6)
                try:
                    headers = {
                        "Origin": server.origin,
                        "X-Conductor": server.secret,
                        "Content-Type": "application/json",
                    }
                    conn.request(
                        method, route, body=json.dumps(payload) if payload else None, headers=headers
                    )
                    response = conn.getresponse()
                    check(response.status == 200)
                    return response.read().decode("utf-8")
                finally:
                    conn.close()

            check(server.secret in request("/"))
            check(json.loads(request("/api/state"))["project"] == "Offline")
            request(
                "/api/action", "POST", {"action": "chat", "nonce": "local01", "text": "현재 진행 상황"}
            )
            deadline = time.monotonic() + 6
            while time.monotonic() < deadline:
                last = json.loads(request("/api/state"))["messages"][-1]
                if last["state"] == "done":
                    break
                time.sleep(0.08)
            check(last["state"] == "done" and "SignalRx" in last["text"])
        finally:
            server.shutdown()
            thread.join()
    yield "P6"

    # Exercise new registration without starting background workers.
    local = Desk(root)
    count = len(records.load(root)[0]["runs"])
    local.action({"action": "chat", "nonce": "plan01", "text": "LightCtrl 모드 점검 작업 등록해줘"})
    check(local.talk())
    message = local.state()["messages"][-1]
    check(message["proposal"]["action"] == "plan")
    request_plan = {
        "action": "plan",
        "proposal": message["id"],
        "nonce": "plan02",
        "confirmed": True,
        "plan": message["proposal"]["plan"],
    }
    check(local.action(request_plan) == local.action(request_plan))
    b = records.load(root)[0]
    check(len(b["tasks"]) == 3 and len(b["runs"]) == count and not tickets.waiting(b))
    check(runner.run_one(root, "T03")["state"] == "done")
    check(not records.load(root)[0]["runs"][-1]["resumed"])
    yield "P7"

    # Force the synthetic model to edit a copy, then reject its mismatched session.
    name = "LightCtrl/LightCtrl.c"
    file = root / "work" / name
    previous = file.read_bytes()
    mapping = records.sessions(root)
    bad = runner.run_one(root, "T03", redo=True, simulation={"fix": "LightCtrl", "wrong_session": True})
    check(bad["state"] == "failed" and previous == file.read_bytes())
    view = local.compare({"run": bad["id"]})
    check(not view["reason"] and "MODE_AUTO_LIGHT" in view["files"][0]["diff"])
    local.action(
        {
            "action": "applyDraft",
            "nonce": "apply01",
            "confirmed": True,
            "run": bad["id"],
            "stamp": view["stamp"],
        }
    )
    b = records.load(root)[0]
    adoption = b["runs"][-1]
    check(adoption.get("draft_from") == bad["id"] and adoption["verification"] == "unverified")
    check((root / "results" / adoption["id"] / "before" / name).read_bytes() == previous)
    check("MODE_AUTO_LIGHT" in read_text(file) and records.sessions(root) == mapping)
    # A second writer must never replace an existing name on this filesystem.
    try:
        staging.place(file, b"fixture")
    except Problem:
        pass
    else:
        raise Problem("existing file was replaced")
    check("MODE_AUTO_LIGHT" in read_text(file))
    yield "P8"


def main():
    passed = []
    try:
        with tempfile.TemporaryDirectory(prefix="conductor-check-") as tmp:
            for code in offline(Path(tmp).resolve() / "예제 작업"):
                passed.append(code)
                print(code + " O", flush=True)
    except Exception:  # noqa: BLE001 - only emit the failing check number on this shared screen
        print(("P" + str(len(passed) + 1) if len(passed) < 8 else "CLEANUP") + " X")
        return 1
    print("OFFLINE OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
