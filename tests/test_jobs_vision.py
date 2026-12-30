"""Describing photos: by itself, on request, when it fails, and the day's limit."""

from __future__ import annotations

import json
import threading

import pytest

from orberad_homebox_pack import jobs, store
from orberad_homebox_pack.limits import PackError
from world import TAG_CABLES, add_photo, edit, make_batch, name_item, wait_for


def item(ctx, bid, n=0):
    return store.load(ctx, bid)["items"][n]


def test_a_photo_is_not_sent_by_itself_unless_switched_on(ctx, brains):
    bid = make_batch(ctx)
    add_photo(ctx, bid)
    assert brains.run() == 0 and brains.vision.requests == []
    assert item(ctx, bid)["ai"]["status"] == "idle"


def test_auto_describe_first_photo_and_fields(ctx, brains):
    ctx.limits.auto_describe = True
    bid = make_batch(ctx)
    b, _p1 = add_photo(ctx, bid)
    assert b["items"][0]["ai"]["status"] == "queued"
    add_photo(ctx, bid)  # one waiting look per item is enough
    assert ctx.vision_queue.pending() == 1
    assert brains.run() == 1 and len(brains.vision.requests) == 1
    data = brains.vision.data()
    assert data == {"hint": "", "existing_tags": ["cables", "felt", "desk light"]}
    it = item(ctx, bid)
    assert it["name"] == "Monitor mounting bar"
    assert it["description"] == "Metal bar with six screw holes"
    assert it["quantity"] == 2
    assert it["ai"]["suggested_tags"] == [TAG_CABLES] and it["ai"]["ai_new"] == []
    assert it["new_tags"] == []
    assert it["ai"]["model"] == "seer"
    assert it["ai"]["prev"]["name"] == "Monitor mounting bar"
    assert it["ai"]["status"] == "ok" and it["ai"]["error"] is None
    counter = json.loads((ctx.root / "describe-count.json").read_text())
    assert counter == {"day": "2030-03-01", "n": 1}


def test_two_describe_failures_disable_auto(ctx, brains):
    ctx.limits.auto_describe = True
    brains.vision.status = 500
    bid = make_batch(ctx)
    add_photo(ctx, bid)
    brains.run()
    assert item(ctx, bid)["ai"]["status"] == "failed"
    assert item(ctx, bid)["ai"]["error"] == "the model answer cannot be used"
    assert store.load(ctx, bid)["ai_auto"] is True
    add_photo(ctx, bid, item="new")
    brains.run()
    assert store.load(ctx, bid)["ai_auto"] is False
    add_photo(ctx, bid, item="new")
    assert ctx.vision_queue.pending() == 0 and item(ctx, bid, 2)["ai"]["status"] == "idle"
    brains.vision.status = 200  # asking by hand still works
    v = jobs.describe_item(ctx, bid, "i3", force=True)
    assert v["items"][2]["ai"]["status"] == "queued"
    brains.run()
    assert item(ctx, bid, 2)["name"] == "Monitor mounting bar"


def test_describe_off_and_daily_cap(ctx, brains):
    bid = make_batch(ctx)
    add_photo(ctx, bid)
    models, ctx.models = ctx.models, type(ctx.models)()
    for ask in (lambda: jobs.describe_item(ctx, bid, "i1"), lambda: jobs.describe_all(ctx, bid)):
        with pytest.raises(PackError) as ei:
            ask()
        assert ei.value.status == 409 and ei.value.code == "model_off"
        assert str(ei.value) == "no picture model is set up"
    ctx.models = models
    ctx.limits.vision_per_day = 1
    assert jobs.take_slot(ctx, "vision") is True
    for ask in (lambda: jobs.describe_item(ctx, bid, "i1"), lambda: jobs.describe_all(ctx, bid)):
        with pytest.raises(PackError) as ei:
            ask()
        assert ei.value.status == 429 and str(ei.value) == "describe limit reached for today"
    assert jobs.left_today(ctx) == {"vision": 0, "text": 300}
    ctx.clock.advance(86400)  # a new UTC day starts the count again
    assert jobs.left_today(ctx)["vision"] == 1
    v, queued = jobs.describe_all(ctx, bid)
    assert queued == 1 and v["items"][0]["ai"]["status"] == "queued"
    brains.run()
    assert item(ctx, bid)["name"] == "Monitor mounting bar"
    assert brains.vision.requests and len(brains.vision.requests) == 1


