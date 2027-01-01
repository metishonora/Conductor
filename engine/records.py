"""One small, self-contained project per workspace. No daemon or database."""

from __future__ import annotations

import os
import re
import shlex
from contextlib import contextmanager
from pathlib import Path

from .common import (
    BASE,
    STAGES,
    Problem,
    atomic,
    decode,
    digest,
    label,
    lock,
    now,
    read_text,
    relative,
    require,
    snapshots,
    tag,
    version,
)
from . import links
from .settings import template

CHECKS = ("build", "sil")  # What a person can confirm outside Conductor.
WORK_ROLES = ("analysis", "implementation", "summary")


def render_md(title, body):
    # Only the fenced payload is authoritative. Escape backticks in text to keep a valid fence.
    import json

    data = json.dumps(body, ensure_ascii=False, indent=2).replace(chr(96), "\\u0060")
    return "# " + title + "\n\n" + chr(96) * 3 + "json\n" + data + "\n" + chr(96) * 3 + "\n"


def from_md(path):
    fence = chr(96) * 3
    parts = read_text(path).split(fence)
    require(
        len(parts) == 3 and parts[1].startswith("json\n") and not parts[2].strip(),
        f"{path.name} 읽을 수 없음 · JSON 블록을 확인하세요.",
    )
    return decode(parts[1][5:])


def init(root, project, mode, *, zsh=False):
    tag(project)
    require(mode in ("cli", "demo"), "작업 모드를 확인하세요.")
    require(
        not root.exists() or (root.is_dir() and not any(root.iterdir())),
        "빈 폴더를 지정하세요. 기존 자료는 유지했습니다.",
    )
    root.mkdir(parents=True, exist_ok=True)
    for name in ("work", "results", "specs", ".locks"):
        (root / name).mkdir()
    atomic(root / "config.toml", template(mode, zsh=zsh))
    instructions = read_text(BASE / "templates/CLAUDE.md")
    # Workspaces can also be nested below a separate, writable project folder.
    try:
        base = Path(os.path.relpath(BASE, root))
    except ValueError:
        base = BASE  # different Windows drive
    for name in ("conductor.py", "examples/F01.json"):
        instructions = instructions.replace("../" + name, shlex.quote((base / name).as_posix()))
    atomic(root / "CLAUDE.md", instructions)
    atomic(root / "sessions.json", "{}\n")
    links.prepare(root)
    atomic(root / "DECISIONS.md", render_md("확정된 결정", []))
    board = {
        "project": project,
        "mode": mode,
        "created": now(),
        "features": [],
        "tasks": [],
        "runs": [],
    }
    atomic(root / "BOARD.md", render_md(project + " 작업 현황", board))


def paths(task):
    return [task["module"] + "/" + p for p in task["files"] + task["context"]]


def normalize(spec, feature):
    require(
        isinstance(spec, dict)
        and set(spec)
        <= {
            "id",
            "module",
            "stage",
            "role",
            "goal",
            "accept",
            "files",
            "context",
            "source",
            "question",
        },
        "작업 양식에 허용되지 않은 항목이 있습니다.",
    )
    task = {"id": tag(spec.get("id")), "module": tag(spec.get("module")), "feature": feature}
    role = spec.get("role", "implementation")
    require(role in WORK_ROLES, "작업 역할을 확인하세요.")
    task["role"] = role
    task["stage"] = spec.get("stage", {"implementation": 5, "analysis": 1, "summary": 6}[role])
    require(type(task["stage"]) is int and 1 <= task["stage"] <= len(STAGES), "단계 번호는 1~8입니다.")
    for key in ("goal", "accept", "source"):
        task[key] = label(spec.get(key), key)
    task["question"] = label(spec["question"]) if spec.get("question") else ""
    for key in ("files", "context"):
        values = spec.get(key, [])
        require(isinstance(values, list), key + " 배열이 필요합니다.")
        task[key] = [relative(p) for p in values]
    distinct = {p.casefold() for p in paths(task)}
    require(
        task["files"] and len(distinct) == len(paths(task)),
        "대상 파일을 하나 이상 지정하고 중복을 제거하세요.",
    )
    return task


