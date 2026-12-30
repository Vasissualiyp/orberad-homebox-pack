"""The made-up store room of a branch office, and a `Ctx` that keeps it in a temporary place."""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

from orberad.kernel.clock import FakeClock
from orberad.kernel.store import JsonStore

import drawn
from fake_homebox import LOC, TAG, uid
from orberad_homebox_pack import batches, photos, planning, store, writing
from orberad_homebox_pack.ctx import Ctx
from orberad_homebox_pack.hbwrite import Writer

START = 1_898_600_000.0  # a morning in March 2030
OFFICE, LOFT, TRUNK_7, TRUNK_8, RAIL, MEETING = LOC.values()
TAG_CABLES, TAG_FELT, TAG_LIGHT = TAG.values()
TAGS = [{"id": i, "name": name} for name, i in TAG.items()]


def target(hid: str = TRUNK_7, name: str = "Crate Seven") -> dict:
    return {
        "type": "location",
        "homebox_id": hid,
        "name": name,
        "path": ["Branch office", "Storeroom", name],
    }


def make_ctx(base: Path) -> Ctx:
    state = base / "state"
    return Ctx(
        root=state / "homebox-pack",
        clock=FakeClock(START),
        log=logging.getLogger("orberad.homebox-pack"),
        store=lambda name: JsonStore(state / f"{name}.json"),
    )


_NUMBERS = iter(range(1, 10_000))


def make_batch(ctx: Ctx, place: str | None = None) -> str:
    """A batch for a place of the fake Homebox when named, else for a hamper of its own."""
    if place:
        return batches.new_batch(ctx, target(LOC[place], place))["id"]
    n = next(_NUMBERS)
    return batches.new_batch(ctx, target(uid(f"hamper-{n}"), f"Hamper {n}"))["id"]


def add_photo(ctx, bid, item=None, w=96, h=96, src="phone", thumb=None, fmt="jpg"):
    data = drawn.png(w, h) if fmt == "png" else drawn.jpeg(w, h)
    return photos.add_photo(ctx, bid, data, thumb or drawn.jpeg(80, 80), item, src)


def rev(ctx, bid: str) -> int:
    return store.load(ctx, bid)["rev"]


def edit(ctx, bid: str, **op) -> dict:
    """One op at the current revision."""
    from orberad_homebox_pack import ops

    now = rev(ctx, bid)
    return ops.apply(ctx, bid, {"expect_rev": now, **op}, now)


def name_item(ctx, bid: str, key: str, name: str, **fields) -> dict:
    return edit(ctx, bid, op="item-set", key=key, name=name, **fields)


def wait_for(pred, timeout: float = 5.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.01)
    return bool(pred())


def assert_invariants(ctx, bid: str) -> None:
    b = store.load(ctx, bid)
    seen = []
    for it in b["items"]:
        for p in it["photos"]:
            assert p in b["photos"]
            assert p not in seen
            seen.append(p)
        assert it["primary"] is None or it["primary"] in it["photos"]
    assert sorted(seen) == sorted(b["photos"])
    assert b["items"]
    assert b["cur"] in [it["key"] for it in b["items"]]


def run_threads(*targets) -> None:
    threads = [threading.Thread(target=t, daemon=True) for t in targets]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)


def write(ctx, bid: str) -> dict:
    """What a confirmed write does, in this thread."""
    plan = planning.plan(ctx, bid)
    tags = Writer(ctx).list_tags(force=True)
    writing.commit(ctx, bid, plan["digest"], tags, wait=True)
    return batches.view(ctx, store.load(ctx, bid))


def named_batch(ctx, *names, photos_each: int = 1, place: str = "Crate Seven") -> str:
    """A batch with one item per name, each with its photos."""
    bid = make_batch(ctx, place)
    for n, name in enumerate(names):
        if n:
            edit(ctx, bid, op="item-new")
        for _ in range(photos_each):
            add_photo(ctx, bid)
        name_item(ctx, bid, f"i{n + 1}", name)
    return bid
