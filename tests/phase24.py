"""Loopback acceptance exercise. Only a fresh synthetic workspace and demo children."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import conductor
from engine import agents, process, records
from engine.common import atomic, encode, read_text
from engine.desk import Desk
from engine.server import Console


def check(ok):
    if not ok:
        raise AssertionError("unexpected synthetic result")


def task(data, tid):
    return next(t for t in data["tasks"] if t["id"] == tid)


class Client:
    def __init__(self, server):
        self.server = server
        self.serial = 0

    def request(self, action=None, *, etag=None, unchanged=False):
        headers = {"X-Conductor": self.server.secret}
        if etag:
            headers["If-None-Match"] = etag
        connection = HTTPConnection("127.0.0.1", self.server.server_port, timeout=8)
        try:
            if action:
                headers.update({"Content-Type": "application/json", "Origin": self.server.origin})
                connection.request("POST", "/api/action", encode(action).encode(), headers)
            else:
                connection.request("GET", "/api/state", headers=headers)
            response = connection.getresponse()
            if unchanged:
                check(response.status == 304 and not response.read())
                return None, response.getheader("ETag")
            check(response.status == 200)
            return json.loads(response.read()), response.getheader("ETag")
        finally:
            connection.close()

    def state(self):
        return self.request()[0]

    def submit(self, action, tids=(), **values):
        data = self.state()
        self.serial += 1
        return self.request(
            {
                "action": action,
                "tasks": list(tids),
                "nonce": f"phase24_{self.server.server_port}_{self.serial}",
                "stamps": {key: task(data, key)["stamp"] for key in tids},
                **values,
            }
        )[0]

    def until(self, condition):
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            data = self.state()
            if condition(data):
                return data
            time.sleep(0.04)
        raise AssertionError("state did not arrive")


@contextmanager
def serve(root):
    with Desk(root, delay=0.06) as desk, Console(desk, 0) as server:
        thread = threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
        )
        thread.start()
        try:
            yield Client(server)
        finally:
            server.shutdown()
            thread.join()


def exercise(root, samples):
    records.init(root, "Synthetic", "demo")
    conductor.sample(root, False)
    original = agents.call

    def model(root, settings, mode, run, packet, previous, simulation):
        check(mode == "demo")
        if run.get("task") and not previous:
            simulation = dict(simulation, delay=1.5, blocked=run["module"] == "LightCtrl")
        sid, report, actual = original(root, settings, mode, run, packet, previous, simulation)
        if simulation.get("blocked"):
            report.update(
                summary="LightCtrl은 만료 신호만 받아 500ms 경계값을 계산할 수 없어요.",
                remaining="만료 신호에 따른 조명 출력을 확인할까요?",
            )
        return sid, report, actual

    def sample(name, data):
        payload = json.dumps(data, ensure_ascii=False, indent=2)
        check("session_id" not in payload and "bool signal_expired" not in payload)
        check("PRIVATE-DIAGNOSTIC" not in payload)
        check("token" not in data and str(root) not in payload)
        for entry in records.sessions(root).values():
            check(entry["id"] not in payload)
        if samples:
            atomic(samples / (name + ".json"), payload + "\n")

    with patch.object(agents, "call", side_effect=model), serve(root) as client:
        client.submit("chat", text="SignalRx와 LightCtrl 경계값 점검 작업을 모듈별로 등록해줘.")
        result = client.until(lambda d: d["messages"][-1]["state"] == "done")["messages"][-1]
        plan = result["proposal"]["plan"]
        registered = client.submit("plan", proposal=result["id"], plan=plan, confirmed=True)
        ids = registered["registered"]
        check(ids == ["T03", "T04"])
        before, etag = client.request()
        by_module = {t["module"]: t["id"] for t in before["tasks"] if t["id"] in ids}
        light, signal = by_module["LightCtrl"], by_module["SignalRx"]
        check(len(before["tasks"]) == 4 and len({t["module"] for t in before["tasks"]}) == 2)
        check(not before["jobs"] and all(not t["history"] for t in before["tasks"]))
        client.request(etag=etag, unchanged=True)
        sample("registered", before)
        yield "A1-data"
        client.submit("run", ids, instruction="합성 입력의 경계값 확인", profile={"effort": "high"})
        client.request(etag=etag)
        pair = client.until(
            lambda d: all(
                task(d, key)["state"] == "running" and task(d, key)["history"][0]["events"]
                for key in ids
            )
        )
        for key in ids:
            run = task(pair, key)["history"][0]
            check(run["task"] == key and run["queued_at"] <= run["started"])
            check(run["requested"]["effort"] == "high" and run["events"][0]["kind"] == "turn_started")
            check(run["brief"]["files"] == [task(pair, key)["module"] + ".c"])
            check(not run["decisions"] and "report" not in run)
        sample("running", pair)
        yield "B1"
        blocked = client.until(
            lambda d: (
                task(d, light)["state"] == "blocked" and any(r["state"] == "done" for r in d["reviews"])
            )
        )
        check("500ms" in task(blocked, light)["blocker"])
        check(all(task(blocked, key)["state"] == "ready" for key in ("T01", "T02")))
        check([r["review_tasks"] for r in blocked["reviews"]] == [[signal]])
        sample("blocked", blocked)
        yield "A2-data"
        client.submit("run", [light], instruction="만료 신호에 따른 동작 확인")
        completed = client.until(
            lambda d: len(d["reviews"]) == 2 and all(r["state"] == "done" for r in d["reviews"])
        )
        last = task(completed, light)["history"][0]
        check(last["resumed"] and last["handoff_from"] == task(blocked, light)["history"][0]["id"])
        check(last["requested"]["effort"] == last["observed"]["effort"] == "medium")
        check(
            all(
                r["automatic"] and r["review_scope"] == "module" and r["current"]
                for r in completed["reviews"]
            )
        )
        check(
            all(
                r["report"]["unverified"] and len(r["report"]["findings"]) == 1
                for r in completed["reviews"]
            )
        )
        sample("reviewed", completed)
        yield "C1"
        client.submit("review", ids)
        integrated = client.until(
            lambda d: (
                len(d["reviews"]) == 3
                and d["reviews"][0]["state"] == "done"
                and any(m.get("run") == d["reviews"][0]["id"] for m in d["messages"])
            )
        )
        review = integrated["reviews"][0]
        check(
            review["review_scope"] == "integration"
            and not review["automatic"]
            and review["review_tasks"] == ids
        )
        check(all(r["current"] for r in integrated["reviews"]))
        sample("integrated", integrated)
        yield "C2"
        path = root / "work/SignalRx/SignalRx.c"
        atomic(path, read_text(path).replace("elapsed_ms > 500U", "elapsed_ms >= 500U"))
        stale = client.state()
        check(sum(r["stale"] for r in stale["reviews"]) == 2)
        check(all(r["stale"] == (signal in r["review_tasks"]) for r in stale["reviews"]))
        sample("changed", stale)
        yield "C3"
    with serve(root) as client:
        restored = client.state()
        check(restored["reviews"] == stale["reviews"] and not restored["jobs"])
        check(restored["profiles"] == stale["profiles"] and restored["messages"] == stale["messages"])
        check(task(restored, light)["history"] == task(stale, light)["history"])
        yield "R1-data"

        def interruptible(root, settings, mode, run, packet, previous, simulation):
            check(mode == "demo")
            if run.get("task"):
                simulation = dict(simulation, delay=12 if run["task"] == light else 1.5)
            return original(root, settings, mode, run, packet, previous, simulation)

        with patch.object(agents, "call", side_effect=interruptible):
            client.submit("run", ids, instruction="각 모듈의 현재 버전 확인")
            active = client.until(
                lambda d: all(
                    task(d, key)["state"] == "running" and task(d, key)["history"][0]["events"]
                    for key in ids
                )
            )
            client.submit("stop", run=task(active, light)["history"][0]["id"])
            stopped = client.until(
                lambda d: (
                    task(d, light)["state"] == "stopped"
                    and task(d, signal)["state"] == "done"
                    and len(d["reviews"]) == 4
                    and d["reviews"][0]["state"] == "done"
                )
            )
        first, second = (task(stopped, key)["history"][0] for key in (light, signal))
        check("report" not in first and first["state"] == "stopped")
        check(max(first["started"], second["started"]) < min(first["ended"], second["ended"]))
        empty = stopped["reviews"][0]
        check(empty["review_tasks"] == [signal] and not empty["report"]["findings"])
        check(empty["report"]["summary"] and empty["report"]["unverified"])
        check(empty["verification"] == "unverified")
        sample("stopped", stopped)
        client.submit("run", [light], instruction="중지한 작업만 계속")
        resumed = client.until(lambda d: task(d, light)["state"] == "done")
        run = task(resumed, light)["history"][0]
        check(run["resumed"] and run["handoff_from"] == last["id"])
        check(task(resumed, signal)["history"][0] == second)
        check(len(resumed["reviews"]) == 4)
        yield "B2"

        client.submit("run", [light], profile={"model": "sonnet"}, fresh=True)
        fresh = client.until(
            lambda d: (
                task(d, light)["state"] == "done" and task(d, light)["history"][0]["id"] != run["id"]
            )
        )
        new = task(fresh, light)["history"][0]
        check(not new["resumed"] and new["handoff_from"] == run["id"] and not new["events"])
        check(new["requested"]["driver"] == "claude")
        source = root / "work/LightCtrl/LightCtrl.c"
        before = source.read_bytes()
        sessions = records.sessions(root)
        for delay, reason in ((0, "JSON"), (15, "제한 시간")):
            # An isolated synthetic child writes to its staged copy, then fails.
            def invalid(exe, cwd, stdin, timeout, marker, log, *, on_line, delay=delay):
                script = """