def add_plan(root, b, plan):
    require(
        isinstance(plan, dict)
        and set(plan) == {"id", "title", "tasks"}
        and isinstance(plan["tasks"], list)
        and plan["tasks"],
        "기능에 id, title, tasks가 필요합니다.",
    )
    feature = tag(plan["id"])
    require(all(f["id"].lower() != feature.lower() for f in b["features"]), "이미 등록된 기능입니다.")
    title = label(plan["title"], "기능 이름", 150)
    tasks = [normalize(t, feature) for t in plan["tasks"]]
    ids = [t["id"].lower() for t in b["tasks"] + tasks]
    require(len(set(ids)) == len(ids), "작업 ID는 작업 공간 내에서 고유해야 합니다.")
    modules = {t["module"] for t in b["tasks"] + tasks}
    require(len({m.lower() for m in modules}) == len(modules), "모듈명의 대소문자를 통일하세요.")
    names = {name.casefold() for t in b["tasks"] + tasks for name in paths(t)}
    for name in names:
        parents = Path(name).parents
        require(
            not any(p.as_posix().casefold() in names for p in parents),
            "파일과 같은 이름의 하위 폴더를 사용할 수 없습니다.",
        )
    missing_folders = set()
    for t in tasks:
        folder = root / "work" / t["module"]
        require(
            (root / "work").resolve() == root / "work" and folder.resolve() == folder,
            "외부 폴더 연결은 사용할 수 없습니다.",
        )
        if folder.exists():
            snapshots(root, paths(t), allow_missing=True)
        else:
            missing_folders.add(folder)
    created = []
    try:
        for folder in sorted(missing_folders):
            folder.mkdir()
            created.append(folder)
    except OSError:
        for folder in reversed(created):
            try:
                folder.rmdir()
            except OSError:
                pass
        raise
    added = {"id": feature, "title": title}
    if b.get("release"):
        added["release"] = b["release"]
    b["features"].append(added)
    b["tasks"].extend(tasks)


def decisions_for(ds, t):
    from .basis import applies

    return [d for d in ds if applies(d, t)]


def decide(root, b, ds, key, answer, source, targets, replaces=None, *, link=None):
    tag(key)
    require(all(d["id"] != key for d in ds), "결정 번호가 이미 있습니다.")
    require(
        isinstance(targets, list)
        and (targets or link is not None)
        and set(targets) <= {t["id"] for t in b["tasks"]}
        and len(set(targets)) == len(targets),
        "확인한 영향 작업 ID를 중복 없이 지정하세요.",
    )
    if replaces:
        old = next((d for d in ds if d["id"] == replaces), None)
        require(
            old
            and old.get("link") == link
            and set(old["tasks"]) <= set(targets)
            and not any(d["replaces"] == replaces for d in ds),
            "대체할 최신 결정과 기존 영향 범위를 확인하세요.",
        )
    ds.append(
        {
            "id": key,
            "answer": label(answer),
            "source": label(source),
            "tasks": targets,
            **({"link": link} if link is not None else {}),
            "replaces": replaces,
            "time": now(),
        }
    )
    atomic(root / "DECISIONS.md", render_md("확정된 결정", ds))


def current_decisions(ds, t):
    relevant = decisions_for(ds, t)
    replaced = {d["replaces"] for d in relevant}
    return [d for d in relevant if d["id"] not in replaced]


def latest(b, task):
    return next((r for r in reversed(b["runs"]) if r.get("task") == task["id"]), None)


def needs_files(b, task):
    return any(f["id"] == task["feature"] and f.get("requires_files") for f in b["features"])


