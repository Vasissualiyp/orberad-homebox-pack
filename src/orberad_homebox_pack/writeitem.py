"""One item's way into Homebox, safe to repeat after any interruption.

Before each POST the intent is saved. When the answer is lost, the next run looks in Homebox
for what appeared since, instead of sending the same thing again.
"""

from __future__ import annotations

import hashlib

from orberad_homebox_pack.batches import view
from orberad_homebox_pack.hbwrite import Writer, refused
from orberad_homebox_pack.ledger import (
    _ledger_upsert_unlocked,
    _row,
    known_ids,
    mark_touched,
    own_row,
)
from orberad_homebox_pack.limits import PackError, bad
from orberad_homebox_pack.store import (
    _finish_partial,
    _item_by_key,
    _load_unlocked,
    _locked,
    _photo_path,
    _touch,
    load,
)
from orberad_homebox_pack.writing import _err_text, _mark_item_error, _progress_done, change_item

SETTLE_S = 30.0
UNSURE = "Cannot tell whether this item was made in Homebox: look there, then decide"
UNSURE_PHOTO = "Cannot tell which photos of this item arrived: look in Homebox, then decide"
STILL_BUSY = "Homebox may still be busy with it: wait half a minute, then Retry"


def _snapshot(ctx, bid: str, key: str) -> tuple[dict, dict]:
    b = load(ctx, bid)
    return b, _item_by_key(b, key)


def _set(**fields):
    return lambda b, it: it.update(fields)


def _record(ctx, bid: str, key: str, hb_id: str, updated_at, adopted: bool = False) -> None:
    """Keep the ledger row of an item up to date."""
    with _locked(ctx):
        it = _item_by_key(_load_unlocked(ctx, bid), key)
        name = it.get("name", "").strip()
        _ledger_upsert_unlocked(ctx, _row(ctx, bid, key, hb_id, name, updated_at, adopted))


def _remember(ctx, bid: str, key: str, writer: Writer, hb_id: str) -> None:
    """Read `updatedAt` after a step, so that a half-written item can be undone too."""
    state = writer.item_state(hb_id)
    _record(ctx, bid, key, hb_id, state.get("updatedAt") if state else None)


def _made(ctx, bid: str, key: str, hb_id: str, adopted: bool = False) -> bool:
    """Under one lock: the item has an id, no intent, and a ledger row."""

    def keep(b, it):
        it["hb_id"] = hb_id
        it["intent"] = None
        row = _row(ctx, bid, key, hb_id, it.get("name", "").strip(), None, adopted)
        _ledger_upsert_unlocked(ctx, row)

    return change_item(ctx, bid, key, keep)


def reconcile(ctx, bid: str, key: str, writer: Writer, cont: dict) -> str | None:
    """An item whose answer was lost. Returns "create" (nothing was made), the id of the item
    found, or None when the item is left for later or for a person."""
    mine = own_row(ctx, bid, key)
    if mine:  # stopped after the ledger was written and before the batch was
        return mine["hb_id"] if _made(ctx, bid, key, mine["hb_id"]) else None
    _b, it = _snapshot(ctx, bid, key)
    intent = it["intent"]
    before = intent.get("before")
    found = None if before is None else writer.same_name(cont, it["name"].strip())
    if found is None:
        _mark_item_error(ctx, bid, key, UNSURE, status="unsure")
        return None
    known = known_ids(ctx)
    new = [i for i in found if i not in before and i not in known]
    if not new:
        if ctx.clock.now() - float(intent.get("at", 0)) > SETTLE_S:
            change_item(ctx, bid, key, _set(intent=None))
            return "create"
        _mark_item_error(ctx, bid, key, STILL_BUSY)
        return None
    if len(new) == 1 and writer.item_text(new[0]) == (it["description"], it["quantity"]):
        return new[0] if _made(ctx, bid, key, new[0], adopted=True) else None
    _mark_item_error(ctx, bid, key, UNSURE, status="unsure")
    return None


def _tag_ids(it: dict, tags_created: dict) -> list:
    ids = list(it.get("tags") or [])
    for nm in it.get("new_tags") or []:
        tid = tags_created.get(nm.casefold())
        if tid and tid not in ids:
            ids.append(tid)
    return ids


def _create(ctx, bid, key, writer: Writer, cont, tags_created) -> str | None:
    _b, it = _snapshot(ctx, bid, key)
    name = it.get("name", "").strip()
    before = writer.same_name(cont, name)
    intent = {"at": ctx.clock.now(), "before": before}
    if not change_item(ctx, bid, key, _set(intent=intent)):
        return None
    try:
        hb_id = writer.create_item(
            name,
            it.get("description", ""),
            it.get("quantity", 1),
            cont["location_id"],
            _tag_ids(it, tags_created),
            parent_id=cont.get("parent_id"),
        )
    except Exception as exc:
        # a refusal of Homebox, or of our own checks, means that nothing was sent or made
        if refused(exc) or (isinstance(exc, PackError) and exc.code == "bad_request"):
            change_item(ctx, bid, key, _set(intent=None))
        _mark_item_error(ctx, bid, key, _err_text(exc))
        return None
    return hb_id if _made(ctx, bid, key, hb_id) else None