import sys, time
from pathlib import Path
Path("LightCtrl.c").write_text("PRIVATE-DIAGNOSTIC")
print('{"type":"thread.started","thread_id":"synthetic-thread"}')
print('{"type":"turn.started"}', flush=True)
time.sleep(int(sys.argv[1]))
print('PRIVATE-DIAGNOSTIC')
"""
                return process.invoke(
                    [sys.executable, "-BS", "-c", script, str(delay)],
                    cwd,
                    "",
                    0.7 if delay else 5,
                    marker,
                    log,
                    on_line=on_line,
                )

            with patch.object(agents, "invoke", side_effect=invalid) as calls:
                prior_id = task(client.state(), light)["history"][0]["id"]
                client.submit("run", [light])
                failed = client.until(
                    lambda d, previous=prior_id: (
                        task(d, light)["state"] == "failed"
                        and task(d, light)["history"][0]["id"] != previous
                    )
                )
                check(reason in task(failed, light)["history"][0]["error"])
                check(calls.call_count == 1)
            check(source.read_bytes() == before and records.sessions(root) == sessions)
            check("report" not in task(failed, light)["history"][0] and len(failed["reviews"]) == 4)
        sample("failed", failed)
        yield "B3"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--samples", action="store_true", help="Export synthetic UI states under test-results/phase24"
    )
    args = parser.parse_args()
    folder = Path(__file__).resolve().parents[1] / "test-results/phase24" if args.samples else None
    with tempfile.TemporaryDirectory(prefix="conductor-24-") as tmp:
        for code in exercise(Path(tmp).resolve() / "한글 시험 폴더", folder):
            print(code + " O", flush=True)
