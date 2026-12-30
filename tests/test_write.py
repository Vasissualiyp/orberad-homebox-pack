"""Writing a batch: order, refusals, retries and interruption."""

from __future__ import annotations

import pytest

from fake_homebox import LOC, TAG
from orberad_homebox_pack import batches, ledger, ops, photos, planning, store, writing
from orberad_homebox_pack.hbwrite import Writer
from orberad_homebox_pack.limits import PackError
from world import (
    add_photo,
    edit,
    make_batch,
    name_item,
    named_batch,
    wait_for,
    write,
)


def two_item_batch(ctx):
    bid = make_batch(ctx, "Crate Seven")
    _b, p1 = add_photo(ctx, bid)
    _b, p2 = add_photo(ctx, bid)
    name_item(
        ctx,
        bid,
        "i1",
        "Tin reel",
        description="Red rim",
        quantity=2,
        tags=[TAG["felt"]],
        new_tags=["Peripheral"],
    )
    edit(ctx, bid, op="item-new", after="i1")
    _b, p3 = add_photo(ctx, bid, item="i2")
    name_item(ctx, bid, "i2", "Paper clips", new_tags=["labels"])
    edit(ctx, bid, op="primary", key="i1", pid=p2)  # so it is uploaded first
    return bid, p1, p2, p3


def commit(ctx, bid, digest):
    return writing.commit(ctx, bid, digest, Writer(ctx).list_tags(force=True), wait=True)


def test_commit_exact_order_and_digest(ctx, hb):
    bid, p1, p2, p3 = two_item_batch(ctx)
    digest = planning.plan(ctx, bid)["digest"]
    with pytest.raises(PackError) as ei:
        commit(ctx, bid, "0" * 64)
    assert ei.value.status == 409 and str(ei.value) == "plan changed: review again"
    assert ei.value.code == "plan_changed"
    assert store.load(ctx, bid)["state"] == "open" and hb.writes == []
    v = commit(ctx, bid, digest)
    assert v["state"] == "done" and v["progress"] == {"done": 2, "total": 2}
    hb1, hb2 = hb.created
    assert [i["hb_id"] for i in v["items"]] == [hb1, hb2]
    assert hb.writes == [
        ("POST", "/tags"),
        ("POST", "/tags"),
        ("POST", "/items"),
        ("POST", f"/items/{hb1}/attachments"),
        ("POST", f"/items/{hb1}/attachments"),
        ("POST", "/items"),
        ("POST", f"/items/{hb2}/attachments"),
    ]
    assert [t["name"] for t in hb.tags_created] == ["labels", "Peripheral"]
    ids = {t["name"]: t["id"] for t in hb.tags_created}
    assert hb.bodies[0] == {
        "name": "Tin reel",
        "description": "Red rim",
        "quantity": 2,
        "locationId": LOC["Crate Seven"],
        "tagIds": [TAG["felt"], ids["Peripheral"]],
    }
    assert hb.bodies[1]["tagIds"] == [ids["labels"]]
    assert [a[:2] for a in hb.attachments] == [
        (hb1, f"{p2}.jpg"),
        (hb1, f"{p1}.jpg"),
        (hb2, f"{p3}.jpg"),
    ]
    assert [a[3] for a in hb.attachments] == [True, False, True]
    assert v["items"][0]["status"] == "written" and v["items"][0]["error"] is None
    assert v["items"][0]["written_photos"] == [p2, p1]
    assert v["items"][1]["written_photos"] == [p3]
    rows = ledger.ledger(ctx, 50, bid)
    assert len(rows) == 2
    for row in rows:
        assert row["undone"] is False and row["batch"] == bid and row["adopted"] is False
        assert row["updated_at"] == hb.items[row["hb_id"]]["updatedAt"]
    assert ledger.ledger(ctx, 1, bid)[0]["key"] == "i2"
    with pytest.raises(PackError) as ei:  # a done batch takes no photo and no second write
        add_photo(ctx, bid)
    assert ei.value.status == 409 and str(ei.value) == "batch is closed"
    with pytest.raises(PackError) as ei:
        commit(ctx, bid, digest)
    assert ei.value.status == 409 and str(ei.value) == "batch is closed"


