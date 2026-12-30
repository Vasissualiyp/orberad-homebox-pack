"""The whole job as another plugin's page does it: only the routes that the README names, on a
real server."""

from __future__ import annotations

import pytest

from fake_homebox import LOC
from fake_models import CROSSBAR
from served import CLICK, models_config, served
from world import wait_for


@pytest.fixture
def web(fake, vision, text):
    with served(fake, models_config(vision, text)) as found:
        yield found


def filled(web, text, bid: str, times: int) -> dict:
    def ready() -> bool:
        it = web.batch(bid)["items"][0]
        return len(text.requests) == times and it["cls"]["status"] == "ok"

    assert wait_for(ready, 10), web.batch(bid)
    return web.batch(bid)["items"][0]


def test_a_quick_batch_from_the_first_word_to_the_undo(web, fake, text):
    models = web.ok("/state")["models"]
    target = {"type": "location", "id": LOC["Crate Eight"]}
    bid = web.ok("/batches", {"target": target, "quick": True})["batch"]["id"]
    assert web.ok("/live")["batch"]["id"] == bid

    rev = web.batch(bid)["rev"]
    said = {"op": "ramble", "key": "i1", "mode": "append", "text": "a doorstop of black felt"}
    web.photo(bid)  # quicker than the note
    late = web.post(f"/batches/{bid}/op", {**said, "expect_rev": rev})
    assert late.status == 409 and late.json()["code"] == "batch_changed"
    newest = late.json()["batch"]["rev"]
    web.ok(f"/batches/{bid}/op", {**said, "expect_rev": newest})
    fill = {"key": "i1", "how": "model", "to": models["text"]["destination"], **CLICK}
    web.ok(f"/batches/{bid}/fill", fill)
    assert filled(web, text, bid, 1)["name"] == "Felt doorstop"

    # a spoken correction of what is filled already; the description is the person's own by now
    web.op(bid, op="item-set", key="i1", description="For the reception")
    web.op(bid, op="ramble", key="i1", mode="append", text="Edit: it is a wedge, not a doorstop")
    text.answers = [{**CROSSBAR, "name": "Felt wedge", "tags": ["felt"], "notes": ""}]
    web.ok(f"/batches/{bid}/fill", fill)
    it = filled(web, text, bid, 2)
    assert (it["name"], it["description"]) == ("Felt wedge", "For the reception")
    asked = text.data()
    assert asked["transcript"].endswith("\nEdit: it is a wedge, not a doorstop")
    assert asked["current"]["name"] == "Felt doorstop"

    web.op(bid, op="item-new")
    web.photo(bid, item="i2")
    seen = {"key": "i2", "to": models["vision"]["destination"], **CLICK}
    web.ok(f"/batches/{bid}/describe", seen)
    assert wait_for(lambda: web.batch(bid)["items"][1]["ai"]["status"] == "ok", 10)

    plan = web.plan(bid)
    assert [c["name"] for c in plan["creates"]] == ["Felt wedge", "Monitor mounting bar"]
    assert web.write(bid, plan["digest"]).status == 200
    web.wait_state(bid, "done")
    assert len(fake.created) == 2
    gone = web.ok(f"/batches/{bid}/undo-plan", {})["plan"]
    rows = web.ok(f"/batches/{bid}/undo", {"digest": gone["digest"], **CLICK})["rows"]
    assert [r["done"] for r in rows] == [True, True] and len(fake.deleted) == 2


def test_without_a_text_model_the_page_falls_back_to_the_own_words(fake):
    with served(fake) as web:
        bid = web.new_batch(quick=True)
        web.op(bid, op="ramble", key="i1", mode="append", text="a red reel")
        path = f"/batches/{bid}/fill"
        off = web.post(path, {"key": "i1", "how": "model", **CLICK})
        assert off.status == 409 and off.json()["code"] == "model_off"
        web.ok(path, {"key": "i1", "how": "words", **CLICK})
        assert web.batch(bid)["items"][0]["name"] == "Red reel"
