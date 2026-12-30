"""No item is made twice, whatever gets lost on the way."""

from __future__ import annotations

from orberad_homebox_pack import ledger, planning, store, undo, writeitem
from orberad_homebox_pack.writing import change_item
from world import named_batch, write


def items_of(hb, name: str) -> int:
    return len(hb.named(name))


def test_a_lost_answer_after_create_is_adopted_not_repeated(ctx, hb):
    bid = named_batch(ctx, "Reel")
    hb.fail_next("POST", "/items", "cut_after")
    v = write(ctx, bid)
    assert v["state"] == "partial" and v["items"][0]["hb_id"] is None
    assert items_of(hb, "Reel") == 1
    assert planning.plan(ctx, bid)["creates"][0]["step"] == "check"
    v = write(ctx, bid)
    assert v["state"] == "done" and items_of(hb, "Reel") == 1
    assert v["items"][0]["hb_id"] == hb.created[0]
    assert len(hb.items[hb.created[0]]["attachments"]) == 1
    assert ledger.ledger(ctx, 5, bid)[0]["adopted"] is True
    assert undo.undo_plan(ctx, bid)["rows"][0]["ok"] is False


def test_cut_before_the_create_waits_then_creates(ctx, hb):
    bid = named_batch(ctx, "Reel")
    hb.fail_next("POST", "/items", "cut_before")
    write(ctx, bid)
    assert items_of(hb, "Reel") == 0
    v = write(ctx, bid)  # at once: Homebox may still be busy with the first one
    assert v["items"][0]["error"] == writeitem.STILL_BUSY and items_of(hb, "Reel") == 0
    ctx.clock.advance(writeitem.SETTLE_S + 1)
    v = write(ctx, bid)
    assert v["state"] == "done" and items_of(hb, "Reel") == 1


def test_a_crash_between_intent_and_post(ctx, hb):
    bid = named_batch(ctx, "Reel")
    b = store.load(ctx, bid)
    b["state"] = "writing"
    with store._locked(ctx):
        store._save(ctx, b)
    change_item(ctx, bid, "i1", lambda _b, it: it.update(intent={"at": 0, "before": []}))
    assert store.load(ctx, bid)["state"] == "partial"  # nobody holds the writer lock
    v = write(ctx, bid)
    assert v["state"] == "done" and items_of(hb, "Reel") == 1


def test_two_items_of_one_name_in_a_batch(ctx, hb):
    bid = named_batch(ctx, "Reel", "Reel")
    hb.fail_next("POST", "/items", "cut_after")
    v = write(ctx, bid)
    assert [it["status"] for it in v["items"]] == ["error", "written"]
    v = write(ctx, bid)
    assert v["state"] == "done" and items_of(hb, "Reel") == 2
    assert len({it["hb_id"] for it in v["items"]}) == 2


def test_an_equal_item_by_someone_else_is_taken_and_never_deleted(ctx, hb):
    bid = named_batch(ctx, "Reel")
    hb.fail_next("POST", "/items", "cut_before")
    write(ctx, bid)
    theirs = hb.add("Reel")
    v = write(ctx, bid)
    assert v["state"] == "done" and v["items"][0]["hb_id"] == theirs
    assert items_of(hb, "Reel") == 1 and hb.created == []
    assert undo.undo_plan(ctx, bid)["rows"][0]["why"].startswith("found after an interruption")


def test_a_different_item_of_that_name_makes_it_unsure(ctx, hb):
    bid = named_batch(ctx, "Reel", "Tape")
    hb.fail_next("POST", "/items", "cut_before")
    write(ctx, bid)
    hb.add("Reel", quantity=7)
    v = write(ctx, bid)
    assert v["state"] == "partial" and v["items"][0]["status"] == "unsure"
    assert v["items"][0]["error"] == writeitem.UNSURE and items_of(hb, "Reel") == 1
    plan = planning.plan(ctx, bid)
    assert plan["creates"] == [] and plan["notes"] == ["left out until you decide: Reel"]
    v = writeitem.resolve(ctx, bid, "i1", "there")
    assert v["state"] == "done" and v["items"][0]["hb_id"] is None
    assert [r["key"] for r in ledger.ledger(ctx, 5, bid)] == ["i2"]


