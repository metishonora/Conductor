"""Reserve under the workspace lock, release it during model work, then merge by run ID."""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack

from . import agents, areas, guides, publication, specs, staging, tickets
from .common import (
    LEVELS,
    Problem,
    atomic,
    digest,
    directory,
    encode,
    label,
    now,
    require,
    snapshots,
    version,
)
from .process import failure, log_file, stop_file
from .records import (
    current_decisions,
    get_report,
    latest,
    lease,
    needs_files,
    paths,
    save,
    sessions,
    status,
    transaction,
    write_report,
)
from .settings import Settings


def tasks_for(b, feature):
    tasks = [t for t in b["tasks"] if t["feature"] == feature]
    require(tasks, "등록된 기능이 없습니다.")
    return tasks


def review_files(tasks):
    return sorted({p for t in tasks if t["role"] == "implementation" for p in paths(t)})


def active(b):
    return [r for r in b["runs"] if r["state"] == "running"]


def task_key(b, t, driver):
    return "/".join([b["project"], t["feature"], t["module"], t["role"], driver])


def session_hint(root, b, t, driver, links):
    key = task_key(b, t, driver)
    old = "/".join([b["project"], t["module"], t["role"], driver])
    entry = links.get(key)
    prior = next(
        (
            r
            for r in reversed(b["runs"])
            if r.get("session_key") == key and r["state"] in ("blocked", "done")
        ),
        None,
    )
    if not prior and not entry:
        return "legacy" if old in links else "new"
    if (
        not entry
        or not prior
        or entry["run"] != prior["id"]
        or prior.get("session_binding") != digest([key, entry["id"]])
    ):
        return "broken"
    if staging.occupied(root, prior):
        return "isolated"
    return "resume"


def previous_session(root, b, t, driver, fresh):
    key = task_key(b, t, driver)
    data = sessions(root)
    previous = next(
        (
            r
            for r in reversed(b["runs"])
            if r.get("session_key") == key and r["state"] in ("done", "blocked")
        ),
        None,
    )
    if fresh or not previous:
        require(
            fresh or key not in data, "이전 세션 기록이 불일치합니다. 확인 후 --fresh를 사용하세요."
        )
        return key, None
    entry = data.get(key)
    require(
        isinstance(entry, dict) and entry.get("run") == previous["id"],
        "연결된 세션 ID가 없거나 다릅니다. 복구하거나 --fresh로 새 세션을 지정하세요.",
    )
    sid = agents.checked_session(entry.get("id"))
    require(
        previous.get("session_binding") == digest([key, sid]),
        "세션과 실행 기록의 연결이 다릅니다. 임의로 재개하지 않습니다.",
    )
    if staging.occupied(root, previous):
        return key, None
    return key, sid


def commit(root, b, ds):
    from .dashboard import render

    save(root, b)
    render(root, b, ds)


def reserve(root, b, stack, request, **fields):
    require(len(active(b)) < 2, "두 작업이 이미 실행 중입니다. 완료 후 다시 요청하세요.")
    number = len(b["runs"]) + 1
    rid = f"{'R' if fields['role'] == 'review' else 'W'}{number:04d}"
    require(
        not any(r["id"] == rid for r in b["runs"])
        and not (root / "results" / (rid + ".md")).exists()
        and not staging.archive(root, rid).exists(),
        "실행 번호 충돌 · 기존 결과를 확인하세요.",
    )
    require(stack.enter_context(lease(root, rid)), "실행 번호가 이미 사용 중입니다.")
    row = {
        "id": rid,
        "requested": request,
        "observed": None,
        "started": now(),
        "ended": None,
        "state": "running",
        "verification": "unverified",
        "error": "",
        "resumed": False,
        **fields,
    }
    b["runs"].append(row)
    return row


def stop(root, rid):
    marker = stop_file(root, rid)
    with transaction(root) as (b, _):
        row = next((r for r in b["runs"] if r["id"] == rid), None)
        require(
            row and row["state"] == "running",
            "실행 중인 번호를 지정하세요. status에서 확인할 수 있습니다.",
        )
        atomic(marker, rid + "\n")
    # The owner is the only process allowed to end a child or commit its result.
    deadline = time.monotonic() + 7
    while time.monotonic() < deadline:
        with transaction(root) as (b, _):
            row = next(r for r in b["runs"] if r["id"] == rid)
            if row["state"] != "running":
                return summary_of(row)
        time.sleep(0.1)
    raise Problem("중지를 요청했지만 종료가 확인되지 않았습니다. status와 잔여 프로세스를 확인하세요.")