def status(root, b, ds, task):
    from . import basis

    run = latest(b, task)
    active = current_decisions(ds, task)
    if task.get("basis") and (not run or run["state"] != "running"):
        if basis.stale(root, b, task):
            return "changed" if run else "unreadable"
        if basis.pending(ds, task):
            return "question"
    if not run and task["question"] and not active:
        return "question"
    if (
        needs_files(b, task)
        and (not run or run["state"] != "running")
        and any(x is None for x in snapshots(root, paths(task), True).values())
    ):
        return "missing"
    if not run:
        return "ready"
    if run.get("superseded") and run["state"] == "failed":
        return "changed"
    if run["state"] in ("running", "interrupted", "stopped", "failed"):
        return run["state"]
    if run["decisions"] != [d["id"] for d in active]:
        return "changed"
    if version(snapshots(root, paths(task), True)) != run["version"]:
        return "changed"
    if run["state"] == "blocked":
        return "blocked"
    if verdict(run) == "failed":
        return "test_failed"
    return "done"


def verdict(run):
    """Combine direct evidence for this run, retaining the original worker report separately."""
    from .verify import verdict as judged

    return judged(run.get("auto") or {}, run.get("checked")) or run["verification"]


def check(root, b, ds, task, body):
    """Record the person's own build or SIL result on the files exactly as they are now."""
    row = latest(b, task)
    require(
        task["role"] == "implementation"
        and row
        and row["id"] == body.get("run")
        and status(root, b, ds, task) in ("done", "test_failed"),
        "결과가 바뀌었습니다. 현재 작업을 확인하세요.",
    )
    found = {k: body.get(k) for k in CHECKS}
    note = body.get("note") or ""
    if any(found.values()):
        row["checked"] = {**found, "note": label(note, "메모", 2000) if note else "", "time": now()}
        validate_check(row)
    else:
        row.pop("checked", None)
    if row.get("auto", {}).get("t32") == "passed":
        from .verify import settle

        settle(b, task)


def validate_check(row):
    data = row["checked"]
    require(
        isinstance(data, dict)
        and set(data) == {*CHECKS, "note", "time"}
        and row["state"] == "done"
        and row["role"] == "implementation"
        and all(data[k] in (None, "passed", "failed") for k in CHECKS)
        and any(data[k] for k in CHECKS)
        and isinstance(data["note"], str)
        and len(data["note"]) <= 2000,
        "직접 확인한 결과의 형식을 확인하세요.",
    )
    label(data["time"])


def reportfile(root, run):
    return root / "results" / (tag(run["id"]) + ".md")


def write_report(root, run, payload):
    atomic(
        reportfile(root, run),
        render_md(run["id"] + " · " + run["role"], {"run": run["id"], "report": payload}),
    )


def get_report(root, run):
    data = from_md(reportfile(root, run))
    require(
        isinstance(data, dict) and data.get("run") == run["id"] and isinstance(data.get("report"), dict),
        run["id"] + " 결과 읽을 수 없음",
    )
    require(digest(data["report"]) == run.get("report_hash"), run["id"] + " 결과 내용 불일치")
    return data["report"]


def lease(root, job):
    return lock(root / ".locks" / (tag(job) + ".lock"), wait=False)


def recover(root, board):
    changed = False
    for r in board["runs"]:
        if r["state"] != "running":
            continue
        with lease(root, r["id"]) as free:
            if free:
                from .publication import recover_run

                recover_run(root, board, r)
                changed = True
    return changed


