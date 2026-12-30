"""The plan of a write: exactly what would be created, and the digest that binds a confirm to
it."""

from __future__ import annotations

import copy
import hashlib
import json

from orberad_homebox_pack.hbwrite import Writer
from orberad_homebox_pack.limits import TAGS_PER_ITEM
from orberad_homebox_pack.store import load


def digest_of(kind: str, body) -> str:
    canonical = json.dumps({"kind": kind, "body": body}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _text(it: dict, field: str) -> str:
    value = it.get(field)
    return value if isinstance(value, str) else ""


def _collect_new_tags(b: dict) -> list:
    """(casefolded, as typed) of every new tag of an item that still gets created."""
    seen = {}
    for it in b.get("items", []):
        if it.get("skip") or it.get("hb_id") or it.get("status") in ("written", "unsure"):
            continue
        for nm in it.get("new_tags") or []:
            if isinstance(nm, str) and nm:
                seen.setdefault(nm.casefold(), nm)
    return sorted(seen.items(), key=lambda kv: kv[0])


def _step(it: dict) -> str:
    if it.get("hb_id"):
        return "finish"
    return "check" if it.get("intent") else "create"


def _create_row(b: dict, it: dict, tag_map: dict) -> dict:
    photos = [
        {
            "pid": pid,
            "sha256": b["photos"].get(pid, {}).get("sha256"),
            "primary": pid == it.get("primary"),
        }
        for pid in it.get("photos") or []
    ]
    return {
        "key": it.get("key"),
        "step": _step(it),
        "name": _text(it, "name"),
        "description": _text(it, "description"),
        "quantity": it.get("quantity", 1),
        "tags": [{"id": t, "name": tag_map[t]} for t in it.get("tags") or [] if t in tag_map],
        "new_tags": [x for x in it.get("new_tags") or [] if isinstance(x, str) and x],
        "photos": photos,
        "hb_id": it.get("hb_id"),
    }


def _problems(creates: list) -> list:
    """What has to be put right before anything can be written."""
    problems = []
    todo = [row for row in creates if row["step"] != "finish"]
    no_name = sum(1 for row in todo if not row["name"].strip())
    if no_name:
        problems.append(f"{no_name} items have no name: name or skip them")
    for row in todo:
        label = row["name"].strip() or row["key"]
        if len(row["tags"]) + len(row["new_tags"]) > TAGS_PER_ITEM:
            problems.append(f"more than {TAGS_PER_ITEM} tags: {label}")
    if not creates:
        problems.append("nothing to write")
    return problems


def plan_of(b: dict, tags: list, target: dict | None = None) -> dict:
    """`target`: the place as Homebox has it now, when it was read again."""
    tag_map = {
        t["id"]: t.get("name") if isinstance(t.get("name"), str) else ""
        for t in tags or []
        if isinstance(t, dict) and isinstance(t.get("id"), str)
    }
    creates, notes = [], []
    skipped = written = 0
    for it in b.get("items", []):
        label = _text(it, "name").strip() or it.get("key")
        if it.get("skip"):
            skipped += 1
        elif it.get("status") == "written":
            written += 1
        elif it.get("status") == "unsure":
            notes.append(f"left out until you decide: {label}")
        else:
            row = _create_row(b, it, tag_map)
            creates.append(row)
            if row["step"] != "finish" and len(row["tags"]) < len(it.get("tags") or []):
                notes.append(f"a tag is no longer in Homebox and is left out: {label}")
            if not row["photos"]:
                notes.append(f"an item has no photo: {label}")
    new_tags = sorted((nm for _cf, nm in _collect_new_tags(b)), key=str.casefold)
    plan = {
        "batch": b.get("id"),
        "target": copy.deepcopy(target or b.get("target")),
        "creates": creates,
        "new_tags": new_tags,
        "skipped": skipped,
        "written": written,
        "photos": sum(len(row["photos"]) for row in creates),
        "problems": _problems(creates),
    }
    return {**plan, "notes": notes, "digest": digest_of("write", plan)}


def plan(ctx, bid: str, target: dict | None = None) -> dict:
    """A dry run, with the tags read afresh."""
    b = load(ctx, bid)
    writer = Writer(ctx)
    writer.forget()
    return plan_of(b, writer.list_tags(force=True), target)