def summary_of(run):
    return {k: run[k] for k in ("id", "feature", "module", "role", "state", "verification", "error")}


def update_session(root, run, sid):
    data = sessions(root)
    key = run["session_key"]
    require(
        not any(k != key and v.get("id") == sid for k, v in data.items()),
        "다른 모듈이나 역할과 세션 ID가 겹칩니다.",
    )
    run["session_binding"] = digest([key, sid])
    previous = data.get(key)
    data[key] = {"run": run["id"], "id": sid}
    if previous:
        data[key]["prior"] = {k: previous[k] for k in ("run", "id")}
    atomic(root / "sessions.json", encode(data) + "\n")


def changed_files(run, current):
    return [p for p, item in current.items() if (item["hash"] if item else None) != run["before"][p]]


def outside_scope(root, task):
    """Detect out-of-scope changes in a staging folder without reading unrelated source."""
    folder = directory(root, task["module"])
    allowed = set(task["files"]) if task["role"] == "implementation" else set()
    entries = {}
    for path in folder.rglob("*"):
        name = path.relative_to(folder).as_posix()
        require(not path.is_symlink() and path.resolve() == path, "작업 폴더에 외부 연결이 있습니다.")
        if not path.is_dir() and name not in allowed:
            stat = path.stat()
            entries[name] = [stat.st_size, stat.st_mtime_ns, stat.st_ino]
    return digest(entries)


def dispatch(root, settings, mode, run, packet, previous, simulation):
    with ExitStack() as stack:
        stage = None
        try:
            isolated = mode == "cli" or run.get("ticket") or (simulation or {}).get("fix")
            if isolated and run["role"] != "review":
                stage = stack.enter_context(staging.prepare(root, run, packet["task"]))
                run = dict(run, _cwd=stage / "work" / run["module"])
            result = agents.call(root, settings, mode, run, packet, previous, simulation)
            error = None
        except Problem as exc:
            result, error = None, str(exc)
        except (OSError, KeyError, ValueError, TypeError):
            result, error = None, "응답 형식이나 로컬 파일을 확인하세요."
        return finish(root, run, result, error, stage, previous)


