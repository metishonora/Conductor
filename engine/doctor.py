"""Read-only Zsh checks. Never print a command, path, config value or raw subprocess output."""

from __future__ import annotations

from . import launch
from .common import ROLES, Problem
from .settings import Settings


def diagnose(root=None):
    print("Conductor doctor · Zsh 및 도움말 점검 · 모델 요청 없음", flush=True)
    settings = None
    if root is not None:
        try:
            settings = Settings(root)
        except (Problem, OSError, ValueError, TypeError):
            print("D5 X · config.toml 및 저장한 역할 설정을 확인하세요.")
            return 1
        if settings.launcher != "zsh":
            print("D0 X · 이 작업 공간은 직접 실행 방식입니다. Zsh 점검은 -w 없이 실행하세요.")
            return 1
    try:
        shell = launch.find_zsh(settings.cli.get("zsh", "") if settings else "")
    except (Problem, OSError, ValueError):
        print("D0 X · 평소 쓰는 Zsh에서 실행하거나 cli.zsh의 절대 경로를 확인하세요.")
        return 1
    try:
        launch.check_shell(shell)
    except launch.ShellCheckError as exc:
        print(f"D0 X · {exc}")
        return 1
    except (Problem, OSError, ValueError):
        print("D0 X · LOCAL · 임시 폴더와 Zsh 실행 권한을 확인하세요.")
        return 1
    print("D0 O · Zsh 인수 및 표준 입출력", flush=True)
    schema = settings.output_schema if settings else True
    ok = True
    optional = not settings or settings.cli.get("antigravity_verified") is not True
    for code, title, driver, resume in (
        ("D1", "Codex exec", "codex", False),
        ("D2", "Codex resume", "codex", True),
        ("D3", "Claude Code", "claude", False),
        ("D4", "Antigravity", "antigravity", False),
    ):
        extra = driver == "antigravity" and optional
        try:
            kind, flags = launch.inspect_cli(shell, driver, resume)
            launch.verify_options(
                driver,
                flags,
                resume=resume or driver != "codex",
                schema=schema,
                review=not resume,
                write=driver == "claude",
            )
            detail = kind
            if driver == "codex":
                detail += " · effort " + ("--effort" if "--effort" in flags else "config")
                if not resume:
                    fallback = not {"--no-read-memories", "--web-search"} <= flags
                    detail += " · 리뷰 " + ("config 병용" if fallback else "전용 옵션")
            print(f"{code} O · {title} · {detail}", flush=True)
        except (Problem, OSError, ValueError) as exc:
            # Only these internal checks use a fixed vocabulary. Never print arbitrary exceptions.
            reason = str(exc) if isinstance(exc, Problem) else "실행 환경을 확인하세요."
            print(f"{code} {'선택' if extra else 'X'} · {title} · {reason}", flush=True)
            if not extra:
                ok = False
    if settings:
        try:
            for role in ROLES:
                scope = role
                settings.resolve(role)
            for module in settings.modules:
                scope = "modules"
                settings.resolve("implementation", module)
        except (Problem, OSError, ValueError, TypeError):
            print(f"D5 X · {scope} 항목의 모델 ID와 강도 설정을 확인하세요.")
            ok = False
        else:
            print("D5 O · 모델 및 강도 설정 형식")
        if settings.cli.get("approved") is not True:
            print("실행 잠김 · 사내 경유와 사용 승인을 확인한 뒤에만 approved를 변경하세요.")
    if ok:
        print("DOCTOR OK · 서버 경유, 인증, 실제 모델 응답은 별도 확인")
    return 0 if ok else 1
