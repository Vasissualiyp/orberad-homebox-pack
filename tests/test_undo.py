"""Undo: only what this batch created, and only while nobody has touched it since."""

from __future__ import annotations

import pytest

from orberad_homebox_pack import ledger, planning, store, undo, writing
from orberad_homebox_pack.hbwrite import Writer
from orberad_homebox_pack.limits import UNDO_S, PackError
from world import edit, named_batch, wait_for, write


def four_item_batch(ctx):
    bid = named_batch(ctx, "Reel", "Tape", "Lens", "Hook")
    write(ctx, bid)
    ids = {r["key"]: r["hb_id"] for r in ledger.ledger(ctx, 50, bid)}
    return bid, ids


def age(ctx, key: str, seconds: float) -> None:
    with store._locked(ctx):
        rows = ledger._read_ledger_unlocked(ctx)
        for r in rows:
            if r["key"] == key:
                r["ts"] -= seconds
        ledger._write_ledger_unlocked(ctx, rows)


def test_undo_changed_gone_old_and_ok(ctx, hb):
    bid, ids = four_item_batch(ctx)
    hb.touch(ids["i4"], name="Kettle reel")
    del hb.items[ids["i2"]]
    age(ctx, "i1", UNDO_S + 77)
    plan = undo.undo_plan(ctx, bid)
    by_key = {r["key"]: r for r in plan["rows"]}
    assert {k: r["why"] for k, r in by_key.items()} == {
        "i1": "too old to undo",
        "i2": "already gone",
        "i3": None,
        "i4": "changed in Homebox since; delete it there",
    }
    assert [k for k, r in by_key.items() if r["ok"]] == ["i3"]
    assert undo.undo_plan(ctx, bid)["digest"] == plan["digest"]
    hb.touch(ids["i3"], quantity=5)  # the last one that was free to go
    assert undo.undo_plan(ctx, bid)["digest"] != plan["digest"]
    with pytest.raises(PackError) as ei:
        undo.undo(ctx, bid, None, plan["digest"])
    assert ei.value.status == 409 and str(ei.value) == "plan changed: review again"
    assert hb.deleted == []


def test_undo_deletes_what_is_still_ours(ctx, hb):
    bid, ids = four_item_batch(ctx)
    hb.touch(ids["i2"], name="Box tape")
    plan = undo.undo_plan(ctx, bid)
    res = undo.undo(ctx, bid, None, plan["digest"])
    out = {r["key"]: r for r in res["rows"]}
    assert out["i1"]["done"] is True and out["i1"]["ok"] is True
    assert out["i2"]["done"] is False
    assert hb.deleted == [ids["i1"], ids["i3"], ids["i4"]]
    assert ids["i2"] in hb.items
    rows = {r["key"]: r for r in ledger.ledger(ctx, 50, bid)}
    assert rows["i1"]["undone"] is True and rows["i2"]["undone"] is False
    remaining = undo.undo_plan(ctx, bid)
    assert [r["key"] for r in remaining["rows"]] == ["i2"]
    one = undo.undo_plan(ctx, bid, ["i1"])
    assert one["rows"][0]["ok"] is False and one["rows"][0]["why"] == "already undone"


def test_undo_delete_failure_keeps_ledger_and_goes_on(ctx, hb):
    bid = named_batch(ctx, "Reel", "Tape")
    write(ctx, bid)
    plan = undo.undo_plan(ctx, bid)
    assert [r["ok"] for r in plan["rows"]] == [True, True]
    hb.fail_next("DELETE", "/items/", "500")
    res = undo.undo(ctx, bid, None, plan["digest"])
    first, second = res["rows"]
    assert first["done"] is False and first["ok"] is False
    assert first["why"] == "homebox answered 500"
    assert second["done"] is True
    assert [r["undone"] for r in ledger.ledger(ctx, 50, bid)] == [False, True]


def test_the_ledger_is_marked_right_after_each_delete(ctx, hb, monkeypatch):
    bid = named_batch(ctx, "Reel", "Tape")
    write(ctx, bid)
    plan = undo.undo_plan(ctx, bid)
    real = undo.mark_undone
    calls = []

    def mark(c, b, hb_id):
        calls.append(len(hb.deleted))
        real(c, b, hb_id)

    monkeypatch.setattr(undo, "mark_undone", mark)
    undo.undo(ctx, bid, None, plan["digest"])
    assert calls == [1, 2]