def finish(root, run, result, error, stage, previous):
    with transaction(root) as (b, ds):
        row = next(x for x in b["runs"] if x["id"] == run["id"])
        require(row["state"] == "running", "실행 상태가 바뀌었습니다. 중복 결과를 적용하지 않습니다.")
        row["ended"] = now()
        stopping = stop_file(root, row["id"]).exists()
        if row["role"] != "review":
            task = next(t for t in b["tasks"] if t["id"] == row["task"])
            if stage:
                staging.capture(root, row, task, stage)
            try:
                if stage:
                    row["extras"] = staging.extras(stage, task)
                    require(not row["extras"], "등록하지 않은 파일이 생성되어 적용하지 않았습니다.")
                    require(
                        not row.get("draft_incomplete"),
                        "변경본을 모두 보관할 수 없어 임시 폴더를 유지했습니다.",
                    )
                current = snapshots(root, paths(task), True)
                row["changed"] = [] if stage else changed_files(row, current)
                if stage:
                    changed_on_disk = changed_files(row, current)
                    changed_decision = row["decisions"] != [
                        d["id"] for d in current_decisions(ds, task)
                    ]
                    if changed_on_disk or changed_decision:
                        row["superseded"] = True
                    require(not changed_on_disk, "실행 중 원본이 변경되어 덮어쓰지 않았습니다.")
                    require(not changed_decision, "실행 중 적용할 결정이 바뀌어 원본을 유지했습니다.")
                    original = current
                    current = staging.collect(stage, task, row["before"])
                    proposed = changed_files(row, current)
                    if not error and result[1]["state"] == "blocked":
                        current = original
                        proposed = []
                    row["changed"] = proposed
            except (OSError, Problem) as exc:
                error = error or (
                    str(exc) if isinstance(exc, Problem) else "작업 후 파일을 확인할 수 없습니다."
                )
            if stage:
                # Capture metadata must survive a crash before the publication journal.
                row["changed"] = []
                save(root, b)
                if not row.get("stage_retained") and not staging.cleanup(
                    stage / "work" / task["module"]
                ):
                    row["stage_retained"] = True
                if not error:
                    row["changed"] = proposed
        if stopping:
            if stage:
                row["changed"] = []
            row.update(
                state="stopped",
                error="사용자 요청으로 중지했습니다. 다시 시작하기 전에 변경 파일을 확인하세요.",
            )
            commit(root, b, ds)
            return summary_of(row)
        try:
            require(not error, error)
            sid, report, actual = result
            row["observed"] = actual
            require(
                all(
                    not actual[field] or actual[field] == row["requested"][field]
                    for field in ("model", "effort")
                ),
                "CLI 응답의 모델 또는 강도가 요청과 다릅니다. 실제 적용값을 확인하세요.",
            )
            if previous is None:
                require(
                    not any(
                        r.get("session_fingerprint") == digest(sid)
                        or (
                            "session_binding" in r
                            and r["session_binding"] == digest([r["session_key"], sid])
                        )
                        for r in b["runs"]
                    ),
                    "새 세션 요청에 기존 작업 ID가 반환되었습니다.",
                )
            row["session_fingerprint"] = digest(sid)
            if row["role"] == "review":
                row["state"] = "done"
                row["report_hash"] = digest(report)
                write_report(root, row, report)
            else:
                require(
                    outside_scope(root, task) == row["scope"],
                    "담당 범위 밖의 파일이 바뀌었습니다. 결과 확정을 보류합니다.",
                )
                require(
                    report["state"] != "done"
                    or all(item and item["text"].strip() for item in current.values()),
                    "완료 보고에 필요한 파일이 없거나 비어 있습니다.",
                )
                allowed = (
                    [task["module"] + "/" + f for f in task["files"]]
                    if task["role"] == "implementation"
                    else []
                )
                require(
                    set(row["changed"]) <= set(allowed),
                    "읽기 전용 입력이 변경되었습니다. 작업 폴더를 확인하세요.",
                )
                session_map = sessions(root)
                require(
                    not any(
                        k != row["session_key"] and entry["id"] == sid
                        for k, entry in session_map.items()
                    ),
                    "다른 모듈의 세션 ID와 겹칩니다.",
                )
                if previous:
                    require(
                        session_map.get(row["session_key"], {}).get("id") == previous,
                        "실행 도중 세션 정보가 바뀌었습니다.",
                    )
                if stage and row["changed"]:
                    require(
                        row.get("draft", {}).get("files")
                        == {p: current[p]["hash"] for p in row["changed"]},
                        "작업 중 사본이 바뀌었습니다. 보관본을 확인하세요.",
                    )
                publication.begin(root, b, row, report, current, row["changed"], sid)
                write_report(root, row, report)
                update_session(root, row, sid)
                if stage:
                    staging.publish(root, row, task, original, current)
                publication.complete(b, row)
        except (Problem, OSError) as exc:
            failure(log_file(root, row["id"]), "storage" if isinstance(exc, OSError) else "conflict")
            message = (
                str(exc) if isinstance(exc, Problem) else "결과 저장 실패 · 실행 번호를 확인하세요."
            )
            if row["role"] == "review":
                row.update(state="failed", verification="unverified", error=message)
            else:
                publication.fail(root, row, task, message)
        commit(root, b, ds)
        if row.get("draft", {}).get("state") == "applied":
            staging.remove_draft(root, row)
        summary = summary_of(row)
        if row["state"] in ("done", "blocked"):
            summary["summary"] = report["summary"]
            if row["role"] == "review":
                summary["findings"] = {
                    level: sum(f["severity"] == level for f in report["findings"]) for level in LEVELS
                }
            else:
                summary["changed"] = row["changed"]
                if row["verification"] == "failed":
                    summary["evidence"] = report["evidence"]
                if row["state"] == "blocked":
                    summary["remaining"] = report["remaining"]
        return summary