def _ensure_item(ctx, bid, key, writer: Writer, cont, tags_created) -> str | None:
    _b, it = _snapshot(ctx, bid, key)
    hb_id = it.get("hb_id")
    if hb_id:
        return hb_id
    if it.get("intent"):
        found = reconcile(ctx, bid, key, writer, cont)
        if found != "create":
            return found
    hb_id = _create(ctx, bid, key, writer, cont, tags_created)
    if hb_id:
        _remember(ctx, bid, key, writer, hb_id)
    return hb_id


def _arrived(pid: str):
    def done(b, it):
        it["photo_intent"] = None
        if pid not in it["written_photos"]:
            it["written_photos"].append(pid)

    return done


def _settle_photo(ctx, bid, key, writer: Writer, hb_id) -> bool:
    """An upload whose answer was lost: count what appeared since."""
    _b, it = _snapshot(ctx, bid, key)
    intent = it.get("photo_intent")
    if not intent:
        return True
    new = [a for a in writer.attachments(hb_id)[0] if a not in intent["before"]]
    if not new and ctx.clock.now() - intent["at"] <= SETTLE_S:
        _mark_item_error(ctx, bid, key, STILL_BUSY)
        return False
    if len(new) > 1:
        _mark_item_error(ctx, bid, key, UNSURE_PHOTO, status="unsure")
        return False
    done = _arrived(intent["pid"]) if new else _set(photo_intent=None)
    return change_item(ctx, bid, key, done)


def _upload(ctx, bid, key, writer: Writer, hb_id, pid: str, primary: bool) -> bool:
    b, _it = _snapshot(ctx, bid, key)
    meta = b["photos"].get(pid)
    if not meta:
        return True
    try:
        data = _photo_path(ctx, bid, pid, meta["fmt"]).read_bytes()
    except OSError:
        _mark_item_error(ctx, bid, key, "no such photo")
        return False
    if hashlib.sha256(data).hexdigest() != meta.get("sha256"):
        _mark_item_error(ctx, bid, key, "photo changed on disk")
        return False
    before, updated_at = writer.attachments(hb_id)
    if updated_at != (own_row(ctx, bid, key) or {}).get("updated_at"):
        mark_touched(ctx, bid, hb_id)
    intent = {"at": ctx.clock.now(), "pid": pid, "before": before}
    if not change_item(ctx, bid, key, _set(photo_intent=intent)):
        return False
    try:
        writer.upload_photo(hb_id, data, f"{pid}.{meta['fmt']}", primary)
    except Exception as exc:
        if refused(exc):
            change_item(ctx, bid, key, _set(photo_intent=None))
        _mark_item_error(ctx, bid, key, _err_text(exc))
        return False
    return change_item(ctx, bid, key, _arrived(pid))


def _ensure_photos(ctx, bid, key, writer: Writer, hb_id) -> bool:
    if not _settle_photo(ctx, bid, key, writer, hb_id):
        return False
    _b, it = _snapshot(ctx, bid, key)
    photos = it.get("photos") or []
    primary = it.get("primary") if it.get("primary") in photos else next(iter(photos), None)
    for pid in sorted(photos, key=lambda p: p != primary):
        if pid in it["written_photos"]:
            continue
        if not _upload(ctx, bid, key, writer, hb_id, pid, pid == primary):
            return False
        _remember(ctx, bid, key, writer, hb_id)
    return True


def _finish_item(ctx, bid, key) -> None:
    def finish(b, it):
        it["status"] = "written"
        it["error"] = None
        _progress_done(b)

    change_item(ctx, bid, key, finish)


def _process_item(ctx, bid, key, writer: Writer, cont, tags_created, failed_new) -> None:
    _b, it = _snapshot(ctx, bid, key)
    if it.get("skip") or it.get("status") in ("written", "unsure"):
        return
    if not it.get("hb_id"):
        for nm in it.get("new_tags") or []:
            if nm.casefold() in failed_new:
                _mark_item_error(ctx, bid, key, failed_new[nm.casefold()])
                return
    try:
        hb_id = _ensure_item(ctx, bid, key, writer, cont, tags_created)
        if hb_id and _ensure_photos(ctx, bid, key, writer, hb_id):
            _finish_item(ctx, bid, key)
    except Exception as exc:
        _mark_item_error(ctx, bid, key, _err_text(exc))


def resolve(ctx, bid: str, key: str, choice: str) -> dict:
    """A person decides an "unsure" item: it is "there" in Homebox, or it is to be made anew."""
    if choice not in ("there", "new"):
        raise bad("bad choice")
    with _locked(ctx):
        b = _load_unlocked(ctx, bid)
        if b.get("state") != "partial":
            raise PackError(409, "closed", "nothing to decide in this batch")
        it = _item_by_key(b, key)
        if it.get("status") != "unsure":
            raise PackError(409, "closed", "nothing to decide for this item")
        status = "written" if choice == "there" else "pending"
        it.update(status=status, error=None, intent=None, photo_intent=None)
        _finish_partial(b)
        _touch(ctx, b)
        snap = view(ctx, b)
    ctx.changed(bid, b["rev"])
    return snap
