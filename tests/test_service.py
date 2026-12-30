"""`homebox-pack.client`: what another plugin can do, and what it cannot."""

from __future__ import annotations

import pytest

import drawn
from fake_homebox import ITEM, LOC
from orberad_homebox_pack.limits import PackError
from orberad_homebox_pack.service import PackClient
from world import named_batch

METHODS = {
    "state",
    "batches",
    "live",
    "batch",
    "new_batch",
    "op",
    "add_photo",
    "photo",
    "tags",
    "plan",
    "undo_plan",
    "ledger",
}


@pytest.fixture
def client(ctx, hb):
    ctx.homebox.place = lambda hid: {"row": {"name": "Crate\tSeven" + "x" * 90, "path": ["a"] * 20}}
    ctx.homebox.item = lambda hid: {"name": "Paper shredder", "path": ["Branch office"]}
    return PackClient(ctx)


def test_it_has_these_methods_and_no_other():
    assert {name for name in vars(PackClient) if not name.startswith("_")} == METHODS


def test_a_run_through_the_service(ctx, client, hb):
    batch = client.new_batch("location", LOC["Crate Seven"], quick=True, ref="alice")
    bid = batch["id"]
    assert len(batch["target"]["name"]) == 80 and batch["target"]["name"].startswith("Crate Seven")
    assert len(batch["target"]["path"]) == 12 and batch["ref"] == "alice" and batch["quick"]
    assert client.live()["id"] == bid and client.batches()[0]["id"] == bid
    made, pid = client.add_photo(bid, drawn.jpeg())
    assert made["items"][0]["photos"][0]["pid"] == pid
    assert made["items"][0]["photos"][0]["src"] == "headset"
    data, mime = client.photo(bid, pid)
    assert data.startswith(b"\xff\xd8") and mime == "image/jpeg"
    rev = client.batch(bid)["rev"]
    named = client.op(bid, {"op": "item-set", "key": "i1", "name": "Tin reel"}, rev)
    assert named["items"][0]["name"] == "Tin reel"
    with pytest.raises(PackError) as ei:
        client.op(bid, {"op": "item-new"}, rev)
    assert ei.value.code == "batch_changed" and ei.value.extra["batch"]["id"] == bid
    assert client.plan(bid)["creates"][0]["name"] == "Tin reel"
    assert client.undo_plan(bid)["rows"] == [] and client.ledger() == []
    assert [t["name"] for t in client.tags(fresh=True)]
    assert client.state()["homebox"] == {"configured": True, "text": ""}
    assert hb.writes == []


def test_an_item_target_and_refusals(ctx, client):
    batch = client.new_batch("item", ITEM["Paper shredder"])
    assert batch["target"]["name"] == "Paper shredder" and batch["target"]["type"] == "item"
    for kind, hid in (("shelf", LOC["Crate Seven"]), ("location", "../x"), ("item", None)):
        with pytest.raises(PackError) as ei:
            client.new_batch(kind, hid)
        assert ei.value.status == 400
    with pytest.raises(PackError):
        client.op(batch["id"], "item-new", 0)


def test_dry_runs_give_no_grant(ctx, client, hb):
    bid = named_batch(ctx, "Tin reel")
    client.plan(bid)
    client.undo_plan(bid)
    assert not (ctx.root.parent / "grants.json").exists()


def test_a_change_is_announced_with_the_id_and_revision_only(ctx, client, hb):
    seen = []
    ctx.bus = type("Bus", (), {"publish": staticmethod(seen.append)})()
    batch = client.new_batch("location", LOC["Crate Seven"])
    client.op(batch["id"], {"op": "item-set", "key": "i1", "name": "Tin reel"}, batch["rev"])
    assert seen and all(event.name == "homebox-pack.changed" for event in seen)
    assert all(set(event.data) == {"id", "rev"} for event in seen)