def run_one(
    root,
    tid,
    overrides=None,
    *,
    live=False,
    redo=False,
    fresh=False,
    instruction=None,
    simulation=None,
    ticket=None,
):
    with ExitStack() as stack:
        with transaction(root) as (b, ds):
            mode = b["mode"]
            t = next((t for t in b["tasks"] if t["id"] == tid), None)
            require(t, "작업이 없습니다.")
            settings = Settings(root)
            request = settings.resolve(t["role"], t["module"], overrides)
            settings.preflight(mode, live, request)
            state = status(root, b, ds, t)
            require(state != "question", "먼저 담당자 답변을 확정하세요.")
            require(state != "running", "해당 작업은 실행 중입니다.")
            require(state != "missing", "모듈 폴더에 대상 파일을 준비하세요.")
            require(state == "ready" or redo, "기존 작업 재실행은 --redo로 지정하세요.")
            require(
                not any(t["module"] in r["modules"] for r in active(b) if r["role"] != "review"),
                "같은 모듈에서 작업을 실행 중입니다.",
            )
            key, prev = previous_session(root, b, t, request["driver"], fresh)
            data = snapshots(root, paths(t), True)
            for file in t["context"] + (
                [] if t["role"] == "implementation" and not needs_files(b, t) else t["files"]
            ):
                require(data[t["module"] + "/" + file] is not None, "읽을 파일이 없습니다 · " + file)
            handoff = None
            prior = next(
                (
                    r
                    for r in reversed(b["runs"])
                    if r.get("task") == tid and r["state"] in ("done", "blocked")
                ),
                None,
            )
            if prior:
                handoff = get_report(root, prior)
                agents.validate(handoff)
            packet = agents.worker_input(
                t,
                ds,
                handoff,
                guides.compose(root, t["role"], areas.of_task(b, t)),
                specs.for_task(root, b, t),
            )
            if instruction is not None:
                instruction = label(instruction, "추가 지시")
                packet["instruction"] = instruction
            last = latest(b, t)
            if last:
                packet["previous_run"] = {
                    k: last.get(k)
                    for k in ("id", "state", "verification", "error", "changed", "decisions", "version")
                }
                packet["previous_run"]["status"] = state
                packet["handoff_from"] = prior["id"] if prior else None
            expected = tickets.stamp(root, b, ds, t, data) if ticket else None
            r = reserve(
                root,
                b,
                stack,
                request,
                task=tid,
                module=t["module"],
                modules=[t["module"]],
                feature=t["feature"],
                role=t["role"],
                session_key=key,
                resumed=bool(prev),
                instruction=instruction,
                guide=guides.fingerprint(root, t["role"], areas.of_task(b, t)),
                scope=outside_scope(root, t),
                changed=[],
                decisions=[d["id"] for d in packet["decisions"]],
                before={p: v["hash"] if v else None for p, v in data.items()},
            )
            if mode == "cli" or ticket or (simulation or {}).get("fix"):
                r["stage_id"] = r["id"]
                if prev:
                    prior_run = next(
                        item
                        for item in reversed(b["runs"])
                        if item.get("session_key") == key and item["state"] in ("done", "blocked")
                    )
                    r["stage_id"] = prior_run.get("stage_id", r["id"])
                elif not fresh:
                    r["session_notice"] = session_hint(root, b, t, request["driver"], sessions(root))
            if ticket:
                tickets.attach(b, ticket, r, expected)
            commit(root, b, ds)
        return dispatch(root, settings, mode, r, packet, prev, simulation)


def review(
    root,
    feature=None,
    *,
    files=None,
    live=False,
    automatic=False,
    overrides=None,
    simulation=None,
    ticket=None,
):
    with ExitStack() as stack:
        with transaction(root) as (b, ds):
            tasks = tasks_for(b, feature) if feature else []
            if automatic:
                require(feature and not files, "자동 리뷰에는 기능 번호가 필요합니다.")
                impl = [t for t in tasks if t["role"] == "implementation"]
                if not impl or not all(status(root, b, ds, t) == "done" for t in impl):
                    return None
                for t in impl:
                    agents.validate(get_report(root, latest(b, t)))
            selected = sorted(set(files or review_files(tasks)))
            require(selected, "검토할 파일 또는 구현 작업이 없습니다.")
            if files and feature:
                require(
                    set(files) <= {p for t in tasks for p in paths(t)},
                    "기능에 속하지 않은 파일입니다.",
                )
            snapshot = snapshots(root, selected)
            require(all(v["text"].strip() for v in snapshot.values()), "빈 파일은 검토할 수 없습니다.")
            rev = version(snapshot)
            if automatic:
                # Hash the same bytes that will go to the reviewer, even if a file changed
                # between the earlier readiness check and capturing this snapshot.
                for t in impl:
                    require(
                        version({p: snapshot[p] for p in paths(t)}) == latest(b, t)["version"],
                        "최종 파일이 변경되었습니다. 자동 리뷰를 보류합니다.",
                    )
            if automatic and any(
                r.get("automatic") and r["feature"] == feature and r["version"] == rev
                for r in b["runs"]
            ):
                return None
            modules = sorted({f.split("/")[0] for f in selected})
            settings = Settings(root)
            request = settings.resolve("review", modules[0] if len(modules) == 1 else None, overrides)
            settings.preflight(b["mode"], live, request)
            owners = {areas.of_task(b, t) for t in b["tasks"] if t["module"] in modules}
            owner = owners.pop() if len(owners) == 1 else None
            packet = agents.review_input(snapshot, guides.compose(root, "review", owner))
            r = reserve(
                root,
                b,
                stack,
                request,
                feature=feature,
                module=", ".join(modules),
                modules=modules,
                role="review",
                automatic=automatic,
                version=rev,
                files=selected,
                guide=guides.fingerprint(root, "review", owner),
            )
            tickets.attach(b, ticket, r, rev)
            commit(root, b, ds)
        return dispatch(root, settings, b["mode"], r, packet, None, simulation)