def test_commit_blocking_problems(ctx, hb):
    bid = make_batch(ctx, "Crate Seven")
    add_photo(ctx, bid)
    digest = planning.plan(ctx, bid)["digest"]
    with pytest.raises(PackError) as ei:
        commit(ctx, bid, digest)
    assert ei.value.status == 400
    assert str(ei.value) == "1 items have no name: name or skip them"
    assert store.load(ctx, bid)["state"] == "open"
    name_item(ctx, bid, "i1", "Tin reel")  # an item without a photo is only a note
    edit(ctx, bid, op="item-new")
    name_item(ctx, bid, "i2", "Paper clips")
    assert write(ctx, bid)["state"] == "done"


def test_commit_item3_error_then_retry(ctx, hb):
    bid = named_batch(ctx, "One", "Two", "Three")
    hb.fail_next("POST", "/items", "none")  # pass the first
    hb.fail_next("POST", "/items", "none")
    hb.fail_next("POST", "/items", "400")
    v = write(ctx, bid)
    assert v["state"] == "partial"
    assert [it["status"] for it in v["items"]] == ["written", "written", "error"]
    assert v["items"][2]["error"] == "homebox answered 400"
    assert v["items"][2]["hb_id"] is None
    assert v["progress"] == {"done": 3, "total": 3}
    assert [r["key"] for r in ledger.ledger(ctx, 50, bid)] == ["i1", "i2"]
    v = write(ctx, bid)
    assert v["state"] == "done"
    assert [it["status"] for it in v["items"]] == ["written"] * 3
    assert len(hb.created) == 3
    assert [r["key"] for r in ledger.ledger(ctx, 50, bid)] == ["i1", "i2", "i3"]


def test_commit_photo_failure_retry_only_the_missing_photo(ctx, hb):
    bid = make_batch(ctx, "Crate Seven")
    _b, p1 = add_photo(ctx, bid)
    _b, p2 = add_photo(ctx, bid)
    name_item(ctx, bid, "i1", "Tin reel")
    hb.fail_next("POST", "/attachments", "none")
    hb.fail_next("POST", "/attachments", "400")
    v = write(ctx, bid)
    assert v["state"] == "partial"
    it = v["items"][0]
    assert it["status"] == "error" and it["error"] == "homebox answered 400"
    iid = it["hb_id"]
    assert iid and it["written_photos"] == [p1]
    assert len(hb.items[iid]["attachments"]) == 1
    # the ledger already knows the half-written item, so that it can be undone
    row = ledger.ledger(ctx, 50, bid)[0]
    assert row["hb_id"] == iid and row["updated_at"] == hb.items[iid]["updatedAt"]
    plan = planning.plan(ctx, bid)
    assert plan["creates"][0]["step"] == "finish" and plan["creates"][0]["hb_id"] == iid
    hb.writes.clear()
    v = write(ctx, bid)
    assert v["state"] == "done" and v["items"][0]["written_photos"] == [p1, p2]
    assert hb.writes == [("POST", f"/items/{iid}/attachments")]
    assert hb.attachments[-1][1] == f"{p2}.jpg" and hb.created == [iid]
    rows = ledger.ledger(ctx, 50, bid)
    assert len(rows) == 1 and rows[0]["updated_at"] == hb.items[iid]["updatedAt"]


def test_commit_container_failure_and_tag_failure(ctx, hb):
    bid = named_batch(ctx, "Tin reel")
    edit(ctx, bid, op="item-set", key="i1", new_tags=["fresh"])
    hb.fail_next("GET", "/locations/", "500")
    v = write(ctx, bid)
    assert v["state"] == "partial"
    assert v["items"][0]["status"] == "error"
    assert v["items"][0]["error"] == "homebox answered 500"
    assert hb.created == [] and ledger.ledger(ctx, 50, bid) == []

    other = named_batch(ctx, "Tape", "Lens", place="Crate Eight")
    edit(ctx, other, op="item-set", key="i1", new_tags=["paper"])
    edit(ctx, other, op="item-set", key="i2", new_tags=["carnival"])
    hb.fail_next("POST", "/tags", "400")  # tags are made in name order: "carnival" first
    v = write(ctx, other)
    assert v["state"] == "partial"
    assert [it["status"] for it in v["items"]] == ["written", "error"]


