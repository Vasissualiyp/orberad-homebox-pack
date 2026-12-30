"""Every op, the checks before it and the invariants after it."""

from __future__ import annotations

import pytest

from orberad_homebox_pack import batches, ops, store
from orberad_homebox_pack.limits import QTY_MAX, PackError
from world import (
    TAG_CABLES,
    TAG_FELT,
    add_photo,
    assert_invariants,
    edit,
    make_batch,
    name_item,
    rev,
    target,
)


def keys(view: dict) -> list:
    return [it["key"] for it in view["items"]]


def pids(item: dict) -> list:
    return [p["pid"] for p in item["photos"]]


def item(view: dict, key: str) -> dict:
    return next(it for it in view["items"] if it["key"] == key)


def two_photos(ctx):
    bid = make_batch(ctx)
    _b, p1 = add_photo(ctx, bid)
    _b, p2 = add_photo(ctx, bid)
    return bid, p1, p2


def test_item_set_and_the_view(ctx):
    bid, p1, _p2 = two_photos(ctx)
    before = rev(ctx, bid)
    v = name_item(
        ctx,
        bid,
        "i1",
        "  Felt doorstop  ",
        description="Black, glued",
        quantity=2,
        tags=[TAG_FELT],
        new_tags=["supplies"],
    )
    assert v["rev"] == before + 1
    assert v["items"][0]["name"] == "Felt doorstop" and v["items"][0]["quantity"] == 2
    assert v["counts"] == {"items": 1, "named": 1, "skipped": 0, "photos": 2}
    assert v["items"][0]["photos"][0]["pid"] == p1
    assert "fmt" not in v["items"][0]["photos"][0]
    assert "intent" not in v["items"][0] and "photo_intent" not in v["items"][0]
    assert v["describe"] is False


def test_item_new_current_skip_primary(ctx):
    bid, _p1, p2 = two_photos(ctx)
    v = edit(ctx, bid, op="item-new", after="i1")
    assert keys(v) == ["i1", "i2"] and v["cur"] == "i2"
    v = edit(ctx, bid, op="item-new")
    assert keys(v) == ["i1", "i2", "i3"] and v["cur"] == "i3"
    assert edit(ctx, bid, op="current", key="i1")["cur"] == "i1"
    v = edit(ctx, bid, op="skip", key="i2", skip=True)
    assert v["items"][1]["skip"] is True and v["counts"]["skipped"] == 1
    assert edit(ctx, bid, op="primary", key="i1", pid=p2)["items"][0]["primary"] == p2
    assert_invariants(ctx, bid)


def test_item_move(ctx):
    bid = make_batch(ctx)
    edit(ctx, bid, op="item-new")
    edit(ctx, bid, op="item-new")
    assert keys(edit(ctx, bid, op="item-move", key="i3", before="i1")) == ["i3", "i1", "i2"]
    assert keys(edit(ctx, bid, op="item-move", key="i3", before=None)) == ["i1", "i2", "i3"]
    assert keys(edit(ctx, bid, op="item-move", key="i1", before="i3")) == ["i2", "i1", "i3"]
    assert keys(edit(ctx, bid, op="item-move", key="i1", before="i1")) == ["i2", "i1", "i3"]
    with pytest.raises(PackError):
        edit(ctx, bid, op="item-move", key="i1", before="i9")
    assert_invariants(ctx, bid)


