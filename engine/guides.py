"""Editable guidance per role. The safety rules and output contracts stay in code."""

from __future__ import annotations

import re

from .common import BASE, ROLES, atomic, digest, read_text, require

COMMON = "common"
KEYS = (COMMON, *ROLES)
LIMIT = 12000


AREA = re.compile(r"A\d{2,}")


def default(key):
    if AREA.fullmatch(key):
        return ""
    if key == "review":
        text = read_text(BASE / "skills/final-code-review/SKILL.md").split("---", 2)[-1]
    else:
        text = read_text(BASE / "templates/guides" / (key + ".md"))
    return text.strip()


def path(root, key):
    require(isinstance(key, str) and (key in KEYS or AREA.fullmatch(key)), "알 수 없는 역할입니다.")
    return root / "guides" / (key + ".md")


def read(root, key):
    file = path(root, key)
    if not file.exists():
        return default(key)
    require(not file.is_symlink(), "지침 파일에 외부 연결을 쓸 수 없습니다.")
    text = read_text(file).strip()
    require(len(text) <= LIMIT, f"{file.name} 지침은 {LIMIT}자까지 쓸 수 있습니다.")
    return text


def compose(root, role, area=None):
    """What a run of this role receives, after the fixed rules."""
    keys = (COMMON, *((area,) if area else ()), role)
    return "\n\n".join(t for t in (read(root, k) for k in keys) if t)


def fingerprint(root, role, area=None):
    return digest(compose(root, role, area))[:16]


def summary(root, areas=()):
    """Keyed by role, or by area/role where a coordinator adds its own guidance."""
    result = {role: fingerprint(root, role) for role in ROLES}
    for area in areas:
        result.update({area + "/" + role: fingerprint(root, role, area) for role in ROLES})
    return result


def listing(root, areas=()):
    return [
        {
            "key": key,
            "text": text,
            "default": default(key),
            "custom": path(root, key).exists(),
            "version": digest(text),
        }
        for key in (*KEYS, *areas)
        for text in [read(root, key)]
    ]


def save(root, key, text, expected):
    file = path(root, key)
    require(
        text is None or (isinstance(text, str) and "\0" not in text and len(text) <= LIMIT),
        f"지침은 {LIMIT}자까지 쓸 수 있습니다.",
    )
    require(digest(read(root, key)) == expected, "그 사이 지침이 바뀌었습니다. 다시 열어 확인하세요.")
    if text is None or text.strip() == default(key):
        file.unlink(missing_ok=True)
        return "기본 지침으로 되돌렸어요."
    file.parent.mkdir(exist_ok=True)
    atomic(file, text.strip() + "\n")
    return "지침을 저장했어요. 다음 실행부터 적용돼요."