def test_two_connection_failures_end_the_run(ctx, hb):
    bid = named_batch(ctx, "One", "Two", "Three", "Four")
    hb.fail_next("POST", "/items", "cut_before", times=2)
    v = write(ctx, bid)
    assert v["state"] == "partial"
    assert [it["status"] for it in v["items"]] == ["error", "error", "pending", "pending"]
    assert v["progress"] == {"done": 2, "total": 4}
    assert hb.writes.count(("POST", "/items")) == 2
    assert ctx.homebox.forgotten >= 3


def test_on_change_is_published(ctx, hb):
    seen = []
    ctx.bus = type("Bus", (), {"publish": staticmethod(seen.append)})()
    bid = named_batch(ctx, "Tin reel")
    seen.clear()
    write(ctx, bid)
    assert seen and {e.data["id"] for e in seen} == {bid}


def test_a_write_in_a_thread_holds_the_batch_and_releases_it(ctx, hb):
    bid = named_batch(ctx, "Tin reel")
    plan = planning.plan(ctx, bid)
    hb.fail_next("POST", "/items", "hold")
    v = writing.commit(ctx, bid, plan["digest"], Writer(ctx).list_tags())
    assert v["state"] == "writing"
    assert hb.holding.wait(5)
    assert store.load(ctx, bid)["state"] == "writing"  # not taken for an interrupted one
    for refused in (
        lambda: commit(ctx, bid, plan["digest"]),
        lambda: edit(ctx, bid, op="item-new"),
        lambda: batches.discard(ctx, bid),
    ):
        with pytest.raises(PackError) as ei:
            refused()
        assert ei.value.code == "writing"
    assert batches.gc(ctx, ctx.clock.now() + 30 * 86400)["removed"] == []
    hb.release()
    assert wait_for(lambda: store.load(ctx, bid)["state"] == "done")
    assert len(hb.created) == 1


def test_a_write_interrupted_by_a_restart_becomes_partial_and_retry_finishes(ctx, hb):
    bid = named_batch(ctx, "Tin reel")
    b = store.load(ctx, bid)
    b["state"] = "writing"  # as a server that was stopped leaves it: nobody holds the lock
    with store._locked(ctx):
        store._save(ctx, b)
    b = store.load(ctx, bid)
    assert b["state"] == "partial"
    assert b["items"][0]["status"] == "error"
    assert b["items"][0]["error"] == "interrupted: press Retry"
    assert write(ctx, bid)["state"] == "done"
    assert len(hb.created) == 1


def test_a_refused_item_can_be_skipped_to_finish_the_batch(ctx, hb):
    bid = named_batch(ctx, "One", "Two")
    hb.fail_next("POST", "/items", "none")
    hb.fail_next("POST", "/items", "400")
    assert write(ctx, bid)["state"] == "partial"
    for op in ({"op": "skip", "key": "i1", "skip": True}, {"op": "item-new"}, {}):
        with pytest.raises(PackError) as ei:
            edit(ctx, bid, **op)
        assert ei.value.code == "closed"
    v = edit(ctx, bid, op="skip", key="i2", skip=True)
    assert v["state"] == "done"


def test_a_photo_changed_on_disk_is_not_sent(ctx, hb):
    bid = make_batch(ctx, "Crate Seven")
    _b, pid = add_photo(ctx, bid)
    name_item(ctx, bid, "i1", "Tin reel")
    path = ctx.root / bid / f"{pid}.jpg"
    path.write_bytes(photos.photo_bytes(ctx, bid, pid)[0] + b"x")
    v = write(ctx, bid)
    assert v["items"][0]["error"] == "photo changed on disk" and hb.attachments == []


def test_a_written_batch_keeps_ops_out(ctx, hb):
    bid = named_batch(ctx, "Tin reel")
    write(ctx, bid)
    now = store.load(ctx, bid)["rev"]
    with pytest.raises(PackError) as ei:
        ops.apply(ctx, bid, {"op": "item-new", "expect_rev": now}, now)
    assert ei.value.code == "closed"
