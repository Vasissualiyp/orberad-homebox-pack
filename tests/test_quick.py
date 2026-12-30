"""Quick batches: their own limit, the live view, their shorter life."""

from __future__ import annotations

import pytest

from orberad_homebox_pack import batches, store
from orberad_homebox_pack.limits import KEEP_QUICK_OPEN_S, LIVE_S, MAX_OPEN, PackError
from world import add_photo, make_batch, target, uid


def another(n: int) -> dict:
    return target(uid(f"quick-{n}"), f"Shelf {n}")


def new(ctx, n: int, **kwargs) -> dict:
    return batches.new_batch(ctx, another(n), **kwargs)


def full(ctx, n: int, **kwargs) -> None:
    with pytest.raises(PackError) as ei:
        new(ctx, n, **kwargs)
    assert ei.value.status == 409 and str(ei.value) == "too many open batches"


def set_updated(ctx, bid: str, when: float, state: str = "open") -> None:
    b = store.load(ctx, bid)
    b["updated"], b["state"] = when, state
    with store._locked(ctx):
        store._save(ctx, b)


def test_quick_new_resume_rules_and_caps(ctx):
    normal = new(ctx, 0)
    quick = new(ctx, 0, quick=True)
    assert quick["id"] != normal["id"]
    assert quick.get("quick") is True and "quick" not in normal
    assert new(ctx, 0, quick=True)["id"] == quick["id"]
    assert new(ctx, 0)["id"] == normal["id"]
    second = new(ctx, 1)
    second_quick = new(ctx, 1, quick=True)
    assert second_quick["id"] != second["id"]
    new(ctx, 2, quick=True)
    full(ctx, 3, quick=True)  # quick batches count among themselves
    new(ctx, 3)
    assert MAX_OPEN == 3
    full(ctx, 4)
    full(ctx, 5, quick=True)

    rows = {r["id"]: r for r in batches.batches(ctx)}
    assert rows[quick["id"]]["quick"] is True and rows[second_quick["id"]]["quick"] is True
    assert "quick" not in rows[normal["id"]] and "quick" not in rows[second["id"]]
    assert rows[quick["id"]]["expires_in_days"] == 1
    with pytest.raises(PackError) as ei:
        new(ctx, 6, quick="yes")
    assert ei.value.status == 400 and str(ei.value) == "bad quick"


def test_auto_fill_is_off_unless_asked_for(ctx):
    off = batches.view(ctx, new(ctx, 0, quick=True))
    assert off["auto_fill"] is False and off["classify"] is False
    on = batches.view(ctx, new(ctx, 1, quick=True, auto_fill=True))
    assert on["auto_fill"] is True
    with pytest.raises(PackError) as ei:
        new(ctx, 2, quick=True, auto_fill="no")
    assert ei.value.status == 400 and str(ei.value) == "bad auto_fill"


def test_live_returns_newest_open_quick_within_window(ctx):
    now = ctx.clock.now()
    q1 = new(ctx, 0, quick=True)["id"]
    set_updated(ctx, q1, now - 100)
    assert batches.live(ctx)["id"] == q1 and batches.live(ctx)["quick"] is True
    q2 = new(ctx, 1, quick=True)["id"]
    set_updated(ctx, q2, now - 50)
    assert batches.live(ctx)["id"] == q2
    set_updated(ctx, q2, now - LIVE_S - 5)
    assert batches.live(ctx)["id"] == q1
    set_updated(ctx, q1, now - LIVE_S - 5)
    set_updated(ctx, make_batch(ctx), now - 1)  # a normal batch is never live
    assert batches.live(ctx) is None
    set_updated(ctx, new(ctx, 2, quick=True)["id"], now - 1, state="done")
    assert batches.live(ctx) is None


def test_gc_discards_a_day_old_quick_batch(ctx):
    now = ctx.clock.now()
    old_quick = new(ctx, 0, quick=True)["id"]
    normal = make_batch(ctx)
    fresh_quick = new(ctx, 1, quick=True)["id"]
    for bid, age in ((old_quick, KEEP_QUICK_OPEN_S + 10), (normal, 90000), (fresh_quick, 10)):
        add_photo(ctx, bid)
        set_updated(ctx, bid, now - age)
    res = batches.gc(ctx, now)
    assert res == {"removed": [old_quick], "photos_freed": 1}
    assert not (ctx.root / old_quick).exists()
    assert (ctx.root / normal).exists() and (ctx.root / fresh_quick).exists()