def test_the_limit_is_counted_before_sending(ctx, brains):
    ctx.limits.vision_per_day = 1
    bid = make_batch(ctx)
    add_photo(ctx, bid)
    add_photo(ctx, bid, item="new")
    jobs.describe_all(ctx, bid)
    brains.run()
    assert len(brains.vision.requests) == 1
    assert item(ctx, bid, 1)["ai"]["error"] == "describe limit reached for today"


def test_describe_all_skips_named_and_skipped_items(ctx, brains):
    bid = make_batch(ctx)
    add_photo(ctx, bid)
    name_item(ctx, bid, "i1", "Named")
    add_photo(ctx, bid, item="new")
    add_photo(ctx, bid, item="new")
    edit(ctx, bid, op="skip", key="i3", skip=True)
    assert jobs.describe_all(ctx, bid)[1] == 1
    with pytest.raises(PackError) as ei:
        jobs.describe_item(ctx, bid, "i1", pid="p00000000")
    assert ei.value.status == 400


def test_an_answer_for_a_deleted_photo_is_dropped(ctx, brains):
    bid = make_batch(ctx)
    _b, pid = add_photo(ctx, bid)
    brains.vision.hold = True
    jobs.describe_item(ctx, bid, "i1")
    worker = threading.Thread(target=brains.run)
    worker.start()
    assert brains.vision.got.wait(5)
    assert item(ctx, bid)["ai"]["status"] == "thinking"
    edit(ctx, bid, op="photo-delete", pid=pid)
    brains.vision.release()
    worker.join(10)
    it = item(ctx, bid)
    assert it["name"] == "" and it["ai"]["status"] == "idle"


def test_the_hint_is_what_the_person_wrote(ctx, brains):
    bid = make_batch(ctx)
    add_photo(ctx, bid)
    edit(ctx, bid, op="item-set", key="i1", description="from the old play")
    jobs.describe_item(ctx, bid, "i1")
    brains.run()
    assert brains.vision.data()["hint"] == "from the old play"
    assert item(ctx, bid)["description"] == "from the old play"  # a person's words stay


def test_the_worker_runs_jobs_and_tells_of_a_restart(ctx, brains):
    bid = make_batch(ctx)
    add_photo(ctx, bid)
    jobs.describe_item(ctx, bid, "i1")
    jobs.make_queues(ctx)  # a restarted server has empty queues
    stop = threading.Event()
    worker = threading.Thread(target=jobs.run_queue, args=(ctx, ctx.vision_queue, stop))
    worker.start()
    try:
        assert wait_for(lambda: item(ctx, bid)["ai"]["status"] == "failed")
        assert item(ctx, bid)["ai"]["error"] == jobs.RESTARTED
        jobs.describe_item(ctx, bid, "i1")
        assert wait_for(lambda: item(ctx, bid)["ai"]["status"] == "ok")
    finally:
        stop.set()
        worker.join(5)


def test_a_photo_that_went_before_its_turn_leaves_no_waiting_item(ctx, brains):
    bid = make_batch(ctx)
    _b, pid = add_photo(ctx, bid)
    jobs.describe_item(ctx, bid, "i1")
    edit(ctx, bid, op="photo-delete", pid=pid)
    assert item(ctx, bid)["ai"]["status"] == "queued"
    brains.run()
    assert item(ctx, bid)["ai"]["status"] == "idle" and brains.vision.requests == []


def test_a_failure_after_the_photo_moved_leaves_no_working_item(ctx, brains):
    bid = make_batch(ctx)
    _b, pid = add_photo(ctx, bid)
    brains.vision.hold, brains.vision.status = True, 500
    jobs.describe_item(ctx, bid, "i1")
    worker = threading.Thread(target=brains.run)
    worker.start()
    assert brains.vision.got.wait(5)
    edit(ctx, bid, op="photo-move", pid=pid, to="new-after")
    brains.vision.release()
    worker.join(10)
    assert item(ctx, bid)["ai"]["status"] == "idle"
