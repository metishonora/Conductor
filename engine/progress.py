"""Small, best-effort Codex event history. Never store a CLI line or tool arguments."""

from __future__ import annotations

import threading
from contextlib import contextmanager
from datetime import datetime

from .common import Problem, atomic, decode, encode, now, tag

LIMIT = 64
TURNS = {
    "turn.started": "turn_started",
    "turn.completed": "turn_finished",
    "turn.failed": "turn_failed",
    "turn.aborted": "turn_failed",
    "turn.cancelled": "turn_failed",
}
TOOLS = {
    "command_execution": "command",
    "file_change": "file_change",
    "mcp_tool_call": "tool",
    "dynamic_tool_call": "tool",
    "collab_tool_call": "tool",
    "web_search": "search",
}
KINDS = (
    frozenset(TURNS.values())
    | {"message"}
    | {action + "_" + phase for action in TOOLS.values() for phase in ("started", "finished", "failed")}
)


def classify(line):
    """Treat all payload fields as private, including commentary and tool names."""
    if len(line) > 512 * 1024:
        return None
    try:
        event = decode(line.decode("utf-8-sig"))
    except (Problem, UnicodeError):
        return None
    if not isinstance(event, dict) or not isinstance(event.get("type"), str):
        return None
    kind = event["type"]
    if kind in TURNS:
        return TURNS[kind]
    item = event.get("item")
    if kind not in ("item.started", "item.completed") or not isinstance(item, dict):
        return None
    name = item.get("type")
    if name == "agent_message" and kind == "item.completed" and item.get("phase") == "commentary":
        return "message"
    if not isinstance(name, str) or name not in TOOLS:
        return None
    if kind == "item.started":
        return TOOLS[name] + "_started"
    failed = item.get("status") in ("failed", "declined") or (
        type(item.get("exit_code")) is int and item["exit_code"] != 0
    )
    return TOOLS[name] + ("_failed" if failed else "_finished")


def file_for(root, row):
    return root / "results" / (tag(row["id"]) + ".events.json")


@contextmanager
def capture(root, row):
    """One writer per run lease. Coalesce bursts off the pipe and board lock."""
    if row.get("progress_format") != "codex-v1":
        yield None
        return
    path = file_for(root, row)
    done = threading.Event()
    events = []

    def receive(line):
        nonlocal events
        kind = classify(line)
        if kind:
            seq = events[-1]["seq"] + 1 if events else 1
            # Publish immutable snapshots, never mutate an array while serializing it.
            events = (events + [{"seq": seq, "kind": kind, "time": now()}])[-LIMIT:]

    def publish():
        previous = None
        while True:
            closing = done.wait(0.2)
            current = events
            if current and current is not previous:
                try:
                    if path.parent.resolve() != path.parent or path.is_symlink():
                        return
                    atomic(path, encode({"started": row["started"], "events": current}) + "\n")
                    previous = current
                except (OSError, RuntimeError):
                    # A busy viewer cannot invalidate or repeat a model request.
                    pass
            if closing:
                return

    writer = threading.Thread(target=publish, daemon=True)
    writer.start()
    try:
        yield receive
    finally:
        done.set()
        writer.join()


def read(root, row):
    """Recheck the allowlist on disk too. Diagnostics cannot inject data into the console."""
    if row.get("progress_format") != "codex-v1":
        return []
    path = file_for(root, row)
    try:
        if not path.is_file() or path.is_symlink() or path.resolve() != path:
            return []
        with path.open("rb") as stream:
            raw = stream.read(16385)
        if len(raw) > 16384:
            return []
        data = decode(raw.decode("utf-8"))
        if not isinstance(data, dict) or data.get("started") != row["started"]:
            return []
        events = data["events"]
        if not isinstance(events, list) or len(events) > LIMIT:
            return []
        last = None
        for item in events:
            if (
                not isinstance(item, dict)
                or set(item) != {"seq", "kind", "time"}
                or type(item["seq"]) is not int
                or item["seq"] < 1
                or (last is not None and item["seq"] != last + 1)
                or item["kind"] not in KINDS
                or datetime.fromisoformat(item["time"]).isoformat(timespec="milliseconds")
                != item["time"]
            ):
                return []
            last = item["seq"]
        return events
    except (OSError, Problem, RuntimeError, ValueError, KeyError, TypeError, OverflowError):
        return []
