"""Take a photo into a batch and hand it out again."""

from __future__ import annotations

import hashlib
import secrets

from orberad_homebox_pack import pictures
from orberad_homebox_pack.limits import (
    DIM_MAX,
    DIM_MIN,
    MAX_ITEMS,
    MAX_PER_ITEM,
    MAX_PHOTOS,
    PHOTO_MAX,
    PID_RE,
    SOURCES,
    STORE_MAX,
    THUMB_DIM_MAX,
    THUMB_MAX,
    PackError,
    bad,
)
from orberad_homebox_pack.store import (
    _atomic_write,
    _check_open,
    _find_item,
    _item_by_key,
    _load_unlocked,
    _locked,
    _named,
    _new_item,
    _next_key,
    _photo_path,
    _save,
    _store_bytes_unlocked,
    _thumb_path,
)


def photo_bytes(ctx, bid: str, pid: str, thumb: bool = False) -> tuple[bytes, str]:
    if not isinstance(pid, str) or not PID_RE.match(pid):
        raise bad("bad pid")
    with _locked(ctx):
        b = _load_unlocked(ctx, bid)
        meta = b.get("photos", {}).get(pid)
        if not isinstance(meta, dict) or meta.get("fmt") not in ("jpg", "png"):
            raise PackError(404, "not_found", "no such photo")
        fmt = meta["fmt"]
        if thumb and meta.get("thumb"):
            tp = _thumb_path(ctx, bid, pid)
            if tp.is_file():
                try:
                    return tp.read_bytes(), "jpg"
                except OSError:
                    pass
        fp = _photo_path(ctx, bid, pid, fmt)
        try:
            return fp.read_bytes(), fmt
        except OSError:
            raise PackError(404, "not_found", "no such photo") from None


def _clean_thumb(thumb) -> bytes | None:
    """A small JPEG with its metadata removed, or None: a bad thumbnail is dropped silently."""
    if not isinstance(thumb, (bytes, bytearray, memoryview)) or len(thumb) > THUMB_MAX:
        return None
    try:
        data = pictures.strip(bytes(thumb))
    except PackError:
        return None
    info = pictures.image_info(data)
    if info is None or info[2] != "jpg":
        return None
    return data if 0 < info[0] <= THUMB_DIM_MAX and 0 < info[1] <= THUMB_DIM_MAX else None


def _clean_image(image) -> tuple[bytes, int, int, str]:
    if not isinstance(image, (bytes, bytearray, memoryview)):
        raise bad("bad image")
    if len(image) > PHOTO_MAX:
        raise PackError(413, "too_large", "photo too large")
    raw = pictures.strip(bytes(image))
    info = pictures.image_info(raw)
    if info is None or not (DIM_MIN <= info[0] <= DIM_MAX and DIM_MIN <= info[1] <= DIM_MAX):
        raise bad("bad image")
    return (raw, *info)


def _target_item(b: dict, item) -> tuple[str, dict]:
    """The item a photo goes to: the current one, a new one, or a named one."""
    if item is None:
        key = b["cur"]
        it = _find_item(b, key)
        if it is None:
            raise bad("bad key")
    elif item == "new":
        if len(b["items"]) >= MAX_ITEMS:
            raise PackError(409, "full", f"too many items ({MAX_ITEMS})")
        key = _next_key(b)
        it = _new_item(key)
        b["items"].append(it)
        b["cur"] = key
    else:
        it = _item_by_key(b, item)
        key = item
    if len(it.get("photos", [])) >= MAX_PER_ITEM:
        raise PackError(409, "full", f"item is full ({MAX_PER_ITEM} photos)")
    return key, it


def _new_pid(ctx, b: dict, fmt: str) -> str:
    for _ in range(100):
        cand = "p" + secrets.token_hex(4)
        if cand not in b["photos"] and not _photo_path(ctx, b["id"], cand, fmt).exists():
            return cand
    raise PackError(503, "busy", "pack store busy")


def _describes_itself(ctx, b: dict, it: dict, was_empty: bool) -> bool:
    """Whether the first photo of an item is to be sent to the picture model by itself."""
    if not (ctx.limits.auto_describe and b.get("ai_auto", True) and ctx.vision_queue):
        return False
    if ctx.models.vision is None:
        return False
    if b.get("quick"):
        return not it.get("vision")
    return was_empty and not _named(it)


def _queue_describe(ctx, b: dict, it: dict, pid: str) -> None:
    try:
        ctx.vision_queue.submit({"bid": b["id"], "key": it["key"], "pid": pid, "force": False})
    except PackError as exc:
        it["ai"]["status"] = "failed"
        it["ai"]["error"] = str(exc)
        _save(ctx, b)


def add_photo(
    ctx, bid: str, image: bytes, thumb: bytes | None, item: str | None, src: str
) -> tuple[dict, str]:
    if src not in SOURCES:
        raise bad("bad source")
    raw, w, h, fmt = _clean_image(image)
    tdata = _clean_thumb(thumb)
    with _locked(ctx):
        b = _load_unlocked(ctx, bid)
        _check_open(b)
        if sum(len(it.get("photos", [])) for it in b["items"]) >= MAX_PHOTOS:
            raise PackError(409, "full", f"batch is full ({MAX_PHOTOS} photos)")
        _key, it = _target_item(b, item)
        if _store_bytes_unlocked(ctx) + len(raw) + len(tdata or b"") > STORE_MAX:
            raise PackError(507, "storage_full", "pack storage full")
        pid = _new_pid(ctx, b, fmt)
        was_empty = not it.get("photos")
        _atomic_write(_photo_path(ctx, bid, pid, fmt), raw)
        if tdata is not None:
            _atomic_write(_thumb_path(ctx, bid, pid), tdata)
        now = ctx.clock.now()
        it["photos"].append(pid)
        if it.get("primary") is None:
            it["primary"] = pid
        b["photos"][pid] = {
            "w": w,
            "h": h,
            "bytes": len(raw),
            "fmt": fmt,
            "src": src,
            "at": now,
            "thumb": bool(tdata),
            "sha256": hashlib.sha256(raw).hexdigest(),
        }
        auto = _describes_itself(ctx, b, it, was_empty)
        if auto:
            it["ai"]["status"] = "queued"
            it["ai"]["error"] = None
        b["rev"] += 1
        b["updated"] = now
        _save(ctx, b)
        if auto:
            _queue_describe(ctx, b, it, pid)
    ctx.changed(bid, b["rev"])
    return b, pid
