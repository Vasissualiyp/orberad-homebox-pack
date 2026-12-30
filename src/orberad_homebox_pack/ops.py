"""Editing a batch: one function per op, all checked against the revision the person saw."""

from __future__ import annotations

from orberad_homebox_pack.batches import view
from orberad_homebox_pack.limits import (
    _OP_FIELDS,
    CTRL_RE,
    DESC_MAX,
    KEY_RE,
    MAX_ITEMS,
    MAX_PER_ITEM,
    NAME_MAX,
    NEW_TAGS_PER_ITEM,
    OPS,
    QTY_MAX,
    RAMBLE_MAX,
    TAG_NAME_MAX,
    TAGS_PER_ITEM,
    UUID_RE,
    PackError,
    bad,
)
from orberad_homebox_pack.merge import _item_ramble, _item_vision, _quick_cls
from orberad_homebox_pack.store import (
    _check_open,
    _find_item_index,
    _finish_partial,
    _fix_primary,
    _item_by_key,
    _load_unlocked,
    _locked,
    _new_item,
    _next_key,
    _touch,
    _unlink_photo,
)


def _clean_text(v, maxlen: int, multiline: bool = False) -> str:
    if not isinstance(v, str):
        raise bad("bad item")
    # a description typed in the phone's textarea keeps its line breaks (and tabs); every other
    # control char is refused
    if multiline:
        v = v.replace("\r\n", "\n").replace("\r", "\n")
        if CTRL_RE.search(v.replace("\n", "").replace("\t", "")):
            raise bad("bad item")
    elif CTRL_RE.search(v):
        raise bad("bad item")
    return v.strip()[:maxlen]


def _clean_tag_list(v, name_mode: bool) -> list:
    if not isinstance(v, list):
        raise bad("bad tag")
    if len(v) > (NEW_TAGS_PER_ITEM if name_mode else TAGS_PER_ITEM):
        raise bad("bad tag")
    out = []
    seen = set()
    for entry in v:
        if not isinstance(entry, str):
            raise bad("bad tag")
        if name_mode:
            s = entry.strip()
            if not s or len(s) > TAG_NAME_MAX or CTRL_RE.search(entry):
                raise bad("bad tag")
            key = s.casefold()
        else:
            if not UUID_RE.match(entry):
                raise bad("bad tag")
            s = key = entry
        if key not in seen:
            seen.add(key)
            out.append(s)
    return out


def _find_photo_item(b: dict, pid):
    if not isinstance(pid, str):
        return None, None
    for it in b.get("items", []):
        if pid in (it.get("photos") or []):
            return it, _find_item_index(b, it["key"])
    return None, None


def _clean_ramble_text(v: str) -> str:
    s = v.replace("\r\n", "\n").replace("\r", "\n")
    return "\n".join(CTRL_RE.sub("", line) for line in s.split("\n"))


def _check_room_for_item(items: list) -> None:
    if len(items) >= MAX_ITEMS:
        raise PackError(409, "full", f"too many items ({MAX_ITEMS})")


def _op_item_new(b: dict, op: dict):
    items = b["items"]
    _check_room_for_item(items)
    after = op.get("after")
    nk = _next_key(b)
    if after is None:
        items.append(_new_item(nk))
    else:
        idx = None
        if isinstance(after, str) and KEY_RE.match(after):
            idx = _find_item_index(b, after)
        if idx is None:
            raise bad("bad key")
        items.insert(idx + 1, _new_item(nk))
    b["cur"] = nk


def _op_item_set(b: dict, op: dict):
    it = _item_by_key(b, op.get("key"))
    fields = {}
    if "name" in op:
        fields["name"] = _clean_text(op["name"], NAME_MAX)
    if "description" in op:
        fields["description"] = _clean_text(op["description"], DESC_MAX, multiline=True)
    if "quantity" in op:
        q = op["quantity"]
        if not isinstance(q, int) or isinstance(q, bool) or not (1 <= q <= QTY_MAX):
            raise bad("bad item")
        fields["quantity"] = q
    if "tags" in op:
        fields["tags"] = _clean_tag_list(op["tags"], False)
    if "new_tags" in op:
        fields["new_tags"] = _clean_tag_list(op["new_tags"], True)
    it.update(fields)