def test_resolve_new_makes_it(ctx, hb):
    bid = named_batch(ctx, "Reel")
    hb.fail_next("POST", "/items", "cut_before")
    write(ctx, bid)
    hb.add("Reel", quantity=7)
    write(ctx, bid)
    v = writeitem.resolve(ctx, bid, "i1", "new")
    assert v["items"][0]["status"] == "pending" and v["state"] == "partial"
    assert write(ctx, bid)["state"] == "done" and items_of(hb, "Reel") == 2


def test_too_many_items_to_look_at_makes_it_unsure(ctx, hb, monkeypatch):
    from orberad_homebox_pack import hbwrite

    monkeypatch.setattr(hbwrite, "PAGE_SIZE", 1)
    monkeypatch.setattr(hbwrite, "PAGES_MAX", 1)
    hb.add("Other")
    hb.add("Another")
    bid = named_batch(ctx, "Reel")
    hb.fail_next("POST", "/items", "cut_after")
    write(ctx, bid)
    assert store.load(ctx, bid)["items"][0]["intent"]["before"] is None
    v = write(ctx, bid)
    assert v["items"][0]["status"] == "unsure" and items_of(hb, "Reel") == 1


def test_a_lost_photo_answer_is_not_uploaded_twice(ctx, hb):
    bid = named_batch(ctx, "Reel", photos_each=2)
    hb.fail_next("POST", "/attachments", "cut_after")
    v = write(ctx, bid)
    assert v["state"] == "partial"
    v = write(ctx, bid)
    assert v["state"] == "done" and len(v["items"][0]["written_photos"]) == 2
    assert len(hb.attachments) == 2 and items_of(hb, "Reel") == 1


def test_a_lost_photo_before_it_arrived_is_sent_again(ctx, hb):
    bid = named_batch(ctx, "Reel")
    hb.fail_next("POST", "/attachments", "cut_before")
    write(ctx, bid)
    v = write(ctx, bid)  # at once: the first one may still be on its way
    assert v["items"][0]["error"] == writeitem.STILL_BUSY and hb.attachments == []
    ctx.clock.advance(writeitem.SETTLE_S + 1)
    assert write(ctx, bid)["state"] == "done" and len(hb.attachments) == 1


def test_more_new_attachments_than_one_is_unsure(ctx, hb):
    bid = named_batch(ctx, "Reel")
    hb.fail_next("POST", "/attachments", "cut_after")
    write(ctx, bid)
    iid = hb.created[0]
    hb.items[iid]["attachments"].append({"id": "another", "type": "photo"})
    v = write(ctx, bid)
    assert v["items"][0]["status"] == "unsure"
    v = writeitem.resolve(ctx, bid, "i1", "there")
    assert v["state"] == "done" and v["items"][0]["hb_id"] == iid
    assert items_of(hb, "Reel") == 1


def test_a_crash_after_the_ledger_and_before_the_batch(ctx, hb):
    bid = named_batch(ctx, "Reel", photos_each=0)
    write(ctx, bid)
    b = store.load(ctx, bid)
    b["state"] = "writing"  # the batch as it was a moment before: it does not know the item
    b["items"][0].update(hb_id=None, status="pending", intent={"at": 0, "before": []})
    with store._locked(ctx):
        store._save(ctx, b)
    v = write(ctx, bid)
    assert v["state"] == "done" and v["items"][0]["hb_id"] == hb.created[0]
    assert items_of(hb, "Reel") == 1 and len(ledger.ledger(ctx, 5, bid)) == 1