def test_photo_move_and_split(ctx):
    bid, p1, p2 = two_photos(ctx)
    edit(ctx, bid, op="item-new")
    v = edit(ctx, bid, op="photo-move", pid=p2, to="i2")
    assert pids(v["items"][0]) == [p1] and v["items"][0]["primary"] == p1
    assert pids(v["items"][1]) == [p2] and v["items"][1]["primary"] == p2
    assert_invariants(ctx, bid)
    v = edit(ctx, bid, op="photo-move", pid=p1, to="new-after")
    assert keys(v)[:2] == ["i1", "i3"]
    assert v["items"][0]["photos"] == [] and v["items"][0]["primary"] is None
    assert pids(v["items"][1]) == [p1]
    assert_invariants(ctx, bid)

    _b, p3 = add_photo(ctx, bid, item="i3")
    v = edit(ctx, bid, op="split", key="i3", pid=p1)
    at = keys(v).index("i3")
    assert pids(v["items"][at]) == [p3]
    assert pids(v["items"][at + 1]) == [p1] and v["items"][at + 1]["primary"] == p1
    assert_invariants(ctx, bid)


def test_merge(ctx):
    bid = make_batch(ctx)
    add_photo(ctx, bid)
    edit(ctx, bid, op="item-new")
    name_item(
        ctx, bid, "i1", "Steel hook", description="", tags=[TAG_CABLES], new_tags=["hardware"]
    )
    add_photo(ctx, bid, item="i1")
    edit(ctx, bid, op="item-set", key="i2", description="Hung on the grid")
    v = edit(ctx, bid, op="merge", key="i1", into="i2")
    assert "i1" not in keys(v)
    into = item(v, "i2")
    assert into["name"] == "Steel hook" and into["description"] == "Hung on the grid"
    assert into["tags"] == [TAG_CABLES] and into["new_tags"] == ["hardware"]
    assert len(into["photos"]) == 2
    assert_invariants(ctx, bid)

    edit(ctx, bid, op="item-new")
    v = edit(ctx, bid, op="item-new")
    second_last, last = keys(v)[-2:]
    edit(ctx, bid, op="current", key=second_last)
    v = edit(ctx, bid, op="merge", key=second_last)  # into the next one by default
    assert second_last not in keys(v) and v["cur"] == last
    assert_invariants(ctx, bid)
    with pytest.raises(PackError) as ei:  # the last item has no next one
        edit(ctx, bid, op="merge", key=keys(v)[-1])
    assert ei.value.status == 400


def test_photo_delete_removes_the_files_and_picks_a_new_primary(ctx):
    bid, p1, p2 = two_photos(ctx)
    edit(ctx, bid, op="primary", key="i1", pid=p1)
    full = ctx.root / bid / f"{p1}.jpg"
    small = ctx.root / bid / f"{p1}.t.jpg"
    assert full.exists() and small.exists()
    v = edit(ctx, bid, op="photo-delete", pid=p1)
    assert v["items"][0]["primary"] == p2
    assert not full.exists() and not small.exists()
    assert p1 not in store.load(ctx, bid)["photos"]
    assert_invariants(ctx, bid)


def test_item_delete_and_the_last_item(ctx):
    bid, p1, _p2 = two_photos(ctx)
    edit(ctx, bid, op="item-new")
    victim = store.load(ctx, bid)["items"][0]["key"]
    v = edit(ctx, bid, op="item-delete", key=victim)
    assert victim not in keys(v)
    assert not (ctx.root / bid / f"{p1}.jpg").exists()
    assert_invariants(ctx, bid)
    with pytest.raises(PackError) as ei:
        edit(ctx, bid, op="item-delete", key=v["items"][0]["key"])
    assert ei.value.status == 400
    assert_invariants(ctx, bid)


