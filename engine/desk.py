"""Single-workspace console, shared with the existing command-line runner."""

from __future__ import annotations

import threading
from contextlib import ExitStack

from . import (
    agents,
    areas,
    basis,
    coordinator,
    coverage,
    dashboard,
    drafts,
    editor,
    guides,
    pdf,
    planning,
    records,
    reviews,
    runner,
    specs,
    study,
    tickets,
    traceability,
    verify,
)
from .common import (
    ROLES,
    Problem,
    atomic,
    digest,
    label,
    now,
    require,
    snapshots,
    tag,
    version,
)
from .process import stop_file
from .settings import Settings, check_options


def selected(b, ids, *, optional=False):
    require(
        isinstance(ids, list)
        and (ids or optional)
        and all(isinstance(i, str) for i in ids)
        and len(ids) == len(set(ids)),
        "대상 작업을 선택하세요.",
    )
    index = {t["id"]: t for t in b["tasks"]}
    require(set(ids) <= set(index), "등록되지 않은 작업입니다.")
    return [index[i] for i in ids]


def overrides(profile):
    return {"model": profile["alias"], "effort": profile["effort"]}


def checked_profile(settings, mode, live, role, module=None, options=None):
    profile = settings.resolve(role, module, options)
    settings.preflight(mode, live, profile)
    return profile


def review_job(root, b, ds, tasks, live, *, options=None, automatic=False, files=None):
    available = reviews.files_for(tasks)
    if files is None:
        files = available
    require(
        isinstance(files, list) and files and all(isinstance(x, str) and x in available for x in files),
        "등록한 구현 파일을 선택하세요.",
    )
    files = sorted(set(files))
    tasks = [t for t in tasks if set(records.paths(t)).intersection(files)]
    feature = tasks[0]["feature"] if len({t["feature"] for t in tasks}) == 1 else None
    data = reviews.snapshot(root, b, files, tasks if automatic else ())
    rev = version(data)
    if automatic and reviews.already_requested(b, feature, files, rev):
        return None
    require(
        not any(
            j.get("files") == files and j["stamp"] == rev and j["feature"] == feature
            for j in tickets.waiting(b)
        )
        and not any(
            r.get("files") == files and r["version"] == rev and r["feature"] == feature
            for r in runner.active(b)
        ),
        "이 버전의 리뷰가 이미 대기 또는 실행 중입니다.",
    )
    modules = reviews.modules_for(files)
    profile = checked_profile(
        Settings(root), b["mode"], live, "review", modules[0] if len(modules) == 1 else None, options
    )
    return tickets.add(
        b,
        "review",
        profile,
        rev,
        feature=feature,
        modules=modules,
        files=files,
        automatic=automatic,
        review_scope=reviews.scope_for(files),
        review_tasks=[t["id"] for t in tasks],
    )


