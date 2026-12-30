"""What the hourly cleanup deletes, and what it keeps."""

from __future__ import annotations

import time

from orberad_homebox_pack import batches, ledger, store
from orberad_homebox_pack.limits import KEEP_DONE_S, KEEP_OPEN_S, UNDO_S
from world import add_photo, make_batch, named_batch, write


def set_updated(ctx, bid: str, updated: float, state: str | None = None) -> None:
    b = store.load(ctx, bid)
    b["updated"] = updated
    b["state"] = state or b["state"]
    with store._locked(ctx):
        store._save(ctx, b)


def row(ts: float, name: str, hb_id: str) -> dict:
    return {
        "ts": ts,
        "batch": "pk-00000000",
        "key": "i1",
        "hb_id": hb_id,
        "name": name,
        "updated_at": None,
        "undone": False,
    }


def test_gc_ages_and_ledger(ctx, hb):
    now = ctx.clock.now()
    open_bid = make_batch(ctx)
    add_photo(ctx, open_bid)
    set_updated(ctx, open_bid, now - KEEP_OPEN_S - 1)
    kept_bid = make_batch(ctx)
    add_photo(ctx, kept_bid)
    set_updated(ctx, kept_bid, now - 10)
    done_bid = named_batch(ctx, "Reel")
    write(ctx, done_bid)
    pid = next(iter(store.load(ctx, done_bid)["photos"]))
    full = ctx.root / done_bid / f"{pid}.jpg"
    thumb = ctx.root / done_bid / f"{pid}.t.jpg"
    set_updated(ctx, done_bid, now - KEEP_DONE_S - 1)
    partial_bid = make_batch(ctx)
    add_photo(ctx, partial_bid)
    set_updated(ctx, partial_bid, now - KEEP_OPEN_S - 1, state="partial")
    with store._locked(ctx):
        rows = ledger._read_ledger_unlocked(ctx)
        rows += [row(now - 31 * 86400, "long ago", "x"), row(now - 1, "just now", "y")]
        ledger._write_ledger_unlocked(ctx, rows)

    res = batches.gc(ctx, now)
    assert set(res["removed"]) == {open_bid, partial_bid}
    assert res["photos_freed"] == 3  # one of the open, the done and the partial batch
    assert not (ctx.root / open_bid).exists() and not (ctx.root / partial_bid).exists()
    assert store.load(ctx, kept_bid)["photos"]
    assert not full.exists() and not thumb.exists()
    b = store.load(ctx, done_bid)
    assert b["photos"] == {}
    assert b["items"][0]["photos"] == [] and b["items"][0]["primary"] is None
    names = [r["name"] for r in ledger.ledger(ctx, 100)]
    assert "long ago" not in names and "just now" in names
    assert (ctx.root / "ledger.jsonl").stat().st_mode & 0o777 == 0o600


def test_gc_uses_the_clock_of_the_context(ctx):
    bid = make_batch(ctx)
    assert batches.gc(ctx) == {"removed": [], "photos_freed": 0}
    ctx.clock.advance(KEEP_OPEN_S + 1)
    assert batches.gc(ctx)["removed"] == [bid]


def test_a_written_batch_goes_after_its_photos(ctx, hb):
    bid = named_batch(ctx, "Reel")
    write(ctx, bid)
    ctx.clock.advance(KEEP_DONE_S + 1)
    assert batches.gc(ctx) == {"removed": [], "photos_freed": 1}
    ctx.clock.advance(UNDO_S - 10)
    assert batches.gc(ctx)["removed"] == []
    ctx.clock.advance(20)
    assert batches.gc(ctx)["removed"] == [bid] and not (ctx.root / bid).exists()
    assert ledger.ledger(ctx, 5, bid)[0]["name"] == "Reel"  # the list of what was written stays


def test_a_damaged_batch_does_not_keep_its_photos_for_ever(ctx):
    bid = make_batch(ctx)
    add_photo(ctx, bid)
    (ctx.root / bid / "batch.json").write_text("{")
    now = time.time()
    assert batches.gc(ctx, now)["removed"] == [] and (ctx.root / bid).exists()
    assert batches.gc(ctx, now + KEEP_OPEN_S + 60)["removed"] == [bid]
    assert not (ctx.root / bid).exists()
