"""The routes of a real server: reads, ops, photos and the model buttons."""

from __future__ import annotations

import base64

import pytest

import drawn
from fake_homebox import ITEM, LOC, TAG
from served import BASE, CLICK, models_config, served
from world import wait_for


@pytest.fixture
def web(fake, vision, text):
    with served(fake, models_config(vision, text)) as server:
        server.vision, server.text, server.fake = vision, text, fake
        yield server


def test_state_places_tags(web):
    state = web.ok("/state")
    assert state["v"] == 1 and state["homebox"] == {"configured": True, "text": ""}
    here = "the computer that runs agentctl"
    assert state["models"]["vision"] == {
        "on": True,
        "provider": "custom",
        "destination": here,
        "where": "here",
        "problem": "",
    }
    assert state["auto_describe"] is False
    assert state["left_today"] == {"vision": 200, "text": 300}
    assert state["limits"]["per_item"] == 6
    text = web.get("/state").body.decode()
    assert web.vision.url not in text and web.fake.url not in text

    tree = web.ok("/places")["tree"]
    assert tree["ok"] and {row["name"] for row in tree["tree"]} >= {"Branch office"}
    found = web.ok("/places?q=crate")["results"]
    assert {r["name"] for r in found["results"]} == {"Crate Seven", "Crate Eight"}
    assert [t["name"] for t in web.ok("/tags")["tags"]] == list(TAG)
    assert web.ok("/tags?fresh=1")["tags"]
    assert web.get("/tags?fresh=yes").status == 400


def test_one_place_or_item_by_id(web):
    named = web.ok(f"/places?type=item&id={ITEM['Paper shredder']}")["target"]
    assert named["name"] == "Paper shredder" and named["type"] == "item"
    place = web.ok(f"/places?type=location&id={LOC['Crate Seven']}")["target"]
    assert place["path"] == ["Branch office", "Storeroom", "Crate Seven"]
    assert web.get("/places?type=location&id=../x").status == 400
    assert web.get(f"/places?type=shelf&id={LOC['Crate Seven']}").status == 400


def test_a_batch_takes_its_place_from_homebox(web):
    bid = web.new_batch(ref="shelf note")
    batch = web.batch(bid)
    assert batch["target"] == {
        "type": "location",
        "homebox_id": LOC["Crate Seven"],
        "name": "Crate Seven",
        "path": ["Branch office", "Storeroom", "Crate Seven"],
    }
    assert batch["ref"] == "shelf note" and batch["describe"] is True
    assert [row["id"] for row in web.ok("/batches")["batches"]] == [bid]
    item = web.ok("/batches", {"target": {"type": "item", "id": ITEM["Paper shredder"]}})["batch"]
    assert item["target"]["name"] == "Paper shredder" and item["target"]["type"] == "item"
    for body, status in (
        ({"target": {"type": "location", "id": "nope"}}, 400),
        ({"target": {"type": "location", "id": LOC["Crate Seven"], "name": "Mine"}}, 400),
        ({"target": {"type": "shelf", "id": LOC["Crate Seven"]}}, 400),
        ({"target": {"type": "location", "id": "0" * 8 + "-0000-0000-0000-" + "0" * 12}}, 404),
        ({}, 400),
        ({"target": {"type": "location", "id": LOC["Crate Seven"]}, "room": "a"}, 400),
    ):
        assert web.post("/batches", body).status == status, body


def test_ops_photos_and_their_refusals(web):
    bid = web.new_batch()
    pid = web.photo(bid)
    found = web.get(f"/batches/{bid}/photos/{pid}")
    assert found.status == 200 and found.body.startswith(b"\xff\xd8")
    assert found.headers["content-type"] == "image/jpeg"
    assert found.headers["x-content-type-options"] == "nosniff"
    assert web.get(f"/batches/{bid}/photos/{pid}?thumb=1").status == 200
    assert web.get(f"/batches/{bid}/photos/p00000000").status == 404
    assert web.get("/batches/pk-00000000").status == 404
    assert web.get("/batches/..%2f..").status == 404

    batch = web.op(bid, op="item-set", key="i1", name="Tin reel", quantity=2)
    assert batch["items"][0]["name"] == "Tin reel"
    stale = web.post(f"/batches/{bid}/op", {"op": "item-new", "expect_rev": 0})
    assert stale.status == 409 and stale.json()["code"] == "batch_changed"
    assert stale.json()["batch"]["rev"] == batch["rev"]
    wrong = web.post(f"/batches/{bid}/op", {"op": "item-new", "expect_rev": batch["rev"], "x": 1})
    assert wrong.status == 400

    image = base64.b64encode(drawn.jpeg()).decode()
    good = {"item": None, "image": image, "thumb": None, "src": "file"}
    assert web.post(f"/batches/{bid}/photos", good).status == 200
    for change in ({"image": "not base64!"}, {"image": ""}, {"src": "drone"}, {"item": "i9"},
                   {"item": "../x"}, {"more": 1}):  # fmt: skip
        assert web.post(f"/batches/{bid}/photos", {**good, **change}).status == 400, change
    big = {**good, "image": "A" * 2_100_001}
    assert web.post(f"/batches/{bid}/photos", big).status == 413
    heavy = {**good, "thumb": "A" * 90_001}
    assert web.post(f"/batches/{bid}/photos", heavy).status == 413
    assert web.post(f"/batches/{bid}/photos", {**good, "thumb": "!bad"}).status == 400


