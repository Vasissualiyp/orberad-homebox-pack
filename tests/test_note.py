"""The note of an item: typed or dictated text, appended or replaced."""

from __future__ import annotations

import pytest

from orberad_homebox_pack import store
from orberad_homebox_pack.limits import RAMBLE_MAX, PackError
from world import edit, make_batch, rev


def note(ctx, bid, text, mode="append", **extra):
    return edit(ctx, bid, op="ramble", key="i1", text=text, mode=mode, **extra)


def test_ramble_op_append_replace_validation_and_caps(ctx):
    bid = make_batch(ctx)  # every batch may have a note
    first = rev(ctx, bid)
    v = note(ctx, bid, "nine felt doorstops")
    assert v["rev"] == first + 1
    it = v["items"][0]
    assert it["ramble"] == "nine felt doorstops" and it["cls"]["status"] == "idle"
    v = note(ctx, bid, "for the support team")
    assert v["items"][0]["ramble"] == "nine felt doorstops\nfor the support team"
    assert note(ctx, bid, "replaced", "replace")["items"][0]["ramble"] == "replaced"
    assert note(ctx, bid, "", "replace")["items"][0]["ramble"] == ""
    # of the unprintable only the newline survives
    assert note(ctx, bid, "a\tb\r\nc\x00d\x7f", "replace")["items"][0]["ramble"] == "ab\ncd"

    note(ctx, bid, "x" * RAMBLE_MAX, "replace")
    before = rev(ctx, bid)
    for text, mode in (("y", "append"), ("z" * (RAMBLE_MAX + 1), "replace")):
        with pytest.raises(PackError) as ei:
            note(ctx, bid, text, mode)
        assert ei.value.status == 400 and str(ei.value) == "too long"
    assert store.load(ctx, bid)["rev"] == before

    for wrong in (
        {"key": "i1", "text": "x", "mode": "nope"},
        {"key": "i1", "text": 5, "mode": "append"},
        {"key": "i9", "text": "x", "mode": "append"},
    ):
        with pytest.raises(PackError) as ei:
            edit(ctx, bid, op="ramble", **wrong)
        assert ei.value.status == 400
    with pytest.raises(PackError) as ei:
        note(ctx, bid, "x", z=1)
    assert ei.value.status == 400 and str(ei.value) == "unknown field"
