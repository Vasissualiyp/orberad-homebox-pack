"""Putting a model's answer into an item, without overwriting what a person typed."""

from __future__ import annotations

import copy

from orberad_homebox_pack.limits import (
    CTRL_RE,
    DESC_MAX,
    NAME_MAX,
    NEW_TAGS_PER_ITEM,
    QTY_MAX,
    TAG_NAME_MAX,
    TAGS_PER_ITEM,
)


def _quick_cls(it: dict) -> dict:
    cls = it.get("cls")
    if not isinstance(cls, dict):
        cls = {
            "status": "idle",
            "error": None,
            "model": None,
            "source": None,
            "prev_tags": [],
            "prev_new": [],
            "at": 0.0,
        }
        it["cls"] = cls
        return cls
    cls.setdefault("status", "idle")
    cls.setdefault("error", None)
    cls.setdefault("model", None)
    cls.setdefault("source", None)
    cls.setdefault("prev_tags", [])
    cls.setdefault("prev_new", [])
    cls.setdefault("at", 0.0)
    return cls


def _item_ramble(it: dict) -> str:
    r = it.get("ramble")
    return r if isinstance(r, str) else ""


def _item_vision(it: dict) -> dict | None:
    v = it.get("vision")
    return v if isinstance(v, dict) else None


def _vision_of(res: dict) -> dict:
    r = res if isinstance(res, dict) else {}

    def text(v, maxlen):
        if not isinstance(v, str):
            return ""
        s = CTRL_RE.sub("", v).strip()
        return s[:maxlen]

    tags = []
    seen = set()
    for key in ("tags", "new_tags"):
        val = r.get(key)
        if not isinstance(val, list):
            continue
        for nm in val:
            if not isinstance(nm, str):
                continue
            s = text(nm, TAG_NAME_MAX)
            if not s:
                continue
            cf = s.casefold()
            if cf in seen:
                continue
            seen.add(cf)
            tags.append(s)
            if len(tags) >= TAGS_PER_ITEM:
                break
        if len(tags) >= TAGS_PER_ITEM:
            break
    return {
        "name": text(r.get("name"), NAME_MAX),
        "description": text(r.get("description"), DESC_MAX),
        "tags": tags,
    }


def _known_tag_ids(res: dict, tags: list) -> list:
    """The ids of the tags an answer names that exist."""
    by_name = {}
    if isinstance(tags, list):
        for t in tags:
            if (
                isinstance(t, dict)
                and isinstance(t.get("name"), str)
                and isinstance(t.get("id"), str)
            ):
                by_name.setdefault(t["name"].casefold(), t["id"])
    mapped = []
    seen = set()
    rt = res.get("tags")
    if isinstance(rt, list):
        for nm in rt:
            if not isinstance(nm, str):
                continue
            tid = by_name.get(nm.casefold())
            if tid and tid not in seen:
                seen.add(tid)
                mapped.append(tid)
            if len(mapped) >= TAGS_PER_ITEM:
                break
    return mapped


def _new_tag_names(res: dict) -> list:
    new = []
    seen_new = set()
    rnt = res.get("new_tags")
    if isinstance(rnt, list):
        for nm in rnt:
            if not isinstance(nm, str):
                continue
            s = CTRL_RE.sub("", nm).strip()
            if not s:
                continue
            s = s[:TAG_NAME_MAX]
            cf = s.casefold()
            if cf in seen_new:
                continue
            seen_new.add(cf)
            new.append(s)
            if len(new) >= NEW_TAGS_PER_ITEM:
                break
    return new