class Desk:
    """Two job slots and a separate advisory chat lane. No shell commands in the protocol."""

    def __init__(self, root, live=False, *, delay=5.5):
        self.root = root
        self.live = live
        self.delay = delay
        self.closing = threading.Event()
        self.wake = threading.Event()
        self.claims = {}
        self.threads = []
        self.stack = ExitStack()
        self.warning = ""
        self.reader = pdf.Reader()

    idle = 0.75

    def start(self):
        try:
            require((self.root / "BOARD.md").is_file(), "먼저 작업 공간을 준비하세요.")
            require(
                self.stack.enter_context(records.lease(self.root, "console")),
                "이 작업 공간의 서버가 이미 실행 중입니다.",
            )
            with records.transaction(self.root) as (b, ds):
                require(
                    self.live == (b["mode"] == "cli"),
                    "작업 공간에 맞는 실행 모드를 확인하세요. 사내 CLI에는 --live가 필요합니다.",
                )
                d = tickets.book(b)
                for feature, module in reviews.groups(b["tasks"]):
                    job = self.followup(b, ds, feature, module)
                    if job:
                        job["recovered"] = True
                        coordinator.append(
                            d,
                            "system",
                            f"{module} 자동 리뷰를 복구했어요. 확인 후 대기열을 재개하세요.",
                            job["review_tasks"],
                        )
                d["paused"] = bool(tickets.waiting(b))
                verify.recover(root=self.root, b=b)
                for m in d["messages"]:
                    if m["state"] in ("queued", "running"):
                        m.update(
                            state="interrupted",
                            text="이전 대화가 중단됐어요. 필요하면 다시 질문하세요.",
                        )
                records.save(self.root, b)
            for work in (self.work, self.work, self.talk, self.write, self.check):
                thread = threading.Thread(target=self.loop, args=(work,), daemon=True)
                thread.start()
                self.threads.append(thread)
        except BaseException:
            self.closing.set()
            self.stack.close()
            raise
        return self

    def __enter__(self):
        return self.start()

    def __exit__(self, *args):
        self.close()

    def close(self):
        if self.closing.is_set():
            return
        self.closing.set()
        self.wake.set()
        try:
            with records.transaction(self.root) as (b, _):
                d = tickets.book(b)
                d["paused"] = True
                for r in runner.active(b):
                    if r.get("ticket"):
                        atomic(stop_file(self.root, r["id"]), "stop\n")
                for r in verify.rows(b):
                    if r["state"] == "running":
                        atomic(stop_file(self.root, r["id"]), "stop\n")
                for m in d["messages"]:
                    if m["state"] in ("running", "queued"):
                        atomic(stop_file(self.root, m["id"]), "stop\n")
                        m.update(state="interrupted", text="서버 종료로 대화를 중단했어요.")
                records.save(self.root, b)
        finally:
            for thread in self.threads:
                thread.join()
            self.stack.close()

    def state(self):
        with records.transaction(self.root) as (b, ds):
            model = dashboard.build_model(self.root, b, ds)
            d = tickets.book(b)
            profiles = {}
            settings = None
            try:
                settings = Settings(self.root)
                profiles = settings.choices()
            except Problem as exc:
                model["errors"].append(str(exc))
            try:
                links = records.sessions(self.root)
            except Problem as exc:
                links = None
                model["errors"].append(str(exc))
            for task, t in zip(model["tasks"], b["tasks"]):
                try:
                    snap = snapshots(self.root, records.paths(t), True)
                    task["stamp"] = tickets.stamp(self.root, b, ds, t, snap)
                    last = records.latest(b, t)
                    if last and (
                        last.get("after") or last.get("superseded") or last["state"] == "running"
                    ):
                        previous = last.get("after", last.get("before", {}))
                        task["edited"] = [
                            p for p, v in snap.items() if (v["hash"] if v else None) != previous.get(p)
                        ]
                    if settings:
                        task["profile"] = settings.resolve(t["role"], t["module"])
                        task["sessions"] = {
                            driver: runner.session_hint(self.root, b, t, driver, links)
                            if links is not None
                            else "broken"
                            for driver in ("codex", "claude", "antigravity")
                        }
                except Problem as exc:
                    task["problem"] = str(exc)
            jobs = [
                {k: v for k, v in j.items() if k not in ("stamp", "fix")}
                for j in d["jobs"]
                if j["state"] != "linked" and j["state"] != "skipped"
            ]
            model.update(
                jobs=jobs,
                paused=d["paused"],
                messages=d["messages"],
                profiles=profiles,
                settingsVersion=digest(profiles),
                workspace=digest([b["project"], b["created"]])[:16],
                stopping=[
                    r["id"]
                    for r in [*runner.active(b), *(v for v in verify.rows(b) if v["state"] == "running")]
                    if stop_file(self.root, r["id"]).exists()
                ],
            )
            try:
                model["guides"] = guides.summary(self.root, [a["id"] for a in areas.book(b)])
            except (Problem, OSError) as exc:
                model["errors"].append(str(exc) if isinstance(exc, Problem) else "지침 파일을 확인하세요.")
            model["specs"] = specs.status(self.root, b)
            model["studies"] = study.status(self.root, b)
            if self.warning:
                model["errors"].append(self.warning)
            return model

    def catalog(self, body):
        require(isinstance(body, dict) and set(body) <= {"proposal", "area"}, "제안 번호를 확인하세요.")
        with records.transaction(self.root) as (b, _):
            msg = planning.message(b, body["proposal"]) if body.get("proposal") is not None else None
            allowed = planning.scope(b, msg["tasks"]) if msg else None
            area = areas.check(b, msg.get("area") if msg else body.get("area"))
            taken = areas.foreign(b, area)
        return planning.catalog(self.root, allowed, taken)

    def guides(self, body):
        require(body == {}, "요청 형식을 확인하세요.")
        with records.transaction(self.root) as (b, _):
            rows = guides.listing(self.root, [a["id"] for a in areas.book(b)])
        for row in rows:
            if row["key"] == "coordinator":
                row["fixed"] = coordinator.POLICY.strip()
            else:
                row["fixed"] = (
                    "\n\n".join(verify.RULES.values())
                    if row["key"] == verify.ROLE
                    else agents.fixed(row["key"])
                    if row["key"] in ROLES
                    else ""
                )
        return {"limit": guides.LIMIT, "guides": rows}

    def spec_area(self, body, extra=()):
        require(
            isinstance(body, dict) and set(body) == {"area", *extra}, "코디네이터를 확인하세요."
        )
        with records.transaction(self.root) as (b, _):
            area = areas.check(b, body["area"])
        require(area, "코디네이터를 확인하세요.")
        return b, area, Settings(self.root).pdf if b["mode"] == "cli" else None

    def page(self, body):
        b, area, tool = self.spec_area(body, ("side", "page"))
        require(tool, "연습 모드에서는 PDF를 읽지 않아요.")
        side, number = body["side"], body["page"]
        require(
            side in ("old", "new") and type(number) is int and 1 <= number <= 5000,
            "쪽 번호를 확인하세요.",
        )
        place = specs.locate(self.root, b, area)
        file = place and place[side]
        require(file and file.suffix.lower() == ".pdf", "원본 쪽은 PDF에서만 볼 수 있어요.")
        return {"image": pdf.picture(tool, file, number)}

    def show(self, body):
        """Open a file on this computer, only because the person clicked it."""
        require(
            isinstance(body, dict) and {"file"} <= set(body) <= {"file", "line"},
            "열 파일을 확인하세요.",
        )
        with records.transaction(self.root) as (b, _):
            options = Settings(self.root).editor
            folder, files, message = editor.plan(
                self.root, b, body["file"], body.get("line"), options.get("repo", "")
            )
        editor.launch(editor.find(options.get("app", "")), folder, files)
        return {"message": message}

    def spec(self, body):
        b, area, tool = self.spec_area(body)
        place, data, progress = specs.build(self.root, b, area, tool, self.reader)
        if progress:
            return {"reading": progress}
        with records.transaction(self.root) as (b, _):
            return specs.view(self.root, b, area, place, data)

    def study(self, body):
        data = study.inspect(self.root, body)
        if body["op"] == "questions":
            return data
        with records.transaction(self.root) as (b, _):
            place = specs.locate(self.root, b, body["area"])
            pair = specs.result(place)
            found = coverage.modules(
                self.root, b, body["area"], place, pair["items"] if pair else ()
            )
        return {**data, "coverage": found["modules"] if found else None}

    def changes(self, body):
        require(isinstance(body, dict) and set(body) == {"run"}, "비교할 실행 번호를 확인하세요.")
        return drafts.changes(self.root, body["run"])

    def verification(self, body):
        return verify.read(self.root, body)

    def trace(self, body):
        return traceability.read(self.root, body)

    def compare(self, body):
        require(isinstance(body, dict) and set(body) == {"run"}, "비교할 실행 번호를 확인하세요.")
        return drafts.compare(self.root, body["run"])

    def action(self, body):
        require(isinstance(body, dict), "요청 형식을 확인하세요.")
        key = tag(body.get("nonce"))
        with records.transaction(self.root) as (b, ds):
            require(not self.closing.is_set(), "서버 종료 중입니다.")
            d = tickets.book(b)
            prior = next((r for r in d["receipts"] if r["id"] == key), None)
            if prior:
                require(prior["digest"] == digest(body), "중복 요청 번호입니다.")
                return prior["answer"]
            answer = self.apply(b, ds, body)
            d["receipts"] = (d["receipts"] + [{"id": key, "digest": digest(body), "answer": answer}])[
                -200:
            ]
            records.save(self.root, b)
        self.wake.set()
        return answer

    def apply(self, b, ds, body):
        root = self.root
        d = tickets.book(b)
        action = body.get("action")
        options = body.get("profile", {})
        check_options(options)
        if action in ("assignStudy", "answerQuestion"):
            return traceability.record(root, b, ds, body)
        if action in ("plan", "discardPlan"):
            feature, ids = planning.commit(root, b, body)
            if not feature:
                return "제안을 버렸어요."
            message = f"{feature} · 작업 {len(ids)}개를 등록했어요."
            coordinator.append(d, "system", message + " 실행할 작업을 선택하세요.", ids)
            return {"message": message, "registered": ids}
        if action in ("applyDraft", "discardDraft"):
            require(body.get("confirmed") is True, "변경본 처리 방법을 확인하세요.")
            if action == "discardDraft":
                drafts.discard(root, b, ds, body.get("run"), body.get("stamp"))
                return "보관한 변경본을 삭제했어요."
            t = drafts.apply(root, b, ds, body.get("run"), body.get("stamp"))
            self.followup(b, ds, t["feature"], t["module"], done=t)
            return "변경본을 적용했어요. 검증은 별도로 필요해요."
        if action == "settings":
            settings = Settings(root)
            require(
                digest(settings.choices()) == body.get("version"),
                "설정이 바뀌었습니다. 현재 설정을 확인하세요.",
            )
            settings.persist(body.get("roles"))
            return "역할별 기본값을 저장했어요."
        if action == "guide":
            if body.get("role") not in guides.KEYS:
                areas.check(b, body.get("role"))
            return guides.save(root, body.get("role"), body.get("text"), body.get("version"))
        if action == "area":
            return {"message": "코디네이터를 저장했어요.", "area": areas.save(b, body)}
        if action == "deleteArea":
            areas.remove(root, b, body.get("area"))
            return "코디네이터를 지웠어요."
        if action == "skipChanges":
            change, picked = (
                (specs.skip_modules, body["modules"])
                if "modules" in body
                else (specs.skip, body.get("items"))
            )
            change(root, b, body.get("area"), body.get("id"), picked, body.get("off") is True)
            return "변경점 표시를 바꿨어요."
        if action == "release":
            b["release"] = label(body.get("version"), "사양 버전", 40)
            return "사양 버전을 바꿨어요."
        if action == "resumeQueue":
            require(d["paused"], "이미 실행 중인 대기열입니다.")
            d["paused"] = False
            return "대기열을 재개했어요."
        if action == "cancel":
            job = tickets.find(b, body.get("job"))
            require(job["state"] == "queued", "이미 시작한 작업은 개별 중지를 사용하세요.")
            job.update(state="cancelled", ended=now())
            if not tickets.waiting(b):
                d["paused"] = False
            return "대기 요청을 취소했어요."
        if action == "stop":
            rid = tag(body.get("run"))
            running = [*runner.active(b), *(v for v in verify.rows(b) if v["state"] == "running")]
            row = next((r for r in running if r["id"] == rid), None)
            if not row:
                row = next(
                    (
                        r
                        for r in d["messages"]
                        if r["id"] == rid and r["state"] in ("running", "queued")
                    ),
                    None,
                )
                require(row, "이미 끝났거나 없는 작업입니다.")
                row.update(state="cancelled", text="대화를 중지했어요.")
            atomic(stop_file(root, rid), "stop\n")
            return "중지를 요청했어요."
        ids = body.get("tasks", [])
        tasks = selected(b, ids, optional=action == "chat")
        if action == "chat":
            profile = checked_profile(
                Settings(root), b["mode"], self.live, "coordinator", options=options
            )
            require(
                sum(m["state"] in ("queued", "running") for m in d["messages"]) < 8,
                "대기 중인 대화가 많습니다. 잠시 후 다시 보내세요.",
            )
            area = areas.check(b, body.get("area"))
            where = {"area": area} if area else {}
            parent = coordinator.append(d, "user", label(body.get("text"), "메시지"), ids, **where)
            coordinator.append(
                d,
                "coordinator",
                "",
                ids,
                parent=parent["id"],
                state="queued",
                requested=profile,
                **where,
            )
            return "메시지를 보냈어요."
        stamps = body.get("stamps", {})
        require(
            isinstance(stamps, dict)
            and all(stamps.get(t["id"]) == tickets.stamp(root, b, ds, t) for t in tasks),
            "대상 파일 또는 작업 상태가 변경됐습니다. 다시 확인하세요.",
        )
        if action == "decide":
            linked = traceability.from_card(root, b, ds, body, tasks)
            if linked:
                coordinator.append(d, "system", linked["message"], ids)
                return linked
            number = len(ds) + 1
            while any(x["id"] == f"D{number:02d}" for x in ds):
                number += 1
            key = f"D{number:02d}"
            records.decide(
                root,
                b,
                ds,
                key,
                body.get("answer"),
                body.get("source"),
                ids,
                body.get("replaces") or None,
            )
            coordinator.append(
                d,
                "system",
                f"{key} 결정을 기록했어요. 적용 대상은 "
                + ", ".join(t["module"] for t in tasks)
                + "입니다.",
                ids,
            )
            return f"{key} 결정을 저장했어요."
        if action == "verify":
            require(len(tasks) == 1, "한 번에 한 작업을 선택하세요.")
            order = verify.decide(root, b, ds, tasks[0], body)
            if not order:
                return "검증을 이어서 해요."
            body = {
                **{k: body[k] for k in ("tasks", "stamps")},
                "action": "run",
                "stamps": {tasks[0]["id"]: tickets.stamp(root, b, ds, tasks[0])},
                "instruction": order,
            }
            action = "run"
        if action == "check":
            require(len(tasks) == 1, "한 번에 한 작업을 선택하세요.")
            records.check(root, b, ds, tasks[0], body)
            return "확인한 결과를 적었어요."
        if action == "ack":
            require(len(tasks) == 1, "한 번에 한 작업을 확정하세요.")
            t = tasks[0]
            runner.acknowledge(root, b, ds, t, stamps[t["id"]])
            self.followup(b, ds, t["feature"], t["module"], done=t)
            return "수정본을 확정했어요. 검증은 별도로 필요해요."
        if action == "review":
            require(all(t["role"] == "implementation" for t in tasks), "구현 작업을 선택하세요.")
            review = review_job(root, b, ds, tasks, self.live, options=options, files=body.get("files"))
            kind = "통합" if review["review_scope"] == "integration" else "모듈"
            coordinator.append(
                d, "system", f"선택한 코드의 {kind} 리뷰를 요청했어요.", review["review_tasks"]
            )
            return "리뷰를 대기열에 추가했어요."
        require(action == "run", "허용되지 않은 요청입니다.")
        require(type(body.get("fresh", False)) is bool, "세션 옵션을 확인하세요.")
        fresh = body.get("fresh", False)
        instruction = label(body["instruction"], "추가 지시") if body.get("instruction") else None
        if body.get("fix") is not None:
            require(len(tasks) == 1, "지적별 수정 대상 한 개를 지정하세요.")
            prompt = reviews.request_fix(root, b, tasks[0], body["fix"])
            instruction = label(prompt + ("\n" + instruction if instruction else ""), "수정 지시")
        briefs = body.get("briefs") or {}
        require(
            isinstance(briefs, dict)
            and set(briefs) <= set(ids)
            and not (briefs and (instruction or body.get("fix"))),
            "스레드별 지시의 대상을 확인하세요.",
        )
        briefs = {k: label(v, "스레드 지시") for k, v in briefs.items()}
        settings = Settings(root)
        for t in tasks:
            basis.assert_ready(root, b, ds, t)
            state = records.status(root, b, ds, t)
            require(state != "missing", t["module"] + " 폴더에 대상 파일을 준비하세요.")
            require(
                state not in ("running", "question"),
                t["module"] + "의 실행이나 답변을 먼저 확인하세요.",
            )
            require(
                not any(j.get("task") == t["id"] for j in tickets.waiting(b)),
                t["module"] + " 작업이 이미 대기 중입니다.",
            )
            profile = checked_profile(settings, b["mode"], self.live, t["role"], t["module"], options)
            runner.previous_session(root, b, t, profile["driver"], fresh)
            last = records.latest(b, t)
            if last and last["state"] in ("done", "blocked"):
                agents.validate(records.get_report(root, last))
            readable = t["context"] + (
                [] if t["role"] == "implementation" and not records.needs_files(b, t) else t["files"]
            )
            snapshots(root, [t["module"] + "/" + f for f in readable])
            tickets.add(
                b,
                "task",
                profile,
                stamps[t["id"]],
                task=t["id"],
                feature=t["feature"],
                modules=[t["module"]],
                instruction=briefs.get(t["id"], instruction),
                fresh=fresh,
                fix=body.get("fix"),
            )
        coordinator.append(
            d, "user", instruction or "선택한 작업 실행", ids, command=True, briefs=briefs
        )
        coordinator.append(
            d, "system", ", ".join(t["module"] for t in tasks) + " 작업을 대기열에 추가했어요.", ids
        )
        return f"{len(tasks)}개 작업을 요청했어요."

    def followup(self, b, ds, feature, module, *, done=None):
        """After a result: a review of the module, and every connected check of the task itself."""
        try:
            if done:
                verify.arm(self.root, b, done)
            tasks = reviews.groups(b["tasks"]).get((feature, module), [])
            if reviews.ready(self.root, b, ds, tasks):
                return review_job(self.root, b, ds, tasks, self.live, automatic=True)
        except (Problem, OSError) as exc:
            reason = str(exc) if isinstance(exc, Problem) else "로컬 파일을 확인하세요."
            message = feature + " · " + module + " 자동 리뷰 보류 · " + reason
            d = tickets.book(b)
            if not any(m["text"] == message for m in d["messages"][-8:]):
                owner = areas.of_feature(b, feature)
                coordinator.append(d, "system", message, [], **({"area": owner} if owner else {}))
            return None

    def loop(self, work):
        while not self.closing.is_set():
            try:
                if work():
                    continue
            except Exception:  # noqa: BLE001 - keep the UI responsive at the worker boundary
                # Keep the console responsive if a workspace is temporarily unavailable.
                self.warning = "작업 기록을 확인할 수 없어요. 파일을 복구하고 서버를 다시 열어주세요."
            self.wake.wait(self.idle)
            self.wake.clear()

    def models(self):
        try:
            return Settings(self.root).models
        except Problem:
            return {}  # The run itself reports broken settings.

    def pick(self):
        with records.transaction(self.root) as (b, _):
            if self.closing.is_set() or tickets.book(b)["paused"]:
                return None
            active = runner.active(b)
            starting = [
                j for j in self.claims.values() if not any(r.get("ticket") == j["id"] for r in active)
            ]
            if len(active) + len(starting) >= 2:
                return None
            used = {m for r in active + starting for m in r["modules"]}
            limits = {k: v.get("parallel", 2) for k, v in self.models().items()}
            busy = [r["requested"]["alias"] for r in active + starting]
            busy += [
                r["requested"]["alias"]
                for r in verify.rows(b)
                if r["state"] == "running" and r.get("requested")
            ]
            busy += [
                m["requested"]["alias"]
                for m in tickets.book(b)["messages"]
                if m["state"] == "running" and m.get("requested")
            ]
            for j in sorted(tickets.waiting(b), key=lambda job: bool(job.get("automatic"))):
                alias = j["requested"]["alias"]
                if (
                    j["id"] not in self.claims
                    and used.isdisjoint(j["modules"])
                    and busy.count(alias) < limits.get(alias, 2)
                ):
                    self.claims[j["id"]] = j
                    return j
        return None

    def work(self):
        job = self.pick()
        if not job:
            return False
        qid = job["id"]
        opts = {"live": self.live, "overrides": overrides(job["requested"]), "ticket": qid}
        test = {"delay": self.delay}
        result = error = None
        try:
            if job["kind"] == "task":
                if job.get("fix"):
                    test["fix"] = job["modules"][0]
                result = runner.run_one(
                    self.root,
                    job["task"],
                    redo=True,
                    fresh=job["fresh"],
                    instruction=job["instruction"],
                    simulation=test,
                    **opts,
                )
            else:
                result = runner.review(
                    self.root,
                    job["feature"],
                    automatic=job["automatic"],
                    module=job["modules"][0] if job["automatic"] else None,
                    files=None if job["automatic"] else job["files"],
                    simulation=test,
                    **opts,
                )
        except Problem as exc:
            error = str(exc)
        except Exception:  # noqa: BLE001 - never put tracebacks or prompts in the shared board
            error = "작업을 완료할 수 없습니다. 파일과 설정을 확인하세요."
        finally:
            with records.transaction(self.root) as (b, ds):
                self.claims.pop(qid, None)
                current = tickets.find(b, qid)
                d = tickets.book(b)
                if current["state"] == "queued" and not d["paused"]:
                    current.update(
                        state="failed" if error else "skipped", ended=now(), error=error or ""
                    )
                    if error:
                        coordinator.append(
                            d,
                            "system",
                            ", ".join(job["modules"]) + " 요청 보류 · " + error,
                            [job["task"]] if job.get("task") else [],
                        )
                if result:
                    tid = job.get("task")
                    actual = next(row for row in b["runs"] if row["id"] == result["id"])
                    label_state = (
                        "changed"
                        if actual.get("superseded") and result["state"] == "failed"
                        else result["state"]
                    )
                    text = result["module"] + " · " + coordinator.STATES.get(label_state, label_state)
                    if result["error"]:
                        text += " · " + result["error"]
                    elif "findings" in result:
                        text += " · 리뷰 지적 " + str(sum(result["findings"].values())) + "건"
                    elif result["state"] == "blocked":
                        text = result["module"] + " · " + dashboard.blocker(result)
                    elif result["verification"] == "failed":
                        text += " · 검증 실패"
                    elif result["verification"] == "unverified":
                        text += " · 미검증"
                    affected = (
                        [tid]
                        if tid
                        else [
                            t["id"]
                            for t in b["tasks"]
                            if t["module"] in job["modules"]
                            and t["role"] == "implementation"
                            and job.get("feature") in (None, t["feature"])
                            and (not job.get("review_tasks") or t["id"] in job["review_tasks"])
                        ]
                    )
                    coordinator.append(d, "system", text, affected, run=result["id"])
                    if result["state"] == "done" and result["role"] == "implementation":
                        finished = next(t for t in b["tasks"] if t["id"] == tid)
                        self.followup(b, ds, job["feature"], job["modules"][0], done=finished)
                records.save(self.root, b)
            self.wake.set()
        return True

    def write(self):
        """Test cases and scenarios have a lane of their own, within the limit of each model."""
        limits = {k: v.get("parallel", 2) for k, v in self.models().items()}

        def busy(b, profile):
            alias = profile["alias"]
            used = [r["requested"]["alias"] for r in runner.active(b)]
            used += [
                m["requested"]["alias"]
                for m in tickets.book(b)["messages"]
                if m["state"] == "running" and m.get("requested")
            ]
            return used.count(alias) >= limits.get(alias, 2)

        return self.verified(verify.WRITES, busy)

    def check(self):
        """One build, SIL run or board test at a time. They share this computer and its tools."""
        return self.verified(verify.RUNS)

    def verified(self, kinds, busy=lambda b, profile: False):
        if self.closing.is_set():
            return False
        done = verify.work(self.root, self.live, kinds, busy, self.delay)
        if done:
            self.wake.set()
        return done

    def talk(self):
        with records.transaction(self.root) as (b, ds):
            msg = next((m for m in tickets.book(b)["messages"] if m["state"] == "queued"), None)
            if not msg or self.closing.is_set():
                return False
            msg["state"] = "running"
            mode = b["mode"]
            records.save(self.root, b)
            try:
                packet = coordinator.context(self.root, b, ds, msg)
                guide = guides.compose(self.root, "coordinator", msg.get("area"))
                settings = Settings(self.root)
                profile = settings.resolve("coordinator", overrides=overrides(msg["requested"]))
                require(profile == msg["requested"], "모델 설정이 바뀌었습니다. 다시 요청하세요.")
            except (Problem, OSError):
                msg.update(state="failed", text="작업 상태 또는 모델 설정을 확인하세요.")
                records.save(self.root, b)
                return True
        try:
            reply = coordinator.respond(self.root, settings, mode, msg, packet, self.live, guide)
            change = {
                "text": reply["reply"],
                "state": "done",
                "awaiting_plan": bool(
                    packet.get("catalog")
                    and reply["action"] == "none"
                    and reply["reply"].rstrip().endswith(("?", "？", "알려주세요."))
                ),
                "proposal": {
                    k: reply[k] for k in ("action", "tasks", "plan", "briefs") if reply.get(k) is not None
                }
                if reply["action"] != "none"
                else None,
            }
        except Exception as exc:  # noqa: BLE001 - redact unexpected adapter errors
            change = {
                "state": "failed",
                "text": coordinator.error_text(exc),
            }
        with records.transaction(self.root) as (b, _):
            target = next(m for m in tickets.book(b)["messages"] if m["id"] == msg["id"])
            if target["state"] == "running":
                target.update(**change)
                records.save(self.root, b)
        return True
