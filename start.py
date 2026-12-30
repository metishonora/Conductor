"""Double-click entry point. Always opens the offline demo next to this file."""

from pathlib import Path

import conductor

if __name__ == "__main__":
    try:
        conductor.main(["-w", str(Path(__file__).resolve().parent / "demo"), "serve"])
    except (conductor.Problem, OSError) as exc:
        print(
            "실행 확인 필요 ·",
            str(exc) if isinstance(exc, conductor.Problem) else "작업 폴더 권한을 확인하세요.",
        )
        try:
            input("Enter로 닫기")
        except EOFError:
            pass