def validate_artifacts(row, task, by_id):
    """A damaged journal must never authorize recovery outside this task's manifest."""

    def hashes(data, keys, nullable=True):
        return (
            isinstance(data, dict)
            and set(data) == keys
            and all(
                (nullable and v is None) or (isinstance(v, str) and re.fullmatch(r"[a-f0-9]{64}", v))
                for v in data.values()
            )
        )

    declared = set(paths(task))
    allowed = (
        {task["module"] + "/" + name for name in task["files"]}
        if task["role"] == "implementation"
        else set()
    )
    if "stage_id" in row:
        tag(row["stage_id"])
    if any(k in row for k in ("publication", "draft", "stage_id")):
        require(hashes(row.get("before"), declared), "실행 전 파일 목록을 확인하세요.")
    if "draft" in row:
        draft = row["draft"]
        names = set(draft["files"])
        require(
            draft["state"] in ("available", "applied", "discarded")
            and names
            and names <= allowed
            and hashes(draft["files"], names, False),
            "보관한 변경본의 파일 목록을 확인하세요.",
        )
    if "draft_from" in row:
        source = by_id.get(row["draft_from"])
        require(
            row.get("manual") and source and source["task"] == task["id"] and source.get("draft"),
            "변경본의 실행 번호를 확인하세요.",
        )
    if "publication" in row:
        intent = row["publication"]
        changed = intent["paths"]
        require(
            isinstance(changed, list)
            and set(changed) <= allowed
            and len(changed) == len(set(changed))
            and hashes(intent["after"], declared)
            and set(changed) == {k for k in declared if row["before"][k] != intent["after"][k]}
            and intent["outcome"] in ("done", "blocked")
            and intent["verification"] in ("passed", "failed", "unverified")
            and intent["state"]
            in ("applying", "unchanged", "applied", "partial", "conflict", "unknown"),
            "적용 기록과 대상 파일을 확인하세요.",
        )


def validate_review(row, index):
    """Check the stored linkage before it can influence a dispatch or a correction."""
    require(
        isinstance(row["files"], list) and row["files"] and type(row["automatic"]) is bool,
        "리뷰 형식을 확인하세요.",
    )
    modules = set()
    for path in row["files"]:
        mod, _, file = path.partition("/")
        modules.add(tag(mod))
        relative(file)
    require(row["modules"] == sorted(modules), "리뷰 대상 모듈을 확인하세요.")
    scope = row.get("review_scope")
    if scope is not None:
        require(
            (scope == "module" and len(modules) == 1)
            or (scope == "legacy" and len(modules) > 1)
            or (scope == "integration" and len(modules) > 1 and not row["automatic"]),
            "리뷰 범위와 대상 모듈이 다릅니다.",
        )
    targets = row.get("review_tasks")
    if targets is not None:
        require(
            isinstance(targets, list)
            and targets
            and len(targets) == len(set(targets))
            and all(
                key in index
                and row.get("feature") in (None, index[key]["feature"])
                and (scope is None or set(paths(index[key])).intersection(row["files"]))
                for key in targets
            ),
            "리뷰 대상 작업을 확인하세요.",
        )


