"""Conductor · local console and coordinator CLI."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

from engine import dashboard, launch, links, records, runner, study, trace_cli
from engine.common import BASE, ROLES, Problem, decode, encode, read_text, require
from engine.process import native_argv
from engine.settings import Settings

# The coordinator may write plan files, but never module code or the shared records.
GUARD = [
    "--disallowedTools",
    *(
        f"Edit(/{name})"
        for name in (
            "work/**",
            "results/**",
            "logs/**",
            ".staging/**",
            ".locks/**",
            "profiles.json",
            "BOARD.md",
            "DECISIONS.md",
            "sessions.json",
            "config.toml",
            "connect.toml",
            "connect/**",
            "checks/**",
            "tests/**",
            "t32/**",
            "CLAUDE.md",
        )
    ),
]


def parser():
    cli = argparse.ArgumentParser(description="Conductor · 모듈 작업과 독립 리뷰")
    cli.add_argument("-w", "--workspace", type=Path, help="작업 폴더 (기본 workspace, demo 명령은 demo)")
    cli.add_argument("--live", action="store_true", help="확인된 사내 CLI 사용. 모의 공간에서는 금지")
    commands = cli.add_subparsers(dest="action", required=True)
    study.arguments(commands)
    trace_cli.arguments(commands)
    create = commands.add_parser("init", help="비어 있는 실사용 작업 공간 준비")
    create.add_argument("project")
    create.add_argument("--zsh", action="store_true", help="Zsh의 codex·claude·agy 별칭 또는 함수 사용")
    create.add_argument("--sample", action="store_true", help="F01 시험 작업과 합성 코드만 준비")
    commands.add_parser("doctor", help="Zsh 입출력과 CLI 도움말 점검 (모델 요청 없음)")
    connect = commands.add_parser("connect", help="사내 자료와 스크립트 연결 안내와 점검. 사내 AI가 실행")
    connect.add_argument("--try", dest="trial", choices=links.SCRIPTS, help="연결한 스크립트를 한 번 돌려 결과 형식 확인")
    commands.add_parser("demo", help="모의 작업 두 건과 독립 리뷰 실행")
    serve = commands.add_parser("serve", help="내 PC에서 대화와 실행 제어 화면 열기")
    serve.add_argument("--port", type=int, help="기본 8765, 사용 중이면 빈 포트 자동 선택. 0은 빈 포트")
    serve.add_argument("--no-open", action="store_true", help="브라우저 자동 열기 생략")
    add = commands.add_parser("plan", help="기능과 해당 작업을 한 번에 등록")
    add.add_argument("file", type=Path)
    decision = commands.add_parser("decide", help="확인한 결정과 영향 범위를 기록")
    decision.add_argument("id")
    decision.add_argument("--answer", required=True)
    decision.add_argument("--source", required=True)
    decision.add_argument("--tasks", required=True, nargs="+")
    decision.add_argument("--replaces")
    options = commands.add_parser("settings", help="역할에 적용할 설정 미리보기")
    options.add_argument("role", choices=ROLES)
    options.add_argument("--module")
    coordinator = commands.add_parser("coordinator", help="확인한 모델과 강도로 Claude Code 열기")
    workers = commands.add_parser("run", help="준비된 작업 실행과 모듈별 자동 리뷰")
    workers.add_argument("feature")
    workers.add_argument("--task")
    workers.add_argument("--decision", help="이 결정을 아직 반영하지 않은 관련 구현 작업만 실행")
    workers.add_argument("--redo", action="store_true", help="기존 작업 명시적 재실행")
    workers.add_argument("--fresh", action="store_true", help="기존 세션 ID 대신 새 대화로 이어가기")
    workers.add_argument("--instruction", help="지정한 작업에 이번 한 번만 전달할 추가 지시")
    stop = commands.add_parser("stop", help="이 작업 공간의 실행 번호 하나를 중지")
    stop.add_argument("run_id", help="status에 표시된 W 또는 R 실행 번호")
    manual = commands.add_parser("review", help="기능 또는 지정 파일 리뷰 (여러 모듈 선택 시 통합 리뷰)")
    manual.add_argument("feature", nargs="?")
    manual.add_argument("--files", nargs="+", help="work 기준 Module/file 경로")
    for c in (workers, manual, options, coordinator):
        c.add_argument("--model", help="config.toml의 모델 별칭")
        c.add_argument("--effort", help="이 실행에만 적용할 강도")
    status = commands.add_parser("status", help="기록을 읽고 현황판 갱신")
    status.add_argument("--run", help="실행 또는 리뷰 번호 하나의 요청·진행·결과 조회")
    commands.add_parser("render", help="기록을 읽고 현황판 갱신")
    return cli


def sample(root, full):
    features = ["F01", "F02", "F03"] if full else ["F01"]
    with records.transaction(root) as (b, ds):
        for key in features:
            plan = decode(read_text(BASE / "examples" / (key + ".json")))
            for t in plan["tasks"]:
                shutil.copytree(BASE / "examples/work" / t["module"], root / "work" / t["module"])
            records.add_plan(root, b, plan)
        records.decide(
            root,
            b,
            ds,
            "D01",
            "마지막 정상 수신 후 500ms에 타임아웃 설정",
            "예시 사양 v2.3 · p.18 · 담당자 확인",
            ["T01", "T02"],
        )
        runner.commit(root, b, ds)


def prepare(root, args):
    require(not args.live, "작업 공간 준비는 --live 없이 실행하세요.")
    demo = args.action == "demo"
    records.init(
        root,
        "BodyControl" if demo else args.project,
        "demo" if demo else "cli",
        zsh=getattr(args, "zsh", False),
    )
    if demo or args.sample:
        sample(root, demo)
    if demo:
        shutil.copytree(BASE / "examples/specs", root / "specs", dirs_exist_ok=True)
        shutil.copytree(BASE / "examples/connect", root / links.FOLDER, dirs_exist_ok=True)
        (root / links.FOLDER / links.FILE).replace(root / links.FILE)
        with records.transaction(root) as (b, ds):
            b["release"] = "2.3"
            b["areas"] = [{"id": "A01", "title": "Light"}, {"id": "A02", "title": "Body"}]
            for f in b["features"]:
                f.update(area="A01" if f["id"] == "F01" else "A02", release="2.3")
            runner.commit(root, b, ds)
        jobs = runner.run(root, "F01", simulations={"T01": {"delay": 0.55}, "T02": {"delay": 0.18}})
        jobs += runner.run(root, "F02", simulations={"T03": {"failed_test": True}})
        require(len(jobs) == 5 and all(j["state"] == "done" for j in jobs), "모의 실행에 실패했습니다.")


def show(root, run_id=None):
    with records.transaction(root) as (b, ds):
        if run_id:
            row = dashboard.details(dashboard.build_model(root, b, ds), run_id)
            print(
                json.dumps({k: v for k, v in row.items() if v is not None}, ensure_ascii=False, indent=2)
            )
            return 1 if row["state"] == "unreadable" else 0
        data = dashboard.render(root, b, ds)
    print(
        encode(
            {
                "mode": data["mode"],
                "project": data["project"],
                "running": {
                    r["id"]: {"task": r.get("task"), "role": r["role"], "module": r["module"]}
                    for r in runner.active(b)
                },
                "tasks": {t["id"]: t["state"] for t in data["tasks"]},
                "latest": {t["id"]: t["history"][0]["id"] for t in data["tasks"] if t["history"]},
                "reviews": [
                    {k: r[k] for k in ("id", "module", "review_scope", "state", "stale", "current")}
                    for r in data["reviews"]
                ],
                "errors": data["errors"],
            }
        )
    )
    print("현황판 · " + root.name + "/Conductor.html")
    return 1 if data["errors"] else 0


def main(argv=None):
    args = parser().parse_args(argv)
    action = args.action
    root = (
        args.workspace
        or Path("demo" if action == "demo" or (action == "serve" and not args.live) else "workspace")
    ).resolve()
    overrides = {k: getattr(args, k) for k in ("model", "effort") if getattr(args, k, None) is not None}
    if action in ("assign", "answer", "trace"):
        if action == "assign" and args.sample and not args.workspace:
            root = Path("demo-trace").resolve()
        return trace_cli.command(root, args)
    if action == "study":
        if args.sample and not args.workspace:
            root = Path("demo-study").resolve()
        return study.command(root, args, overrides)
    if action == "doctor":
        from engine.doctor import diagnose

        require(not args.live, "doctor는 --live 없이 실행하세요.")
        return diagnose(root if args.workspace else None)
    if action == "serve":
        from engine.server import serve

        if not args.live and not (root / "BOARD.md").exists():
            prepare(root, argparse.Namespace(action="demo", live=False))
        return serve(root, args.live, args.port, not args.no_open)
    if action in {"init", "demo"}:
        prepare(root, args)
    elif action in {"settings", "coordinator"}:
        config = Settings(root)
        request = config.resolve(
            getattr(args, "role", "coordinator"), getattr(args, "module", None), overrides
        )
        print(encode(request), flush=True)
        if action == "settings":
            return 0
        with records.transaction(root) as (b, _):
            require(b["mode"] == "cli", "모의 작업 공간에서는 코디네이터를 열 수 없습니다.")
            config.preflight(b["mode"], args.live, request)
        exe = config.command("claude")
        launch.preflight(config, exe, "claude", None, interactive=True, schema=False)
        cmd = exe + ["--model", request["model"], "--effort", request["effort"], *GUARD]
        return subprocess.call(native_argv(cmd), cwd=root)
    elif action == "connect":
        return links.command(root, args.trial)
    elif action in {"plan", "decide"}:
        with records.transaction(root) as (b, ds):
            if action == "plan":
                records.add_plan(root, b, decode(read_text(args.file)))
                records.save(root, b)
            else:
                records.decide(root, b, ds, args.id, args.answer, args.source, args.tasks, args.replaces)
    elif action == "stop":
        row = runner.stop(root, args.run_id)
        print(encode(row))
        if row["state"] != "stopped":
            return 1
    elif action in {"run", "review"}:
        if action == "run":
            rows = runner.run(
                root,
                args.feature,
                tid=args.task,
                decision=args.decision,
                overrides=overrides,
                live=args.live,
                fresh=args.fresh,
                redo=args.redo,
                instruction=args.instruction,
            )
        else:
            rows = [
                runner.review(root, args.feature, files=args.files, overrides=overrides, live=args.live)
            ]
        print(encode(rows))
        code = show(root)
        return 1 if any(r["state"] != "done" or r["verification"] == "failed" for r in rows) else code
    return show(root, getattr(args, "run", None))


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure") and not stream.isatty():
            stream.reconfigure(encoding="utf-8")
    try:
        sys.exit(main())
    except Problem as exc:
        print("확인 필요 · " + str(exc), file=sys.stderr)
        sys.exit(2)
    except OSError as exc:
        print(f"로컬 실행 오류 · {type(exc).__name__} · 경로와 권한을 확인하세요.", file=sys.stderr)
        sys.exit(2)