def _op_item_move(b: dict, op: dict):
    """Put an item before another one, or at the end. Items are written in this order."""
    it = _item_by_key(b, op.get("key"))
    before = op.get("before")
    if before is not None:
        other = _item_by_key(b, before)
        if other is it:
            return
    items = b["items"]
    items.remove(it)
    items.insert(len(items) if before is None else _find_item_index(b, before), it)


def _op_current(b: dict, op: dict):
    b["cur"] = _item_by_key(b, op.get("key"))["key"]


def _op_skip(b: dict, op: dict):
    it = _item_by_key(b, op.get("key"))
    if not isinstance(op.get("skip"), bool):
        raise bad("bad op")
    it["skip"] = op["skip"]


def _op_primary(b: dict, op: dict):
    it = _item_by_key(b, op.get("key"))
    pid = op.get("pid")
    if not isinstance(pid, str) or pid not in (it.get("photos") or []):
        raise bad("bad photo")
    it["primary"] = pid


def _split_off(b: dict, src: dict, pid: str) -> None:
    """A new item after `src` that takes its photo `pid`."""
    items = b["items"]
    _check_room_for_item(items)
    idx = _find_item_index(b, src["key"])
    ni = _new_item(_next_key(b))
    src["photos"].remove(pid)
    _fix_primary(src)
    ni["photos"] = [pid]
    ni["primary"] = pid
    items.insert(idx + 1, ni)


def _op_photo_move(b: dict, op: dict):
    pid = op.get("pid")
    src, _idx = _find_photo_item(b, pid)
    if src is None:
        raise bad("bad photo")
    to = op.get("to")
    if to == "new-after":
        _split_off(b, src, pid)
        return
    tgt = _item_by_key(b, to)
    if tgt is src:
        return
    if len(tgt.get("photos") or []) >= MAX_PER_ITEM:
        raise PackError(409, "full", f"item is full ({MAX_PER_ITEM} photos)")
    src["photos"].remove(pid)
    _fix_primary(src)
    tgt["photos"].append(pid)
    if tgt.get("primary") is None:
        tgt["primary"] = pid


def _op_photo_delete(b: dict, op: dict):
    pid = op.get("pid")
    owner, _idx = _find_photo_item(b, pid)
    if owner is None:
        raise bad("bad photo")
    owner["photos"].remove(pid)
    _fix_primary(owner)
    b["photos"].pop(pid, None)
    return [pid]


def _op_split(b: dict, op: dict):
    it = _item_by_key(b, op.get("key"))
    pid = op.get("pid")
    if not isinstance(pid, str) or pid not in (it.get("photos") or []):
        raise bad("bad photo")
    _split_off(b, it, pid)


def _op_merge(b: dict, op: dict):
    items = b["items"]
    it = _item_by_key(b, op.get("key"))
    if op.get("into") is not None:
        tgt = _item_by_key(b, op.get("into"))
    else:
        idx = _find_item_index(b, it["key"])
        if idx is None or idx + 1 >= len(items):
            raise bad("bad key")
        tgt = items[idx + 1]
    if tgt is it:
        raise bad("bad key")
    if len(tgt.get("photos") or []) + len(it.get("photos") or []) > MAX_PER_ITEM:
        raise PackError(409, "full", f"item is full ({MAX_PER_ITEM} photos)")
    for field in ("name", "description"):
        if not (isinstance(tgt.get(field), str) and tgt[field].strip()):
            tgt[field] = it.get(field, "")
    for field in ("tags", "new_tags"):
        if not tgt.get(field):
            tgt[field] = list(it.get(field) or [])
    notes = [text for text in (_item_ramble(tgt), _item_ramble(it)) if text.strip()]
    if len("\n".join(notes)) > RAMBLE_MAX:
        raise PackError(409, "full", "the two notes are too long for one item")
    if notes:
        tgt["ramble"] = "\n".join(notes)
    if _item_vision(tgt) is None and _item_vision(it) is not None:
        tgt["vision"] = it["vision"]
    tgt["photos"].extend(it.get("photos") or [])
    _fix_primary(tgt)
    if b.get("cur") == it["key"]:
        b["cur"] = tgt["key"]
    items.remove(it)