def test_what_cannot_be_proved_is_left_to_the_person(ctx, hb):
    bid = named_batch(ctx, "Reel", "Tape", "Lens")
    write(ctx, bid)
    with store._locked(ctx):
        rows = ledger._read_ledger_unlocked(ctx)
        rows[0]["adopted"] = True
        rows[1]["updated_at"] = None
        ledger._write_ledger_unlocked(ctx, rows)
    hb.add("Skin", parent=rows[2]["hb_id"])
    whys = [r["why"] for r in undo.undo_plan(ctx, bid)["rows"]]
    assert whys == [
        "found after an interruption; delete it in Homebox",
        "cannot be checked; delete it in Homebox",
        "has things in it",
    ]


def test_a_change_between_the_plan_and_one_delete_is_seen(ctx, hb, monkeypatch):
    bid = named_batch(ctx, "Reel", "Tape")
    write(ctx, bid)
    plan = undo.undo_plan(ctx, bid)
    second = plan["rows"][1]["hb_id"]
    real = undo.mark_undone

    def mark(c, b, hb_id):
        hb.touch(second, description="someone was here")
        real(c, b, hb_id)

    monkeypatch.setattr(undo, "mark_undone", mark)
    res = undo.undo(ctx, bid, None, plan["digest"])
    assert [r["done"] for r in res["rows"]] == [True, False]
    assert second in hb.items


def test_a_half_written_item_can_be_undone(ctx, hb):
    bid = named_batch(ctx, "Reel", photos_each=2)
    hb.fail_next("POST", "/attachments", "400")
    assert write(ctx, bid)["state"] == "partial"
    plan = undo.undo_plan(ctx, bid)
    assert plan["rows"][0]["ok"] is True
    assert undo.undo(ctx, bid, None, plan["digest"])["rows"][0]["done"] is True


def test_bad_ids_and_keys(ctx, hb):
    for bid, keys in (("nope", None), ("pk-00000000", "i1"), ("pk-00000000", [1])):
        with pytest.raises(PackError) as ei:
            undo.undo_plan(ctx, bid, keys)
        assert ei.value.status == 400


def test_a_change_between_two_steps_of_ours_is_not_taken_for_ours(ctx, hb):
    bid = named_batch(ctx, "Reel", photos_each=2)
    hb.fail_next("POST", "/attachments", "none")
    hb.fail_next("POST", "/attachments", "400")
    write(ctx, bid)
    hb.touch(hb.created[0], description="somebody wrote this")
    assert write(ctx, bid)["state"] == "done"
    plan = undo.undo_plan(ctx, bid)
    assert plan["rows"][0]["why"] == undo.CHANGED
    undo.undo(ctx, bid, None, plan["digest"])
    assert hb.deleted == [] and len(hb.named("Reel")) == 1


def test_no_undo_while_the_batch_is_written(ctx, hb):
    bid = named_batch(ctx, "Reel", "Tape")
    hb.fail_next("POST", "/items", "none")
    hb.fail_next("POST", "/items", "hold")
    digest = planning.plan(ctx, bid)["digest"]
    writing.commit(ctx, bid, digest, Writer(ctx).list_tags())
    assert hb.holding.wait(5)
    for ask in (lambda: undo.undo_plan(ctx, bid), lambda: undo.undo(ctx, bid, None, "0" * 64)):
        with pytest.raises(PackError) as ei:
            ask()
        assert ei.value.code == "writing"
    hb.release()
    assert wait_for(lambda: store.load(ctx, bid)["state"] == "done")
    assert len(hb.created) == 2 and hb.deleted == []


def test_an_undone_half_written_item_does_not_block_the_batch(ctx, hb):
    bid = named_batch(ctx, "Reel", "Tape")
    hb.fail_next("POST", "/attachments", "400")
    hb.fail_next("POST", "/items", "none")
    hb.fail_next("POST", "/items", "400")
    write(ctx, bid)
    plan = undo.undo_plan(ctx, bid, ["i1"])
    assert undo.undo(ctx, bid, ["i1"], plan["digest"])["rows"][0]["done"] is True
    first = store.load(ctx, bid)["items"][0]
    assert first["skip"] is True and first["hb_id"] is None
    assert write(ctx, bid)["state"] == "done"
    assert [i["name"] for i in hb.items.values() if i["id"] in hb.created] == ["Tape"]


def test_an_undone_item_can_be_made_again(ctx, hb):
    bid = named_batch(ctx, "Reel")
    hb.fail_next("POST", "/attachments", "400")
    write(ctx, bid)
    plan = undo.undo_plan(ctx, bid)
    undo.undo(ctx, bid, None, plan["digest"])
    edit(ctx, bid, op="skip", key="i1", skip=False)
    assert write(ctx, bid)["state"] == "done"
    assert len(hb.created) == 1 and len(hb.deleted) == 1 and len(hb.attachments) == 1
    assert undo.undo_plan(ctx, bid)["rows"][0]["ok"] is True