def apply_ai(item: dict, res: dict, force: bool, tags: list) -> dict:
    out = copy.deepcopy(item)
    ai = out.setdefault("ai", {})
    prev = copy.deepcopy(ai.get("prev")) if isinstance(ai.get("prev"), dict) else {}
    ai["prev"] = prev
    r = res if isinstance(res, dict) else {}

    def _text(v, maxlen):
        if not isinstance(v, str):
            return ""
        s = CTRL_RE.sub("", v).strip()
        return s[:maxlen]

    rname = _text(r.get("name"), NAME_MAX)
    rdesc = _text(r.get("description"), DESC_MAX)
    rqty = r.get("quantity")
    if not isinstance(rqty, int) or isinstance(rqty, bool) or rqty < 1:
        rqty = 1
    rqty = min(rqty, QTY_MAX)

    cur_name = out.get("name", "") if isinstance(out.get("name"), str) else ""
    if force or cur_name == "" or cur_name == prev.get("name"):
        out["name"] = rname
        prev["name"] = rname
    cur_desc = out.get("description", "") if isinstance(out.get("description"), str) else ""
    if force or cur_desc == "" or cur_desc == prev.get("description"):
        out["description"] = rdesc
        prev["description"] = rdesc
    cur_qty = out.get("quantity", 1)
    if force or cur_qty == 1:
        out["quantity"] = rqty
        prev["quantity"] = rqty

    mapped, new = _known_tag_ids(r, tags), _new_tag_names(r)
    has_user_tags = bool(out.get("tags")) or bool(out.get("new_tags"))
    if force or not has_user_tags:
        ai["suggested_tags"] = mapped
        ai["ai_new"] = new
    model = r.get("model")
    if isinstance(model, str):
        ai["model"] = model
    return out


def apply_classify(item: dict, res: dict, tags: list, now: float) -> dict:
    """PURE: merge a classifier answer into a quick item."""
    r = res if isinstance(res, dict) else {}
    base = copy.deepcopy(item)
    cls_old = base.get("cls") if isinstance(base.get("cls"), dict) else {}
    prev_tags = list(cls_old.get("prev_tags")) if isinstance(cls_old.get("prev_tags"), list) else []
    prev_new = list(cls_old.get("prev_new")) if isinstance(cls_old.get("prev_new"), list) else []
    cur_tags = list(base.get("tags") or []) if isinstance(base.get("tags"), list) else []
    cur_new = list(base.get("new_tags") or []) if isinstance(base.get("new_tags"), list) else []
    untouched = cur_tags == prev_tags and cur_new == prev_new
    rdesc = r.get("description") if isinstance(r.get("description"), str) else ""
    rnotes = r.get("notes") if isinstance(r.get("notes"), str) else ""
    desc = rdesc + ("\n\nNotes: " + rnotes if rnotes else "")
    if len(desc) > DESC_MAX:
        desc = desc[:DESC_MAX]
    if untouched:
        base["tags"] = []
        base["new_tags"] = []
    payload = {
        "name": r.get("name"),
        "description": desc,
        "quantity": r.get("quantity") or 1,
        "tags": r.get("tags") if isinstance(r.get("tags"), list) else [],
        "new_tags": r.get("new_tags") if isinstance(r.get("new_tags"), list) else [],
        "model": r.get("model"),
    }
    ai_prev_desc = None
    if isinstance(base.get("ai"), dict) and isinstance(base["ai"].get("prev"), dict):
        ai_prev_desc = base["ai"]["prev"].get("description")
    base_desc = base.get("description") if isinstance(base.get("description"), str) else ""
    desc_will_apply = base_desc in ("", ai_prev_desc)
    out = apply_ai(base, payload, False, tags)
    cls = out.get("cls")
    if not isinstance(cls, dict):
        cls = _quick_cls(out)
    if desc_will_apply:
        lines = (CTRL_RE.sub("", line) for line in desc.split("\n"))
        clean_desc = "\n".join(lines).strip()[:DESC_MAX]
        out["description"] = clean_desc
        if isinstance(out.get("ai"), dict):
            prev = out["ai"].get("prev")
            if isinstance(prev, dict):
                prev["description"] = clean_desc
    if untouched:
        ai = out.get("ai") if isinstance(out.get("ai"), dict) else {}
        sugg = ai.get("suggested_tags") if isinstance(ai.get("suggested_tags"), list) else []
        ain = ai.get("ai_new") if isinstance(ai.get("ai_new"), list) else []
        out["tags"] = list(sugg[:TAGS_PER_ITEM])
        out["new_tags"] = list(ain[:3])  # a note names at most three
        cls["prev_tags"] = list(out["tags"])
        cls["prev_new"] = list(out["new_tags"])
    cls["model"] = r.get("model") if isinstance(r.get("model"), str) else None
    src = r.get("source")
    cls["source"] = src if src in ("llm", "fallback") else None
    cls["at"] = now
    out["cls"] = cls
    return out
