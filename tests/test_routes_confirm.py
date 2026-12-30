"""Plan, write, undo, decide and discard over a real server."""

from __future__ import annotations

import pytest

from served import CLICK, served


@pytest.fixture
def web(fake):
    with served(fake) as server:
        server.fake = fake
        yield server


def test_write_then_undo(web):
    bid = web.named("Tin reel", "Paper clips")
    shown = web.ok(f"/batches/{bid}/plan", {})
    plan = shown["plan"]
    assert shown["expires_in"] == 600
    assert [c["name"] for c in plan["creates"]] == ["Tin reel", "Paper clips"]
    assert web.fake.writes == []
    started = web.write(bid, plan["digest"])
    assert started.status == 200 and started.json()["batch"]["state"] == "writing"
    done = web.wait_state(bid, "done", "partial")
    assert done["state"] == "done" and len(web.fake.created) == 2
    rows = web.ok("/ledger")["rows"]
    assert [r["name"] for r in rows] == ["Tin reel", "Paper clips"]
    assert web.ok(f"/ledger?batch={bid}")["rows"] == rows
    assert web.get("/ledger?batch=x").status == 400

    undo = web.ok(f"/batches/{bid}/undo-plan", {"keys": ["i2"]})["plan"]
    assert [(r["key"], r["ok"]) for r in undo["rows"]] == [("i2", True)]
    res = web.ok(f"/batches/{bid}/undo", {"digest": undo["digest"], **CLICK})
    assert [(r["key"], r["done"]) for r in res["rows"]] == [("i2", True)]
    assert len(web.fake.created) == 1 and len(web.fake.deleted) == 1
    again = web.post(f"/batches/{bid}/undo", {"digest": undo["digest"], **CLICK})
    assert again.status == 409 and again.json()["code"] == "not_shown"


def test_resolve_an_unsure_item(web):
    bid = web.named("Tin reel")
    web.fake.fail_next("POST", "/items", "cut_after")
    web.write(bid)
    web.wait_state(bid, "partial")
    [made] = web.fake.created
    web.fake.touch(made, quantity=9)  # no longer what was sent
    web.write(bid)
    web.wait_state(bid, "partial")
    assert web.batch(bid)["items"][0]["status"] == "unsure"
    body = {"key": "i1", "as": "there", **CLICK}
    assert web.post(f"/batches/{bid}/resolve", {**body, "as": "maybe"}).status == 400
    assert web.ok(f"/batches/{bid}/resolve", body)["batch"]["state"] == "done"
    assert len(web.fake.created) == 1


def test_discard(web):
    bid = web.named("Tin reel")
    assert web.post(f"/batches/{bid}/discard", {"more": 1, **CLICK}).status == 400
    assert web.ok(f"/batches/{bid}/discard", dict(CLICK)) == {"ok": True}
    assert web.get(f"/batches/{bid}").status == 404
    assert not (web.home / "state" / "plugins" / "homebox-pack" / bid).exists()


def test_bad_bodies(web):
    bid = web.named("Tin reel")
    assert web.post(f"/batches/{bid}/plan", {"tags": []}).status == 400
    for path in ("write", "undo"):
        for body in ({"digest": "short"}, {}, {"digest": "0" * 64, "keys": []}):
            assert web.post(f"/batches/{bid}/{path}", {**body, **CLICK}).status == 400
    assert web.post(f"/batches/{bid}/undo-plan", {"keys": []}).status == 400
    assert web.post(f"/batches/{bid}/undo-plan", {"keys": ["../x"]}).status == 400
