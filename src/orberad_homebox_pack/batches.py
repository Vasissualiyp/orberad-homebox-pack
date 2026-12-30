"""Make, list, show, discard and expire batches."""

from __future__ import annotations

import copy
import math
import secrets
import shutil

from orberad_homebox_pack.ledger import _read_ledger_unlocked, _write_ledger_unlocked
from orberad_homebox_pack.limits import (
    CTRL_RE,
    KEEP_DONE_S,
    KEEP_OPEN_S,
    KEEP_QUICK_OPEN_S,
    LEDGER_KEEP_S,
    LIVE_S,
    MAX_OPEN,
    MAX_QUICK_OPEN,
    REF_MAX,
    TYPES,
    UNDO_S,
    UUID_RE,
    PackError,
    bad,
)
from orberad_homebox_pack.store import (
    _bd,
    _load_unlocked,
    _locked,
    _named,
    _new_item,
    _save,
    _unlink_photo,
    batch_ids,
)


def _clean_target(target) -> dict:
    if not isinstance(target, dict):
        raise bad("bad target")
    typ = target.get("type")
    hid = target.get("homebox_id")
    name = target.get("name")
    path = target.get("path")
    if typ not in TYPES:
        raise bad("bad target")
    if not isinstance(hid, str) or not UUID_RE.match(hid):
        raise bad("bad target")
    if not isinstance(name, str) or CTRL_RE.search(name):
        raise bad("bad target")
    name = name.strip()
    if not (1 <= len(name) <= 80):
        raise bad("bad target")
    if not isinstance(path, list) or len(path) > 12:
        raise bad("bad target")
    clean_path = []
    for part in path:
        if not isinstance(part, str) or CTRL_RE.search(part) or len(part.strip()) > 80:
            raise bad("bad target")
        clean_path.append(part.strip())
    return {"type": typ, "homebox_id": hid, "name": name, "path": clean_path}


def _check_new(ref, quick, auto_fill) -> None:
    if not isinstance(quick, bool):
        raise bad("bad quick")
    if not isinstance(auto_fill, bool):
        raise bad("bad auto_fill")
    if ref is not None and (not isinstance(ref, str) or len(ref) > REF_MAX or CTRL_RE.search(ref)):
        raise bad("bad ref")


def _reuse_or_count(ctx, tgt: dict, quick: bool) -> tuple[dict | None, int]:
    """Under the lock: the open batch of this target and kind, or how many of the kind are open."""
    open_count = 0
    for bid in batch_ids(ctx):
        try:
            bb = _load_unlocked(ctx, bid)
        except PackError:
            continue
        if bb.get("state") != "open" or bool(bb.get("quick")) != quick:
            continue
        if (
            bb["target"].get("type") == tgt["type"]
            and bb["target"].get("homebox_id") == tgt["homebox_id"]
        ):
            return bb, open_count
        open_count += 1
    return None, open_count


def _new_id(ctx) -> str:
    for _ in range(100):
        cand = "pk-" + secrets.token_hex(4)
        if not _bd(ctx, cand).exists():
            return cand
    raise PackError(503, "busy", "pack store busy")


def new_batch(ctx, target: dict, ref=None, quick: bool = False, auto_fill: bool = False) -> dict:
    tgt = _clean_target(target)
    _check_new(ref, quick, auto_fill)
    with _locked(ctx):
        found, open_count = _reuse_or_count(ctx, tgt, quick)
        if found is not None:
            return found
        if open_count >= (MAX_QUICK_OPEN if quick else MAX_OPEN):
            raise PackError(409, "full", "too many open batches")
        now = ctx.clock.now()
        b = {
            "v": 1,
            "id": _new_id(ctx),
            "created": now,
            "updated": now,
            "rev": 0,
            "state": "open",
            "target": tgt,
            "ref": ref,
            "cur": "i1",
            "ai_auto": True,
            "items": [_new_item("i1")],
            "photos": {},
            "progress": None,
        }
        if quick:
            b["quick"] = True
            b["auto_fill"] = auto_fill
        _save(ctx, b)
        return b


def _expires_in_days(b: dict, now: float) -> int | None:
    """Days until the hourly cleanup deletes the batch; None for one that is kept."""
    if b.get("state") not in ("open", "partial"):
        return None
    keep = KEEP_QUICK_OPEN_S if b.get("quick") and b["state"] == "open" else KEEP_OPEN_S
    return max(0, math.ceil((keep - (now - float(b.get("updated", 0)))) / 86400))


def batches(ctx) -> list:
    now = ctx.clock.now()
    with _locked(ctx):
        out = []
        for bid in batch_ids(ctx):
            try:
                b = _load_unlocked(ctx, bid)
            except PackError:
                continue
            row = {
                "id": b["id"],
                "state": b["state"],
                "target": copy.deepcopy(b["target"]),
                "items": len(b["items"]),
                "photos": sum(len(it.get("photos", [])) for it in b["items"]),
                "named": sum(1 for it in b["items"] if _named(it)),
                "updated": b["updated"],
                "created": b["created"],
                "expires_in_days": _expires_in_days(b, now),
            }
            if b.get("quick"):
                row["quick"] = True
            out.append(row)
        out.sort(key=lambda x: (x.get("created", 0), x.get("id", "")), reverse=True)
        return out


