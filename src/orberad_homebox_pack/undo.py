"""Take back what a batch created, item by item, only while nobody has touched it since."""

from __future__ import annotations

import contextlib

from orberad_homebox_pack.hbwrite import Writer
from orberad_homebox_pack.ledger import _read_ledger_unlocked, mark_undone
from orberad_homebox_pack.limits import BID_RE, UNDO_S, PackError, bad
from orberad_homebox_pack.planning import digest_of
from orberad_homebox_pack.store import (
    _find_item,
    _finish_partial,
    _load_unlocked,
    _locked,
    _touch,
    writer_lock,
)
from orberad_homebox_pack.writing import _err_text

CHANGED = "changed in Homebox since; delete it there"


def _record_problem(ctx, row: dict) -> str | None:
    """What the ledger alone says against undoing a row."""
    if row.get("undone"):
        return "already undone"
    try:
        ts = float(row.get("ts"))
    except (TypeError, ValueError):
        ts = 0.0
    if ctx.clock.now() - ts > UNDO_S:
        return "too old to undo"
    if row.get("adopted"):
        return "found after an interruption; delete it in Homebox"
    if row.get("touched"):
        return CHANGED
    if not row.get("updated_at"):
        return "cannot be checked; delete it in Homebox"
    if not row.get("hb_id"):
        return "already gone"
    return None


def _why_not(ctx, row: dict, writer: Writer) -> str | None:
    """The first reason why this row may not be undone, or None."""
    why = _record_problem(ctx, row)
    if why:
        return why
    try:
        state = writer.item_state(row["hb_id"])
        if state is None:
            return "already gone"
        if state["name"] != row.get("name") or state["updatedAt"] != row.get("updated_at"):
            return CHANGED
        if writer.has_content(row["hb_id"]):
            return "has things in it"
    except Exception as exc:
        return _err_text(exc)
    return None


def _rows(ctx, bid: str, keys) -> list:
    if not isinstance(bid, str) or not BID_RE.match(bid):
        raise bad("bad id")
    if keys is not None and (
        not isinstance(keys, (list, tuple)) or not all(isinstance(k, str) for k in keys)
    ):
        raise bad("bad key")
    with _locked(ctx):
        rows = _read_ledger_unlocked(ctx)
    rows = [r for r in rows if r.get("batch") == bid]
    if keys is None:
        return [r for r in rows if not r.get("undone")]
    return [r for r in rows if r.get("key") in set(keys)]


def _undo_plan(ctx, bid: str, keys, writer: Writer) -> dict:
    out = []
    for r in _rows(ctx, bid, keys):
        why = _why_not(ctx, r, writer)
        out.append(
            {
                "key": r.get("key"),
                "name": r.get("name") if isinstance(r.get("name"), str) else "",
                "hb_id": r.get("hb_id"),
                "updated_at": r.get("updated_at"),
                "ok": why is None,
                "why": why,
            }
        )
    plan = {"batch": bid, "rows": out}
    return {**plan, "digest": digest_of("undo", plan)}


@contextlib.contextmanager
def _not_writing(ctx, bid: str):
    """No write of this batch runs meanwhile. A batch that is no longer kept has none."""
    with _locked(ctx):
        try:
            _load_unlocked(ctx, bid)
        except PackError as error:
            if error.code not in ("not_found", "damaged"):
                raise
            handle = None
        else:
            handle = writer_lock(ctx, bid)
    try:
        yield
    finally:
        if handle:
            handle.close()


def undo_plan(ctx, bid: str, keys: list | None = None) -> dict:
    with _not_writing(ctx, bid):
        pass
    writer = Writer(ctx)
    writer.forget()
    return _undo_plan(ctx, bid, keys, writer)


def _forget_item(ctx, bid: str, key: str, hb_id: str) -> None:
    """In a half-written batch the undone item is skipped, so that Retry does not look for it."""
    with _locked(ctx):
        try:
            b = _load_unlocked(ctx, bid)
        except PackError:
            return
        it = _find_item(b, key)
        if b["state"] != "partial" or it is None or it.get("hb_id") != hb_id:
            return
        if it["status"] == "written":
            return
        it.update(hb_id=None, status="pending", error=None, skip=True)
        it.update(written_photos=[], photo_intent=None)
        _finish_partial(b)
        _touch(ctx, b)


def _delete_row(ctx, bid: str, row: dict, writer: Writer) -> tuple[bool, str | None]:
    """Look once more, delete, and write the ledger before anything else happens."""
    recorded = next((r for r in _rows(ctx, bid, [row["key"]]) if r["hb_id"] == row["hb_id"]), None)
    why = "already gone" if recorded is None else _why_not(ctx, recorded, writer)
    if why:
        return False, why
    try:
        writer.delete_item(row["hb_id"])
    except Exception as exc:
        return False, _err_text(exc)
    mark_undone(ctx, bid, row["hb_id"])
    _forget_item(ctx, bid, row["key"], row["hb_id"])
    return True, None


def undo(ctx, bid: str, keys: list | None, digest: str) -> dict:
    """Only the confirm route calls this, after it consumed the person's grant."""
    with _not_writing(ctx, bid):
        return _undo(ctx, bid, keys, digest)


def _undo(ctx, bid: str, keys: list | None, digest: str) -> dict:
    writer = Writer(ctx)
    writer.forget()
    fresh = _undo_plan(ctx, bid, keys, writer)
    if digest != fresh["digest"]:
        raise PackError(409, "plan_changed", "plan changed: review again")
    out = []
    for row in fresh["rows"]:
        done, why = False, row["why"]
        if row["ok"]:
            done, why = _delete_row(ctx, bid, row, writer)
        out.append(
            {
                "key": row["key"],
                "name": row["name"],
                "hb_id": row["hb_id"],
                "ok": done,
                "why": why,
                "done": done,
            }
        )
    writer.forget()
    ctx.changed(bid, None)
    return {"rows": out, "digest": digest}
