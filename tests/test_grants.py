"""One confirm, one use."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from orberad_homebox_pack import grants
from orberad_homebox_pack.limits import GRANT_S, GRANTS_KEPT, PackError

BID, DIGEST = "pk-0000000a", "a" * 64


def request(device="alice-phone", surface="web", human=True):
    return SimpleNamespace(actor=SimpleNamespace(device=device, surface=surface, human=human))


def refused(ctx, req, kind="write", bid=BID, digest=DIGEST):
    with pytest.raises(PackError) as ei:
        grants.consume(ctx, req, kind, bid, digest)
    assert ei.value.code == "not_shown"
    return ei.value.status


def test_a_grant_works_once(ctx):
    grants.issue(ctx, request(), "write", BID, DIGEST, None)
    assert grants.consume(ctx, request(), "write", BID, DIGEST)["keys"] is None
    assert refused(ctx, request()) == 409


def test_only_for_the_same_device_kind_batch_and_digest(ctx):
    grants.issue(ctx, request(), "write", BID, DIGEST, None)
    for args in (
        {"req": request("bob-phone")},
        {"req": request(), "kind": "undo"},
        {"req": request(), "bid": "pk-0000000b"},
        {"req": request(), "digest": "b" * 64},
    ):
        assert refused(ctx, **args) == 409
    for req in (request(surface="cli"), request(human=False), request(device="")):
        assert refused(ctx, req) == 403
    assert grants.consume(ctx, request(), "write", BID, DIGEST)


def test_it_ends_after_ten_minutes(ctx):
    grants.issue(ctx, request(), "undo", BID, DIGEST, ["i2"])
    ctx.clock.advance(GRANT_S - 1)
    assert grants.consume(ctx, request(), "undo", BID, DIGEST)["keys"] == ["i2"]
    grants.issue(ctx, request(), "undo", BID, DIGEST, None)
    ctx.clock.advance(GRANT_S + 1)
    assert refused(ctx, request(), kind="undo") == 409


def test_at_most_twenty_are_kept(ctx):
    for n in range(GRANTS_KEPT + 3):
        grants.issue(ctx, request(), "write", f"pk-{n:08x}", DIGEST, None)
    assert len(ctx.store("grants").read()["grants"]) == GRANTS_KEPT
    assert refused(ctx, request(), bid="pk-00000000") == 409