def _op_item_delete(b: dict, op: dict):
    items = b["items"]
    it = _item_by_key(b, op.get("key"))
    if len(items) <= 1:
        raise bad("cannot remove the last item")
    idx = _find_item_index(b, it["key"])
    gone = list(it.get("photos") or [])
    for pid in gone:
        b["photos"].pop(pid, None)
    items.remove(it)
    if b.get("cur") == it["key"]:
        b["cur"] = items[min(idx, len(items) - 1)]["key"]
    return gone


def _op_ramble(b: dict, op: dict):
    it = _item_by_key(b, op.get("key"))
    text = op.get("text")
    mode = op.get("mode")
    if not isinstance(text, str) or mode not in ("append", "replace"):
        raise bad("bad op")
    clean = _clean_ramble_text(text)
    old = _item_ramble(it)
    if mode == "replace":
        new = clean
    elif old and clean:
        new = old + "\n" + clean
    else:
        new = old or clean
    if len(new) > RAMBLE_MAX:
        raise bad("too long")
    _quick_cls(it)
    it["ramble"] = new


_HANDLERS = {
    "item-new": _op_item_new,
    "item-set": _op_item_set,
    "item-move": _op_item_move,
    "current": _op_current,
    "skip": _op_skip,
    "primary": _op_primary,
    "photo-move": _op_photo_move,
    "photo-delete": _op_photo_delete,
    "split": _op_split,
    "merge": _op_merge,
    "item-delete": _op_item_delete,
    "ramble": _op_ramble,
}


def _check_op(op) -> str:
    if not isinstance(op, dict):
        raise bad("bad op")
    name = op.get("op")
    if name not in OPS:
        raise bad("unknown op")
    if any(k not in _OP_FIELDS[name] for k in op):
        raise bad("unknown field")
    return name


def _check_rev(ctx, b: dict, op: dict, expect_rev) -> None:
    stale = (
        not isinstance(expect_rev, int)
        or isinstance(expect_rev, bool)
        or expect_rev != b["rev"]
        or (
            "expect_rev" in op
            and (isinstance(op.get("expect_rev"), bool) or op.get("expect_rev") != b["rev"])
        )
    )
    if stale:
        raise PackError(409, "batch_changed", "batch changed", extra={"batch": view(ctx, b)})


def _check_partial_skip(b: dict, op: dict) -> None:
    """In a half-written batch only an item that Homebox never saw may still be skipped, so that
    one refused item does not block the end of the batch."""
    if op.get("op") != "skip":
        _check_open(b)
    it = _item_by_key(b, op.get("key"))
    if it.get("hb_id") or it.get("intent") or it.get("status") == "written":
        raise PackError(409, "closed", "batch is closed")


def apply(ctx, bid: str, op: dict, expect_rev: int) -> dict:
    with _locked(ctx):
        b = _load_unlocked(ctx, bid)
        if b["state"] == "partial":
            _check_partial_skip(b, op if isinstance(op, dict) else {"op": None})
        else:
            _check_open(b)
        name = _check_op(op)
        _check_rev(ctx, b, op, expect_rev)
        removed = _HANDLERS[name](b, op) or []
        _finish_partial(b)
        _touch(ctx, b)
        for pid in removed:
            _unlink_photo(ctx, bid, pid)
        snap = view(ctx, b)
    ctx.changed(bid, b["rev"])
    if name == "ramble":
        return _auto_fill(ctx, b, op["key"]) or snap
    return snap


def _auto_fill(ctx, b: dict, key: str) -> dict | None:
    """A quick batch that asked for it sends every new note to the text model."""
    it = _item_by_key(b, key)
    if not (b.get("auto_fill") and ctx.models.text is not None and _item_ramble(it).strip()):
        return None
    from orberad_homebox_pack import jobs_text

    try:
        return jobs_text.classify_item(ctx, b["id"], key)
    except PackError:
        return None