def test_validation_and_rev_conflict(ctx):
    bid, _p1, _p2 = two_photos(ctx)
    now = rev(ctx, bid)
    with pytest.raises(PackError) as ei:
        ops.apply(ctx, bid, {"op": "item-paint", "expect_rev": now}, now)
    assert ei.value.status == 400 and str(ei.value) == "unknown op"
    with pytest.raises(PackError) as ei:
        ops.apply(ctx, bid, {"op": "current", "expect_rev": now, "key": "i1", "colour": 1}, now)
    assert ei.value.status == 400 and str(ei.value) == "unknown field"
    bad_sets = [
        {"key": "i1", "name": ["Wire"]},
        {"key": "i1", "quantity": 0},
        {"key": "i1", "quantity": True},
        {"key": "i1", "quantity": QTY_MAX + 1},
        {"key": "i1", "tags": ["felt"]},
        {"key": "i1", "tags": [TAG_FELT] * 11},
        {"key": "i1", "new_tags": ["part"] * 6},
        {"key": "i1", "new_tags": ["w" * 41]},
        {"key": "i1", "new_tags": [""]},
        {"key": "i7", "name": "Wire"},
    ]
    for fields in bad_sets:
        with pytest.raises(PackError) as ei:
            ops.apply(ctx, bid, {"op": "item-set", "expect_rev": now, **fields}, now)
        assert ei.value.status == 400, fields
    for op in (
        {"op": "primary", "key": "i1", "pid": "p0000beef"},
        {"op": "skip", "key": "i1", "skip": 1},
    ):
        with pytest.raises(PackError) as ei:
            ops.apply(ctx, bid, {"expect_rev": now, **op}, now)
        assert ei.value.status == 400
    assert rev(ctx, bid) == now  # a refusal changes nothing

    fresh = batches.view(ctx, store.load(ctx, bid))
    with pytest.raises(PackError) as ei:
        ops.apply(ctx, bid, {"op": "current", "expect_rev": now, "key": "i1"}, now - 1)
    assert ei.value.status == 409 and ei.value.code == "batch_changed"
    assert str(ei.value) == "batch changed"
    assert ei.value.extra["batch"] == fresh


def test_a_description_keeps_its_line_breaks_other_control_chars_refused(ctx):
    bid = make_batch(ctx)
    v = edit(ctx, bid, op="item-set", key="i1", description="two cables\r\none\tknot")
    assert v["items"][0]["description"] == "two cables\none\tknot"
    for bad_text in ("clip\x00", "\x1bdock", "wi\x7fre"):
        with pytest.raises(PackError) as ei:
            edit(ctx, bid, op="item-set", key="i1", description=bad_text)
        assert ei.value.status == 400
    with pytest.raises(PackError):  # no newline in a name
        edit(ctx, bid, op="item-set", key="i1", name="stage\nleft")


def test_new_batch_after_target_is_shared_by_ops(ctx):
    b = batches.new_batch(ctx, target())
    assert edit(ctx, b["id"], op="item-new")["cur"] == "i2"


def test_merge_keeps_both_notes_and_what_the_photo_showed(ctx):
    bid = make_batch(ctx)
    edit(ctx, bid, op="item-new")
    edit(ctx, bid, op="ramble", key="i1", text="from the attic", mode="replace")
    edit(ctx, bid, op="ramble", key="i2", text="one string is missing", mode="replace")
    b = store.load(ctx, bid)
    b["items"][0]["vision"] = {"name": "Dock", "description": "", "tags": []}
    with store._locked(ctx):
        store._save(ctx, b)
    into = item(edit(ctx, bid, op="merge", key="i1", into="i2"), "i2")
    assert into["ramble"] == "one string is missing\nfrom the attic"
    assert into["vision"]["name"] == "Dock"
    edit(ctx, bid, op="item-new")
    edit(ctx, bid, op="ramble", key="i3", text="x" * 3990, mode="replace")
    with pytest.raises(PackError) as ei:
        edit(ctx, bid, op="merge", key="i3", into="i2")
    assert ei.value.status == 409 and "too long" in str(ei.value)
    assert_invariants(ctx, bid)


def test_marks_that_turn_the_text_around_are_refused(ctx):
    bid = make_batch(ctx)
    with pytest.raises(PackError):
        name_item(ctx, bid, "i1", "lid\u202egnp.exe")
    v = edit(ctx, bid, op="ramble", key="i1", text="a\u2066b\nc", mode="replace")
    assert v["items"][0]["ramble"] == "ab\nc"
