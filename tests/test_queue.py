"""The queue of model jobs."""

from __future__ import annotations

import pytest

from orberad_homebox_pack import jobs
from orberad_homebox_pack.limits import DESCRIBE_QUEUE, PackError


def job(key: str, pid: str = "p", force: bool = False) -> dict:
    return {"bid": "pk-00000001", "key": key, "pid": pid, "force": force}


def test_queue_one_at_a_time_and_pending(ctx):
    ran = []
    q = jobs.Queue(DESCRIBE_QUEUE, "describe queue full", lambda _ctx, j: ran.append(j["key"]))
    q.submit(job("k1"))
    q.submit(job("k2"))
    assert q.pending() == 2
    assert jobs.run_one(ctx, q) and ran == ["k1"] and q.pending() == 1
    assert jobs.run_one(ctx, q) and ran == ["k1", "k2"] and q.pending() == 0
    assert jobs.run_one(ctx, q) is False


def test_queue_replaces_same_item_job(ctx):
    ran = []
    q = jobs.Queue(DESCRIBE_QUEUE, "describe queue full", lambda _ctx, j: ran.append(j))
    q.submit(job("i1", "p1"))
    q.submit(job("i1", "p2", force=True))
    assert q.pending() == 1
    jobs.run_one(ctx, q)
    assert ran[0]["pid"] == "p2" and ran[0]["force"] is True


def test_queue_full(ctx):
    q = jobs.Queue(DESCRIBE_QUEUE, "describe queue full", lambda _ctx, _j: None)
    for i in range(DESCRIBE_QUEUE):
        q.submit(job(f"k{i}"))
    with pytest.raises(PackError) as ei:
        q.submit(job("overflow"))
    assert ei.value.status == 429 and str(ei.value) == "describe queue full"
    q.submit(
        job("k0", "newer", force=True)
    )  # a full queue still takes a newer version of what waits in it


def test_a_broken_job_does_not_end_the_worker(ctx):
    def boom(_ctx, _job):
        raise RuntimeError("made up")

    q = jobs.Queue(5, "full", boom)
    q.submit(job("k1"))
    assert jobs.run_one(ctx, q) is True