def live(ctx) -> dict | None:
    """The newest open quick batch updated within LIVE_S, its view, else None."""
    now = ctx.clock.now()
    best = None
    with _locked(ctx):
        for bid in batch_ids(ctx):
            try:
                b = _load_unlocked(ctx, bid)
            except PackError:
                continue
            if b.get("state") != "open" or not b.get("quick"):
                continue
            upd = float(b.get("updated", 0))
            if now - upd > LIVE_S:
                continue
            if best is None or (upd, str(b["id"])) > (
                float(best.get("updated", 0)),
                str(best["id"]),
            ):
                best = b
        return view(ctx, best) if best is not None else None


def _counts(b: dict) -> dict:
    items = b.get("items", [])
    return {
        "items": len(items),
        "named": sum(1 for it in items if _named(it)),
        "skipped": sum(1 for it in items if it.get("skip")),
        "photos": sum(len(it.get("photos", [])) for it in items),
    }


def _photo_info(pid: str, meta: dict) -> dict:
    return {
        "pid": pid,
        "w": meta.get("w"),
        "h": meta.get("h"),
        "bytes": meta.get("bytes"),
        "src": meta.get("src"),
        "thumb": bool(meta.get("thumb")),
    }


def view(ctx, b: dict) -> dict:
    """What a page or another plugin sees of a batch: photos as objects, no write bookkeeping."""
    out = copy.deepcopy(b)
    out["describe"] = ctx.models.vision is not None
    for it in out.get("items", []):
        it.pop("intent", None)
        it.pop("photo_intent", None)
        ph = list(it.get("photos") or [])
        if ph and isinstance(ph[0], dict):
            it["photos"] = [dict(x) for x in ph]
        else:
            it["photos"] = [_photo_info(pid, b.get("photos", {}).get(pid, {})) for pid in ph]
    out["counts"] = _counts(b)
    if b.get("quick"):
        out["quick"] = True
        out["auto_fill"] = bool(b.get("auto_fill"))
        out["classify"] = ctx.models.text is not None
    return out


def discard(ctx, bid: str) -> None:
    with _locked(ctx):
        b = _load_unlocked(ctx, bid)
        if b.get("state") == "writing":
            raise PackError(409, "writing", "batch is being written")
        shutil.rmtree(_bd(ctx, bid), ignore_errors=True)
        ctx.ai_failures.pop(bid, None)


def _remove(ctx, b: dict, removed: list) -> int:
    shutil.rmtree(_bd(ctx, b["id"]), ignore_errors=True)
    removed.append(b["id"])
    ctx.ai_failures.pop(b["id"], None)
    return len(b.get("photos", {}))


def _drop_done_photos(ctx, b: dict, now: float) -> int:
    pids = list(b.get("photos", {}).keys())
    if not pids:
        return 0
    for pid in pids:
        _unlink_photo(ctx, b["id"], pid)
    b["photos"] = {}
    for it in b["items"]:
        it["photos"] = []
        it["primary"] = None
    b["rev"] += 1
    b["updated"] = now
    _save(ctx, b)
    return len(pids)


def _dead(ctx, bid: str, now: float) -> bool:
    """A directory that holds no readable batch and has been left alone for a week."""
    try:
        return now - _bd(ctx, bid).stat().st_mtime > KEEP_OPEN_S
    except OSError:
        return False


def _expired(b: dict, now: float) -> bool:
    age = now - float(b.get("updated", 0))
    if b.get("state") == "done":  # its photos went before; now nothing can be undone either
        return age > UNDO_S
    if b.get("state") == "open" and b.get("quick"):
        return age > KEEP_QUICK_OPEN_S
    return b.get("state") in ("open", "partial") and age > KEEP_OPEN_S


def gc(ctx, now: float | None = None) -> dict:
    now = ctx.clock.now() if now is None else float(now)
    removed: list = []
    photos_freed = 0
    if not ctx.root.is_dir():  # nothing was ever stored: the hourly run makes no directory
        return {"removed": removed, "photos_freed": photos_freed}
    with _locked(ctx):
        for bid in batch_ids(ctx):
            try:
                b = _load_unlocked(ctx, bid)
            except PackError as error:
                if error.code in ("not_found", "damaged") and _dead(ctx, bid, now):
                    shutil.rmtree(_bd(ctx, bid), ignore_errors=True)
                    removed.append(bid)
                continue
            if _expired(b, now):
                photos_freed += _remove(ctx, b, removed)
            elif b.get("state") == "done" and now - float(b.get("updated", 0)) > KEEP_DONE_S:
                photos_freed += _drop_done_photos(ctx, b, now)
        rows = _read_ledger_unlocked(ctx)
        keep = [r for r in rows if now - _row_ts(r) <= LEDGER_KEEP_S]
        if len(keep) != len(rows):
            _write_ledger_unlocked(ctx, keep)
    return {"removed": removed, "photos_freed": photos_freed}


def _row_ts(row: dict) -> float:
    try:
        return float(row.get("ts"))
    except (TypeError, ValueError):
        return 0.0