def test_describe_and_fill(web):
    bid = web.new_batch()
    web.photo(bid)
    sent = web.ok(f"/batches/{bid}/describe", {"key": "i1", **CLICK})
    assert sent["batch"]["id"] == bid and isinstance(sent["queued"], int)
    assert wait_for(lambda: web.batch(bid)["items"][0]["ai"]["status"] == "ok", 10)
    assert web.batch(bid)["items"][0]["name"] == "Monitor mounting bar"
    web.op(bid, op="item-new")
    web.op(bid, op="ramble", key="i2", text="nine felt doorstops", mode="append")
    web.ok(f"/batches/{bid}/fill", {"key": "i2", "how": "model", **CLICK})
    assert wait_for(lambda: web.batch(bid)["items"][1]["cls"]["status"] == "ok", 10)
    assert web.batch(bid)["items"][1]["name"] == "Felt doorstop"
    web.op(bid, op="item-new")
    web.op(bid, op="ramble", key="i3", text="a red reel", mode="replace")
    words = web.ok(f"/batches/{bid}/fill", {"key": "i3", "how": "words", **CLICK})
    assert words["batch"]["items"][2]["name"] == "Red reel"
    assert web.ok("/state")["left_today"] == {"vision": 199, "text": 299}
    assert web.ok(f"/batches/{bid}/describe", {"all": True, **CLICK})["queued"] == 0
    asked = len(web.vision.requests), len(web.text.requests)
    for path, body in (("describe", {"key": "i1"}), ("fill", {"key": "i2", "how": "model"})):
        body |= {"to": "a server of yesterday", **CLICK}  # what the page still shows
        found = web.post(f"/batches/{bid}/{path}", body)
        assert found.status == 409 and found.json()["code"] == "destination_changed"
    assert (len(web.vision.requests), len(web.text.requests)) == asked
    here = web.ok("/state")["models"]["vision"]["destination"]
    web.ok(f"/batches/{bid}/describe", {"key": "i1", "to": here, **CLICK})
    for path, body in (
        ("fill", {"key": "i1", "how": "magic"}),
        ("fill", {"how": "model"}),
        ("describe", {"key": "i1", "force": "yes"}),
        ("describe", {"key": "i1", "pid": "x"}),
        ("describe", {"key": "i1", "extra": 1}),
    ):
        assert web.post(f"/batches/{bid}/{path}", {**body, **CLICK}).status == 400, body


def test_without_homebox_set_up(fake):
    with served(fake, homebox=False) as web:
        state = web.ok("/state")
        assert state["homebox"]["configured"] is False
        assert "Homebox is not set up" in state["homebox"]["text"]
        assert state["models"]["vision"]["on"] is False
        assert web.ok("/batches") == {"batches": []}
        found = web.post("/batches", {"target": {"type": "location", "id": LOC["Crate Seven"]}})
        assert found.status == 503 and found.json()["code"] == "not_configured"
        assert web.get("/tags").status == 503
        assert web.session.get(BASE + "/live").json() == {"batch": None}
    assert fake.writes == []


def test_quick_batches_live_and_long_notes(web):
    assert web.ok("/live") == {"batch": None}
    target = {"type": "location", "id": LOC["Crate Eight"]}
    for name, wrong in (("quick", "yes"), ("quick", 1), ("auto_fill", "no"), ("auto_fill", None)):
        assert web.post("/batches", {"target": target, name: wrong}).status == 400, (name, wrong)
    assert web.ok("/batches") == {"batches": []}
    bid = web.ok("/batches", {"target": target, "quick": True, "auto_fill": True})["batch"]["id"]
    assert web.ok("/live")["batch"]["id"] == bid

    rev = web.batch(bid)["rev"]
    note = {"op": "ramble", "key": "i1", "mode": "replace", "expect_rev": rev}
    assert web.post(f"/batches/{bid}/op", {**note, "text": "x" * 4001}).status == 400
    assert web.post(f"/batches/{bid}/op", {**note, "text": "x", "more": 1}).status == 400
    assert web.post(f"/batches/{bid}/op", {**note, "text": "x" * 4000}).status == 200
