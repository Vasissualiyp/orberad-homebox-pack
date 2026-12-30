"""New, reopened, listed and damaged batches."""

from __future__ import annotations

import json

import pytest

from orberad_homebox_pack import batches, ops, store
from orberad_homebox_pack.limits import BID_RE, MAX_OPEN, PackError
from world import LOFT, MEETING, TRUNK_7, TRUNK_8, add_photo, make_batch, name_item, target, uid


def test_new_reopen_max_open_and_load_errors(ctx):
    b = batches.new_batch(ctx, target(), ref="shelf-tablet 3")
    assert BID_RE.match(b["id"])
    assert b["v"] == 1 and b["state"] == "open" and b["cur"] == "i1"
    assert b["rev"] == 0
    assert b["ref"] == "shelf-tablet 3"
    assert b["ai_auto"] is True and b["progress"] is None
    it = b["items"][0]
    assert it["key"] == "i1" and it["quantity"] == 1
    assert it["photos"] == [] and it["primary"] is None and it["skip"] is False
    assert it["ai"]["status"] == "idle"
    assert it["status"] == "pending" and it["error"] is None and it["hb_id"] is None
    assert batches.new_batch(ctx, target())["id"] == b["id"]
    batches.new_batch(ctx, target(TRUNK_8, "Crate Eight"))
    batches.new_batch(ctx, target(LOFT, "Storeroom"))
    assert MAX_OPEN == 3
    with pytest.raises(PackError) as ei:
        batches.new_batch(ctx, target(MEETING, "Meeting room"))
    assert ei.value.status == 409
    assert str(ei.value) == "too many open batches"
    assert batches.new_batch(ctx, target())["id"] == b["id"]

    for bad in (
        None,
        {},
        {"type": "shelf", "homebox_id": TRUNK_7, "name": "x", "path": []},
        {"type": "location", "homebox_id": "nope", "name": "x", "path": []},
        {"type": "location", "homebox_id": TRUNK_7, "name": "", "path": []},
        {"type": "location", "homebox_id": TRUNK_7, "name": "x\n", "path": []},
        {"type": "location", "homebox_id": TRUNK_7, "name": "x", "path": "a"},
        {"type": "location", "homebox_id": TRUNK_7, "name": "x", "path": ["a"] * 13},
        {"type": "location", "homebox_id": TRUNK_7, "name": "x", "path": [1]},
    ):
        with pytest.raises(PackError) as ei:
            batches.new_batch(ctx, bad)
        assert ei.value.status == 400
    for ref in ("x" * 81, "two\nlines", 7):
        with pytest.raises(PackError) as ei:
            batches.new_batch(ctx, target(), ref=ref)
        assert ei.value.status == 400
    with pytest.raises(PackError) as ei:
        store.load(ctx, "crate-seven")
    assert ei.value.status == 400 and str(ei.value) == "bad id"
    with pytest.raises(PackError) as ei:
        store.load(ctx, "pk-0000beef")
    assert ei.value.status == 404 and str(ei.value) == "no such batch"


def test_batches_summaries(ctx):
    b1 = batches.new_batch(ctx, target())
    add_photo(ctx, b1["id"])
    name_item(ctx, b1["id"], "i1", "Monitor mounting bar")
    ctx.clock.advance(5)
    b2 = batches.new_batch(ctx, target(TRUNK_8, "Crate Eight"))
    rows = batches.batches(ctx)
    assert [r["id"] for r in rows] == [b2["id"], b1["id"]]
    r = rows[1]
    assert r["state"] == "open" and r["items"] == 1 and r["photos"] == 1
    assert r["named"] == 1 and r["target"]["name"] == "Crate Seven"
    assert "created" in r and "updated" in r
    assert r["expires_in_days"] == 7


def test_expiry_days_count_down(ctx):
    bid = make_batch(ctx)
    ctx.clock.advance(2 * 86400 + 60)
    assert batches.batches(ctx)[0]["expires_in_days"] == 5
    assert batches.view(ctx, store.load(ctx, bid))["describe"] is False


def test_damaged_batch_is_never_overwritten(ctx):
    bid = make_batch(ctx)
    p = ctx.root / bid / "batch.json"
    p.write_text("a torn playbill")
    with pytest.raises(PackError) as ei:
        store.load(ctx, bid)
    assert ei.value.status == 409 and str(ei.value) == "damaged batch"
    with pytest.raises(PackError) as ei:
        ops.apply(ctx, bid, {"op": "item-new", "expect_rev": 0}, 0)
    assert ei.value.status == 409 and str(ei.value) == "damaged batch"
    assert p.read_text() == "a torn playbill"
    p.write_text(json.dumps({"v": 1, "id": bid}))
    with pytest.raises(PackError) as ei:
        store.load(ctx, bid)
    assert ei.value.status == 409 and str(ei.value) == "damaged batch"


def test_the_item_type_is_a_target_too(ctx):
    b = batches.new_batch(
        ctx, {"type": "item", "homebox_id": uid("Network switch"), "name": "Switch", "path": []}
    )
    assert b["target"]["type"] == "item"
