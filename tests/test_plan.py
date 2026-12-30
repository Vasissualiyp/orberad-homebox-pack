"""The plan of a write and its digest."""

from __future__ import annotations

import copy

from fake_homebox import uid
from orberad_homebox_pack import planning, store
from world import (
    TAG_FELT,
    TAGS,
    add_photo,
    edit,
    make_batch,
    name_item,
    write,
)


def test_plan_of_problems_and_digest_stability(ctx):
    bid = make_batch(ctx)
    _b, pid = add_photo(ctx, bid)
    edit(ctx, bid, op="item-new", after="i1")
    name_item(
        ctx,
        bid,
        "i1",
        "Tin reel",
        description="Red rim",
        quantity=2,
        tags=[TAG_FELT],
        new_tags=["Peripheral", "peripheral"],
    )
    name_item(ctx, bid, "i2", "Paper clips")
    edit(ctx, bid, op="item-new")
    name_item(ctx, bid, "i3", "Left behind", new_tags=["Brass", "peripherals"])
    add_photo(ctx, bid, item="i3")
    edit(ctx, bid, op="skip", key="i3", skip=True)  # so its new tags stay out of the plan
    b = store.load(ctx, bid)
    p1 = planning.plan_of(b, TAGS)
    assert p1["batch"] == bid and p1["target"] == b["target"]
    assert [c["key"] for c in p1["creates"]] == ["i1", "i2"]
    assert p1["creates"][0] == {
        "key": "i1",
        "step": "create",
        "name": "Tin reel",
        "description": "Red rim",
        "quantity": 2,
        "tags": [{"id": TAG_FELT, "name": "felt"}],
        "new_tags": ["Peripheral"],
        "photos": [{"pid": pid, "sha256": b["photos"][pid]["sha256"], "primary": True}],
        "hb_id": None,
    }
    assert p1["new_tags"] == ["Peripheral"]
    assert p1["skipped"] == 1 and p1["written"] == 0 and p1["photos"] == 1
    assert p1["problems"] == []
    assert p1["notes"] == ["an item has no photo: Paper clips"]
    assert planning.plan_of(copy.deepcopy(b), TAGS)["digest"] == p1["digest"]

    def renamed(bb):
        return [{**t, "name": "wool"} if t["id"] == TAG_FELT else t for t in TAGS]

    for mut in (
        lambda bb: bb["items"][0].__setitem__("name", "Other"),
        lambda bb: bb["items"][0].__setitem__("description", "Other"),
        lambda bb: bb["items"][0].__setitem__("quantity", 3),
        lambda bb: bb["items"][0].__setitem__("tags", []),
        lambda bb: bb["items"][0].__setitem__("new_tags", []),
        lambda bb: bb["items"][0]["photos"].append("p12345678"),
        lambda bb: bb["photos"][pid].__setitem__("sha256", "0" * 64),  # a same-size swap
        lambda bb: bb["items"][0].__setitem__("primary", None),
        lambda bb: bb["items"].reverse(),
        lambda bb: bb["target"].__setitem__("name", "Crate Nine"),
        lambda bb: bb.__setitem__("id", "pk-00000000"),
    ):
        bb = copy.deepcopy(b)
        mut(bb)
        assert planning.plan_of(bb, TAGS)["digest"] != p1["digest"]
    assert planning.plan_of(b, renamed(b))["digest"] != p1["digest"]


def test_problems_and_notes(ctx, hb):
    bid = make_batch(ctx)
    add_photo(ctx, bid)
    assert planning.plan(ctx, bid)["problems"] == ["1 items have no name: name or skip them"]
    name_item(ctx, bid, "i1", "Named")
    edit(ctx, bid, op="item-new")
    name_item(ctx, bid, "i2", "Bare")
    p = planning.plan(ctx, bid)
    assert p["problems"] == [] and p["notes"] == ["an item has no photo: Bare"]

    other = make_batch(ctx)
    edit(ctx, other, op="skip", key="i1", skip=True)
    p = planning.plan(ctx, other)
    assert p["creates"] == [] and p["problems"] == ["nothing to write"]


def test_plan_reads_the_tags_of_homebox_afresh(ctx, hb):
    bid = make_batch(ctx)
    add_photo(ctx, bid)
    name_item(ctx, bid, "i1", "Cymbal", tags=[TAG_FELT])
    first = planning.plan(ctx, bid)
    assert first["creates"][0]["tags"] == [{"id": TAG_FELT, "name": "felt"}]
    hb.tags[1]["name"] = "boiled felt"
    second = planning.plan(ctx, bid)
    assert second["creates"][0]["tags"][0]["name"] == "boiled felt"
    assert second["digest"] != first["digest"]
    assert planning.plan_of(store.load(ctx, bid), hb.tags)["digest"] == second["digest"]


def test_too_many_tags_are_said_before_the_write(ctx, hb):
    bid = make_batch(ctx)
    add_photo(ctx, bid)
    many = [{"id": uid(f"tag {n}"), "name": f"tag {n}"} for n in range(8)]
    hb.tags += many
    name_item(ctx, bid, "i1", "Dock", tags=[t["id"] for t in many], new_tags=["a", "b", "c"])
    assert planning.plan(ctx, bid)["problems"] == ["more than 10 tags: Dock"]


def test_a_tag_that_is_gone_is_left_out_and_said(ctx, hb):
    bid = make_batch(ctx, "Crate Seven")
    add_photo(ctx, bid)
    name_item(ctx, bid, "i1", "Dock", tags=[TAG_FELT, uid("a tag of long ago")])
    plan = planning.plan(ctx, bid)
    assert plan["creates"][0]["tags"] == [{"id": TAG_FELT, "name": "felt"}]
    assert plan["notes"] == ["a tag is no longer in Homebox and is left out: Dock"]
    assert write(ctx, bid)["state"] == "done"
    assert hb.bodies[0]["tagIds"] == [TAG_FELT]