def acknowledge(root, b, ds, t, stamp):
    """Record a user's own version without claiming an agent ran or tests passed."""
    require(
        t["role"] == "implementation" and status(root, b, ds, t) == "changed",
        "직접 수정한 구현 작업을 선택하세요.",
    )
    last = latest(b, t)
    ids = [d["id"] for d in current_decisions(ds, t)]
    require(last["decisions"] == ids, "결정이 바뀌었습니다. 먼저 변경된 조건을 검토하세요.")
    require(
        not any(t["module"] in r["modules"] for r in active(b))
        and not any(t["module"] in j["modules"] for j in tickets.waiting(b)),
        "진행 중인 작업부터 확인하세요.",
    )
    data = snapshots(root, paths(t))
    require(
        tickets.stamp(root, b, ds, t, data) == stamp,
        "파일이 다시 변경되었습니다. 현재 내용을 확인하세요.",
    )
    require(all(v["text"].strip() for v in data.values()), "빈 파일은 확정할 수 없습니다.")
    before = last.get("after") or last.get("before", {})
    changes = [k for k, v in data.items() if v["hash"] != before.get(k)]
    report = {
        "summary": "사용자가 수정한 파일을 현재 버전으로 확정했습니다.",
        "state": "done",
        "verification": "unverified",
        "evidence": "사용자 확인 · 테스트 미실행",
        "remaining": "변경한 코드의 검증 필요",
        "attempts": "없음",
    }
    with ExitStack() as stack:
        profile = {"model": "직접 수정", "alias": "manual", "driver": "manual", "effort": "해당 없음"}
        row = reserve(
            root,
            b,
            stack,
            profile,
            task=t["id"],
            module=t["module"],
            modules=[t["module"]],
            feature=t["feature"],
            role=t["role"],
            manual=True,
            decisions=ids,
            changed=changes,
            after={k: v["hash"] for k, v in data.items()},
            version=version(data),
        )
        row.update(state="done", ended=now(), report_hash=digest(report))
        write_report(root, row, report)
        save(root, b)
    return row


def run(
    root,
    feature,
    *,
    tid=None,
    overrides=None,
    live=False,
    redo=False,
    fresh=False,
    instruction=None,
    simulations=None,
):
    require(
        tid or not (redo or fresh or overrides or instruction is not None),
        "개별 실행 옵션은 --task와 함께 지정하세요.",
    )
    with transaction(root) as (b, ds):
        tasks = tasks_for(b, feature)
        if tid:
            tasks = [t for t in tasks if t["id"] == tid]
            require(tasks, "이 기능에 속하지 않은 작업입니다.")
        else:
            tasks = [t for t in tasks if status(root, b, ds, t) == "ready"]
        settings = Settings(root)
        groups = {}
        # Preflight every scheduled profile before the first process starts.
        for t in tasks:
            profile = settings.resolve(t["role"], t["module"], overrides)
            settings.preflight(b["mode"], live, profile)
            previous_session(root, b, t, profile["driver"], fresh)
            groups.setdefault(t["module"], []).append(t)
        impl_modules = {t["module"] for t in tasks_for(b, feature) if t["role"] == "implementation"}
        if impl_modules:
            rev = settings.resolve(
                "review", next(iter(impl_modules)) if len(impl_modules) == 1 else None
            )
            settings.preflight(b["mode"], live, rev)
    output = []
    guard = threading.Lock()

    def group(batch):
        for t in batch:
            row = run_one(
                root,
                t["id"],
                overrides,
                live=live,
                redo=redo,
                fresh=fresh,
                instruction=instruction,
                simulation=(simulations or {}).get(t["id"]),
            )
            with guard:
                output.append(row)
            if row["state"] != "done" or row["verification"] == "failed":
                break

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(group, group_tasks) for group_tasks in groups.values()]
        for f in futures:
            f.result()
    outcome = review(
        root, feature, live=live, automatic=True, simulation=(simulations or {}).get("review")
    )
    if outcome:
        output.append(outcome)
    return output
