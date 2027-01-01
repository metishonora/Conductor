"""Build Windows-ready ZIP archives exclusively from a fixed list of source files.

The preview is generated from scratch in an empty staged copy. Never package a
developer's demo/, workspace/, session mappings, previous exports or credentials.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAME = "Conductor-Phase3.1"
SKILL = "final-code-review"
SKILL_FILES = ("SKILL.md", "agents/openai.yaml")
FILES = (
    "START.txt",
    "README.md",
    "GUIDE.md",
    "ZSH.md",
    "VALIDATION.md",
    "PHASE24.md",
    "PHASE30.md",
    "PHASE31.md",
    "check.py",
    "pdf_check.py",
    "conductor.py",
    "start.py",
    "assets/app.html",
    "assets/PretendardVariable.woff2",
    "assets/Pretendard-LICENSE.txt",
    "templates/config.toml",
    "templates/connect.toml",
    "templates/CONNECT.md",
    "templates/CLAUDE.md",
    "templates/AGENTS.md",
    "templates/guides/common.md",
    "templates/guides/coordinator.md",
    "templates/guides/analysis.md",
    "templates/guides/implementation.md",
    "templates/guides/verification.md",
    "templates/guides/summary.md",
    "templates/adapter.py",
    *(f"examples/connect/{name}" for name in ("connect.toml", "build.py", "sil.py", "t32.py")),
    *(f"examples/connect/{name}" for name in ("tc_guide.md", "example_tc.yaml", "t32_guide.md", "example.cmm")),
    "engine/__init__.py",
    "engine/agents.py",
    "engine/analyst.py",
    "engine/basis.py",
    "engine/common.py",
    "engine/coordinator.py",
    "engine/coverage.py",
    "engine/desk.py",
    "engine/drafts.py",
    "engine/editor.py",
    "engine/guides.py",
    "engine/adapter.py",
    "engine/links.py",
    "engine/sources.py",
    "engine/verify.py",
    "engine/areas.py",
    "engine/specs.py",
    "engine/study.py",
    "engine/requirements.py",
    "engine/trace_cli.py",
    "engine/traceability.py",
    "engine/pdf.py",
    "engine/publication.py",
    "engine/planning.py",
    "engine/tickets.py",
    "engine/server.py",
    "engine/staging.py",
    "engine/dashboard.py",
    "engine/process.py",
    "engine/win_job.py",
    "engine/progress.py",
    "engine/reviews.py",
    "engine/launch.py",
    "engine/doctor.py",
    "engine/zsh_bridge.zsh",
    "engine/records.py",
    "engine/runner.py",
    "engine/settings.py",
    "engine/simulate.py",
    "engine/vendor/__init__.py",
    "engine/vendor/tomli/LICENSE",
    "engine/vendor/tomli/__init__.py",
    "engine/vendor/tomli/_parser.py",
    "engine/vendor/tomli/_types.py",
    "engine/vendor/tomli/_re.py",
    "examples/F01.json",
    "examples/F02.json",
    "examples/F03.json",
    *(f"examples/specs/{name} {v}.txt" for name in ("Light", "Body") for v in ("2.3", "2.4")),
    *(f"examples/study/text/Beacon {v}.txt" for v in ("1.0", "2.0")),
    *(
        f"examples/work/{mod}/{mod}.c"
        for mod in ("SignalRx", "LightCtrl", "DoorLock", "MirrorCtrl", "WiperCtrl")
    ),
    *(f"skills/{SKILL}/{file}" for file in SKILL_FILES),
)


def check(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def run(folder, program, *args, code=0):
    p = subprocess.run(
        [sys.executable, "-E", "-B", "-S", program, *args],
        cwd=folder,
        capture_output=True,
        check=False,
        timeout=45,
    )
    check(
        p.returncode == code,
        f"{program} {args} returned {p.returncode}: " + p.stderr.decode("utf-8", "replace"),
    )
    return p.stdout.decode("utf-8")


def create_zip(path, root, names):
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in sorted(names):
            payload = (root / name).read_bytes()
            info = zipfile.ZipInfo(root.name + "/" + name)
            info.external_attr = 0o100644 << 16
            archive.writestr(info, payload, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    with zipfile.ZipFile(path) as archive:
        check(archive.testzip() is None, "CRC failure")
        check(sorted(archive.namelist()) == sorted(root.name + "/" + s for s in names), "wrong files")


def audit(folder):
    text = (folder / "Conductor.html").read_text(encoding="utf-8")
    model = json.loads(
        text.split('<script id="data" type="application/json">', 1)[1].split("</script>", 1)[0]
    )
    check(model["mode"] == "demo" and len(model["tasks"]) == 5, "Preview is not the clean demo")
    check(
        [(r["modules"], len(r["report"]["findings"])) for r in model["reviews"]]
        == [(["SignalRx"], 1), (["LightCtrl"], 1)],
        "Preview review missing",
    )
    check(
        not any(
            key in text
            for key in ("session_id", "session_binding", "session_key", "bool signal_expired")
        ),
        "Unexpected data in dashboard",
    )
    check(
        "token" not in model and "messages" not in model and "workspace" not in model,
        "runtime data in export",
    )
    check("connect-src 'none'" in text, "offline network policy missing")
    for name in FILES:
        if name.endswith(".woff2"):
            continue
        source = (folder / name).read_text(encoding="utf-8-sig")
        check(
            not re.search(r"@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}\b", source),
            f"unexpected email domain in {name}",
        )
        for personal in (str(ROOT), str(Path.home())):
            check(personal not in source, f"unexpected personal reference in {name}")
    report = run(folder, "check.py")
    check("OFFLINE OK" in report and "P8 O" in report, "offline checks")
    check(
        not any(
            name in {"demo", "workspace", "logs", "sessions.json", "profiles.json", ".staging"}
            for name in os.listdir(folder)
        ),
        "non-clean folder",
    )
    run(folder, "conductor.py", "demo")
    status = run(folder, "conductor.py", "-w", "demo", "status")
    check('"T03":"test_failed"' in status and '"T04":"question"' in status, "restore state")
    run(folder, "conductor.py", "demo", code=2)
    run(folder, "conductor.py", "init", "Trial", "--sample")
    config = (folder / "workspace/config.toml").read_text(encoding="utf-8")
    check("approved = false" in config and config.count('id = ""') == 2, "settings enabled in package")
    run(folder, "conductor.py", "--live", "run", "F01", code=2)
    check(
        (folder / "workspace/sessions.json").read_text(encoding="utf-8").strip() == "{}",
        "unexpected session",
    )
    run(folder, "conductor.py", "-w", "다른 시험", "init", "NewProject")
    run(folder, "conductor.py", "-w", "다른 시험", "plan", "examples/F01.json")
    run(
        folder,
        "conductor.py",
        "-w",
        "다른 시험",
        "decide",
        "D01",
        "--tasks",
        "T01",
        "T02",
        "--answer",
        "500ms",
        "--source",
        "합성 시험",
    )
    # The bundled specification samples and every module they need must be in the archive.
    run(folder, "conductor.py", "study", "--sample")
    run(folder, "conductor.py", "assign", "--sample")


def build():
    with tempfile.TemporaryDirectory(prefix=".release-", dir=ROOT) as temp:
        base = Path(temp).resolve()
        stage = base / "빌드 폴더" / NAME
        for name in FILES:
            src = ROOT / name
            check(src.is_file() and src.resolve() == src, f"invalid file: {name}")
            dest = stage / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(src.read_bytes())
        run(stage, "conductor.py", "-w", "preview", "demo")
        html = stage / "Conductor.html"
        html.write_bytes((stage / "preview" / "Conductor.html").read_bytes())
        main_zip = base / (NAME + ".zip")
        skill_zip = base / (SKILL + ".zip")
        preview = base / (NAME + "-preview")
        preview.mkdir()
        (preview / "Conductor.html").write_bytes(html.read_bytes())
        (preview / "START.txt").write_bytes(
            (
                "Conductor Phase 3.1 · 읽기 전용 미리보기\r\n\r\n"
                "압축을 풀고 Conductor.html을 Edge 또는 Chrome에서 여세요.\r\n"
                "합성 예시 5개와 코드 리뷰, 결정 기록을 볼 수 있습니다.\r\n"
                "대화, 실행 및 중지는 전체 패키지의 start.py에서만 사용할 수 있습니다.\r\n"
                "사내 업무 파일과 실행 로그는 외부에 공유하지 마세요.\r\n"
            ).encode("utf-8-sig")
        )
        preview_zip = base / (preview.name + ".zip")
        create_zip(preview_zip, preview, ("Conductor.html", "START.txt"))
        create_zip(main_zip, stage, (*FILES, "Conductor.html"))
        create_zip(skill_zip, stage / "skills" / SKILL, SKILL_FILES)
        out = base / "Windows 한글 경로" / "전달 시험"
        with zipfile.ZipFile(main_zip) as archive:
            archive.extractall(out)
        audit(out / NAME)
        with zipfile.ZipFile(skill_zip) as archive:
            archive.extractall(out)
            for file in SKILL_FILES:
                check(
                    (out / SKILL / file).read_bytes() == (stage / "skills" / SKILL / file).read_bytes(),
                    "bad skill",
                )
        with zipfile.ZipFile(preview_zip) as archive:
            check(
                archive.read(preview.name + "/Conductor.html") == html.read_bytes(), "preview mismatch"
            )
        for src in (html, main_zip, preview_zip, skill_zip):
            os.replace(src, ROOT / src.name)
            data = (ROOT / src.name).read_bytes()
            print(src.name, len(data), hashlib.sha256(data).hexdigest())
        print(
            "PASS: clean preview, empty configuration, isolated extraction, offline checks, restore and CLI gate"
        )


if __name__ == "__main__":
    build()
