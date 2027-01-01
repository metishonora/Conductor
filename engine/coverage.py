"""Join the two readings of a specification: changed passages, and changed requirements by module.

A changed passage belongs to a module only when every differing line is evidence for a changed
requirement of that module. Everything else stays in the list of passages, so nothing disappears.
"""

from __future__ import annotations

from functools import lru_cache

from . import areas, requirements, specs, study


@lru_cache(maxsize=32)
def _load(root, key, checksum):
    from .common import decode, read_text

    return decode(read_text(study.location(root, key)))


def latest(root, b, area):
    """The newest analysis of the documents as they are now. Counts are polled, so avoid rereading."""
    row = study.find(b, area=area)
    if not row or not study.current(root, b, row):
        return None, None
    try:
        return row, _load(root, row["id"], row["checksum"])
    except (OSError, ValueError, specs.Problem):
        return None, None


def match(items, data):
    """Passage number to the changed requirements that explain all of it."""
    sides = ({}, {})
    for change in data["changes"]:
        if not change["modules"]:
            continue
        for side, refs in zip(sides, (change["before"], change["after"])):
            for ref in refs:
                key = ("page", ref["page"]) if change["kind"] == "figure" else specs.squeeze(ref["quote"])
                side.setdefault(key, set()).add(change["id"])
    result = {}
    for item in items:
        if item["kind"] == "figure":
            found = [sides[1].get(("page", item["page"]))]
        elif max(len(item["old"]), len(item["new"])) >= specs.SIDE:
            continue  # The stored passage is cut, so its end cannot be checked.
        else:
            was, now = (
                [
                    specs.squeeze(x)
                    for x in item[k].split("\n")
                    # A module's own heading says nothing beyond the lines under it.
                    if specs.squeeze(x) and not requirements.section(requirements.active(x))
                ]
                for k in ("old", "new")
            )
            found = [sides[0].get(x) for x in was if x not in now]
            found += [sides[1].get(x) for x in now if x not in was]
        if found and all(found):
            result[item["n"]] = sorted(set().union(*found))
    return result


_matched = {}


def matched(place, items, row, data):
    key = (place["id"], row["id"], row["checksum"])
    if key not in _matched:
        if len(_matched) > 32:
            _matched.clear()
        _matched[key] = match(items, data)
    return _matched[key]


def modules(root, b, area, place=None, items=()):
    """For each module: who took it, and which changed requirements nobody has taken."""
    row, data = latest(root, b, area)
    if not data:
        return None
    links = matched(place, items, row, data) if place and place.get("id") else {}
    same = {r["id"] for r in b["studies"] if r["area"] == area and r["document"] == row["document"]}
    off = set(specs.note(b, area, place["id"]).get("modules", [])) if place and place.get("id") else set()
    cited = specs.assigned(b, area, row["to"])
    result = {}
    for module in data["modules"]:
        name = module["name"]
        taken, owners = set(), []
        for t in b["tasks"]:
            if t["module"] != name or areas.of_task(b, t) != area:
                continue
            ref = t.get("basis") or {}
            keys = set(ref["requirements"] + ref["retired"]) if ref.get("study") in same else set()
            for n, ids in links.items():
                if t["id"] in cited.get(n, []):
                    keys.update(ids)
            if keys:
                taken |= keys
                owners.append(t["id"])
        result[name] = {
            "tasks": owners,
            "left": [key for key in module["changes"] if key not in taken],
            "skipped": name in off,
        }
    return {"modules": result, "links": links, "study": row["id"], "changes": data["changes"]}


def settle(items, found):
    """Mark the passages that the module list already accounts for."""
    if not found:
        return items
    table = {c["id"]: c["modules"] for c in found["changes"]}
    rows = []
    for item in items:
        keys = found["links"].get(item["n"])
        if not keys:
            rows.append(item)
            continue
        homes = [(key, found["modules"][m]) for key in keys for m in table[key]]
        done = all(key not in m["left"] for key, m in homes)
        owners = sorted({t for _, m in homes for t in m["tasks"]}) if done else []
        rows.append(
            {
                **item,
                "requirements": keys,
                "tasks": item["tasks"] or owners,
                "skipped": item["skipped"]
                or all(m["skipped"] or key not in m["left"] for key, m in homes)
                and not owners,
            }
        )
    return rows


def remaining(items, found):
    """What is still to be handed out, counting each change in one place only."""
    left = sum(not i["tasks"] and not i["skipped"] and not i.get("requirements") for i in items)
    if found:
        left += sum(bool(m["left"]) and not m["skipped"] for m in found["modules"].values())
    return left