def load(root):
    b = from_md(root / "BOARD.md")
    ds = from_md(root / "DECISIONS.md")
    require(
        isinstance(b, dict) and b.get("mode") in ("demo", "cli") and isinstance(ds, list),
        "기록 형식이 다릅니다.",
    )
    tag(b["project"])
    for key in ("tasks", "runs", "features"):
        require(
            isinstance(b.get(key), list) and all(isinstance(x, dict) for x in b[key]),
            "작업 목록을 읽을 수 없습니다.",
        )
        keys = [tag(x.get("id")) for x in b[key]]
        require(len(keys) == len(set(keys)), "기록 ID가 중복됩니다.")
    for f in b["features"]:
        require(type(f.get("requires_files", False)) is bool, "파일 준비 조건을 확인하세요.")
        label(f["title"], "기능 이름", 150)
    from .areas import validate as validate_areas

    validate_areas(b)
    seen = set()
    for d in ds:
        tag(d["id"])
        require(
            d["id"] not in seen and (d["replaces"] is None or d["replaces"] in seen),
            "결정 번호 또는 대체 관계가 잘못됐습니다.",
        )
        seen.add(d["id"])
        label(d["time"])
        label(d["answer"])
        label(d["source"])
        require(
            isinstance(d["tasks"], list)
            and (d["tasks"] or d.get("link"))
            and set(d["tasks"]) <= {t["id"] for t in b["tasks"]},
            "결정의 작업 번호를 확인하세요.",
        )
    for t in b["tasks"]:
        require(
            {k: v for k, v in t.items() if k != "basis"}
            == normalize(
                {k: v for k, v in t.items() if k not in ("feature", "basis")}, tag(t["feature"])
            ),
            "작업 형식 오류",
        )
        require(t["feature"] in [f["id"] for f in b["features"]], "기능 ID가 일치하지 않습니다.")
    index = {t["id"]: t for t in b["tasks"]}
    by_id = {}
    for r in b["runs"]:
        label(r["started"])
        if r["ended"] is not None:
            label(r["ended"])
        require(r["verification"] in ("unverified", "passed", "failed"), "알 수 없는 검증 상태입니다.")
        if "checked" in r:
            validate_check(r)
        if "auto" in r:
            left = r["auto"].get("left", 0)
            require(
                r["role"] == "implementation"
                and set(r["auto"]) <= {"build", "sil", "t32", "left"}
                and all(v in ("passed", "failed") for k, v in r["auto"].items() if k != "left")
                and type(left) is int
                and left >= 0,
                "자동 검증 결과의 형식을 확인하세요.",
            )
        require(
            isinstance(r["requested"], dict)
            and all(label(r["requested"][k]) for k in ("model", "effort", "driver", "alias")),
            "요청 설정을 확인하세요.",
        )
        if r["role"] == "review":
            validate_review(r, index)
            label(r["version"])
            label(r["module"])
        else:
            t = index[r["task"]]
            require(
                r["module"] == t["module"]
                and r["feature"] == t["feature"]
                and r["role"] == t["role"]
                and r["modules"] == [t["module"]]
                and isinstance(r["decisions"], list)
                and set(r["decisions"]) <= seen,
                "작업과 실행 기록이 일치하지 않습니다.",
            )
            if "brief" in r:
                brief = r["brief"]
                require(isinstance(brief, dict), "요청 요약을 확인하세요.")
                for key in ("goal", "accept", "source"):
                    label(brief[key], key)
                for key in ("files", "context"):
                    require(isinstance(brief[key], list), "요청 파일 목록을 확인하세요.")
                    for name in brief[key]:
                        relative(name)
            if r.get("handoff_from") is not None:
                previous = by_id.get(r["handoff_from"])
                require(
                    previous
                    and previous.get("task") == t["id"]
                    and previous["state"] in ("done", "blocked"),
                    "작업 인계 기록을 확인하세요.",
                )
            validate_artifacts(r, t, by_id)
            if r["state"] in ("done", "blocked"):
                label(r["version"])
        require(
            r.get("state") in ("running", "done", "failed", "blocked", "interrupted", "stopped"),
            "실행 상태를 읽을 수 없습니다.",
        )
        by_id[r["id"]] = r
    from .basis import check_board
    from .tickets import validate
    from .verify import restore_coverage, validate as validate_checks

    check_board(b, ds)
    validate(b)
    validate_checks(b)
    restore_coverage(b)
    return b, ds


def save(root, b):
    atomic(root / "BOARD.md", render_md(b["project"] + " 작업 현황", b))


@contextmanager
def transaction(root):
    require(
        (root / "BOARD.md").is_file()
        or (
            (root / "DECISIONS.md").is_file() and (root / ".locks").is_dir() and (root / "work").is_dir()
        ),
        "작업 공간을 찾을 수 없습니다. init 또는 demo부터 실행하세요.",
    )
    with lock(root / ".locks" / "board.lock"):
        try:
            b, ds = load(root)
        except (KeyError, TypeError, ValueError, Problem, AttributeError) as e:
            from .dashboard import damaged

            damaged(root)
            raise Problem("BOARD.md 또는 DECISIONS.md 읽을 수 없음 · 원본을 유지했습니다.") from e
        if recover(root, b):
            save(root, b)
        yield b, ds


def sessions(root):
    # The board still pins the ID of any previous successful run.
    # Missing mappings can only be re-established via an explicit fresh start.
    if not (root / "sessions.json").exists():
        return {}
    data = decode(read_text(root / "sessions.json"))
    require(
        isinstance(data, dict)
        and all(
            isinstance(v, dict) and isinstance(v.get("id"), str) and isinstance(v.get("run"), str)
            for v in data.values()
        ),
        "sessions.json 읽을 수 없음 · 세션을 임의로 고르지 않습니다.",
    )
    return data
