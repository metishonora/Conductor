"""Per-invocation routing. This module never changes a CLI's saved settings."""

from __future__ import annotations

import re
from pathlib import Path

try:
    import tomllib
except ImportError:
    from .vendor import tomli as tomllib

from . import launch
from .common import (
    BASE,
    ROLES,
    Problem,
    atomic,
    decode,
    encode,
    read_text,
    require,
    tag,
)


PDF_TOOL = "pdfcraft-cli"


def template(mode, *, zsh=False):
    text = read_text(BASE / "templates/config.toml")
    if zsh:
        require(mode == "cli", "모의 작업 공간에서는 Zsh를 사용하지 않습니다.")
        text = text.replace("launcher = 'direct'", "launcher = 'zsh'")
    if mode == "demo":
        text = text.replace('id = ""', 'id = "demo-sol"', 1).replace('id = ""', 'id = "demo-sonnet"', 1)
        text = text.replace("efforts = []", 'efforts = ["low", "medium", "high"]')
    return text


def check_options(obj):
    require(
        isinstance(obj, dict) and set(obj) <= {"model", "effort"},
        "설정에는 model, effort만 지정할 수 있습니다.",
    )
    for val in obj.values():
        tag(val)


class Settings:
    def __init__(self, root):
        try:
            data = tomllib.loads(read_text(root / "config.toml"))
        except (ValueError, RecursionError) as e:
            raise Problem("config.toml 형식 오류 · 실행하지 않았습니다.") from e
        require(
            set(data) <= {"defaults", "roles", "modules", "models", "cli", "spec", "editor"}
            and all(isinstance(d, dict) for d in data.values()),
            "config.toml 섹션 이름을 확인하세요.",
        )
        self.root = root
        spec = data.get("spec", {})
        old = spec.get("command")  # A workspace made earlier names the tool here.
        self.pdf = spec.get("tool", old[0] if isinstance(old, list) and old else PDF_TOOL)
        require(
            set(spec) <= {"tool", "command"} and isinstance(self.pdf, str) and self.pdf,
            "[spec]에는 tool에 pdfcraft-cli 이름이나 실행 파일 경로만 적으세요.",
        )
        self.editor = data.get("editor", {})
        require(
            set(self.editor) <= {"app", "repo"} and all(isinstance(v, str) for v in self.editor.values()),
            "[editor]에는 app과 repo 경로만 적으세요.",
        )
        self.cli = data.get("cli", {})
        require(
            set(self.cli)
            <= {
                "approved",
                "launcher",
                "zsh",
                "codex",
                "claude",
                "node",
                "timeout_seconds",
                "output_schema",
                "antigravity",
                "antigravity_verified",
            },
            "cli 설정 키를 확인하세요.",
        )
        self.launcher = self.cli.get("launcher", "direct")
        require(self.launcher in ("direct", "zsh"), "cli.launcher는 direct 또는 zsh를 지정하세요.")
        require(isinstance(self.cli.get("zsh", ""), str), "cli.zsh에는 실행 파일 경로를 지정하세요.")
        self.timeout = self.cli.get("timeout_seconds", 1200)
        require(
            type(self.timeout) is int and 1 <= self.timeout <= 86400,
            "timeout_seconds 범위는 1~86400입니다.",
        )
        self.output_schema = self.cli.get("output_schema", True)
        require(type(self.output_schema) is bool, "output_schema에는 true 또는 false를 지정하세요.")
        self.models = data.get("models", {})
        self.roles = data.get("roles", {})
        self.modules = data.get("modules", {})
        self.defaults = data.get("defaults", {})
        require(set(self.roles) <= set(ROLES), "알 수 없는 역할입니다.")
        for key in self.modules:
            tag(key)
        for option in [self.defaults, *self.roles.values(), *self.modules.values()]:
            check_options(option)
        for alias, profile in self.models.items():
            tag(alias)
            require(
                isinstance(profile, dict)
                and set(profile) - {"parallel"} == {"id", "efforts", "driver"}
                and type(profile.get("parallel", 2)) is int
                and 1 <= profile.get("parallel", 2) <= 2
                and profile.get("driver") in ("codex", "claude", "antigravity")
                and isinstance(profile["efforts"], list)
                and isinstance(profile["id"], str),
                "모델 설정의 driver, id, efforts, parallel(1~2)을 확인하세요.",
            )
            for value in profile["efforts"]:
                tag(value)

        self.saved = {}
        file = root / "profiles.json"
        if file.exists():
            self.saved = self.validate_saved(decode(read_text(file)))

    def validate_saved(self, entries):
        require(isinstance(entries, dict) and set(entries) <= set(ROLES), "역할별 설정을 확인하세요.")
        for role, values in entries.items():
            check_options(values)
            require(set(values) == {"model", "effort"}, "모델과 강도를 함께 골라주세요.")
            self.resolve(role, overrides=values)
        return entries

    def persist(self, entries):
        entries = self.validate_saved(entries)
        atomic(self.root / "profiles.json", encode(entries) + "\n")
        self.saved = entries

    def choices(self):
        models = []
        for alias, item in self.models.items():
            if not item["id"] or not item["efforts"]:
                continue
            try:
                self.resolve("review", overrides={"model": alias, "effort": item["efforts"][0]})
            except Problem:
                continue
            models.append(
                {
                    "alias": alias,
                    "driver": item["driver"],
                    "model": item["id"],
                    "efforts": item["efforts"],
                    "parallel": item.get("parallel", 2),
                }
            )
        roles = {}
        for role in ROLES:
            try:
                roles[role] = self.resolve(role)
            except Problem:
                roles[role] = None
        return {
            "models": models,
            "roles": roles,
            "saved": self.saved,
            "modules": sorted(self.modules),
            "antigravity": self.cli.get("antigravity_verified") is True,
        }

    def resolve(self, role, module=None, overrides=None):
        require(role in ROLES, "알 수 없는 역할입니다.")
        overrides = overrides or {}
        check_options(overrides)
        effective = {
            **self.defaults,
            **self.roles.get(role, {}),
            **self.saved.get(role, {}),
            **self.modules.get(module, {}),
            **overrides,
        }
        alias = effective.get("model")
        model = self.models.get(alias)
        require(
            model and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_./:+-]{0,159}", model["id"]),
            "등록된 모델 ID가 없습니다. config.toml의 models를 확인하세요.",
        )
        effort = effective.get("effort")
        require(
            effort in model["efforts"], f"{alias}에서 확인되지 않은 effort입니다. 실행을 중단했습니다."
        )
        if model["driver"] == "antigravity":
            require(
                self.cli.get("antigravity_verified") is True, "Antigravity 사내 옵션 확인이 필요합니다."
            )
        if role == "coordinator":
            require(model["driver"] == "claude", "코디네이터는 Claude Code 프로필을 사용합니다.")
        return {"alias": alias, "model": model["id"], "driver": model["driver"], "effort": effort}

    def command(self, driver):
        require(
            self.cli.get("approved") is True,
            "사내 연결이 확인되지 않았습니다. CLI를 실행하지 않았습니다.",
        )

        require(driver in launch.NAMES, "지원하지 않는 CLI입니다.")
        if self.launcher == "zsh":
            return launch.command(launch.find_zsh(self.cli.get("zsh", "")), driver)

        def absolute(key):
            name = self.cli.get(key)
            require(
                isinstance(name, str) and name and Path(name).is_absolute() and Path(name).is_file(),
                f"cli.{key}에 확인된 실행 파일의 절대 경로를 지정하세요.",
            )
            path = Path(name)
            require(
                path.suffix.lower() not in {".bat", ".cmd", ".ps1"},
                "셸 래퍼 대신 실제 실행 파일 또는 Node 진입점을 지정하세요.",
            )
            return str(path)

        command = absolute(driver)
        if Path(command).suffix.lower() in {".js", ".mjs", ".cjs"}:
            return [absolute("node"), command]
        return [command]

    def preflight(self, mode, live, profile):
        if mode == "demo":
            require(not live, "모의 작업 공간은 실사용 모드로 전환할 수 없습니다.")
        else:
            require(mode == "cli" and live, "실사용 작업 공간은 사내 경유 확인 후 --live가 필요합니다.")
            self.command(profile["driver"])
