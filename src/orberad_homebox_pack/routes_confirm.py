"""Plan, write, undo, decide and discard. What changes Homebox or throws work away is here, and
each of these but the two dry runs needs a person's click on this page."""

from __future__ import annotations

from orberad.web.http import Request

from orberad_homebox_pack import batches, grants, service, store, writeitem, writing
from orberad_homebox_pack import undo as undoing
from orberad_homebox_pack.hbwrite import Writer
from orberad_homebox_pack.limits import GRANT_S, bad
from orberad_homebox_pack.routes import _bid, _body, _ctx, _handler, _key


def _digest(body: dict) -> str:
    digest = body.get("digest")
    if not isinstance(digest, str) or len(digest) != 64:
        raise bad("bad digest")
    return digest


@_handler
def plan(req: Request) -> dict:
    _body(req, set())
    ctx, bid = _ctx(req), _bid(req)
    shown = service.plan(ctx, bid)
    grants.issue(ctx, req, "write", bid, shown["digest"], None)
    return {"plan": shown, "expires_in": GRANT_S}


@_handler
def write(req: Request) -> dict:
    body = _body(req, {"digest", "via"})
    ctx, bid, digest = _ctx(req), _bid(req), _digest(body)
    grants.consume(ctx, req, "write", bid, digest)
    writer = Writer(ctx)
    writer.forget()
    kept = store.load(ctx, bid)["target"]
    target = service.target(ctx, kept["type"], kept["homebox_id"])
    return {"batch": writing.commit(ctx, bid, digest, writer.list_tags(force=True), target)}


@_handler
def undo_plan(req: Request) -> dict:
    body = _body(req, {"keys"})
    ctx, bid = _ctx(req), _bid(req)
    keys = body.get("keys")
    if keys is not None:
        if not isinstance(keys, list) or not keys:
            raise bad("bad keys")
        keys = [_key(key) for key in keys]
    shown = undoing.undo_plan(ctx, bid, keys)
    grants.issue(ctx, req, "undo", bid, shown["digest"], keys)
    return {"plan": shown, "expires_in": GRANT_S}


@_handler
def undo(req: Request) -> dict:
    body = _body(req, {"digest", "via"})
    ctx, bid, digest = _ctx(req), _bid(req), _digest(body)
    grant = grants.consume(ctx, req, "undo", bid, digest)
    return {"rows": undoing.undo(ctx, bid, grant["keys"], digest)["rows"]}


@_handler
def resolve(req: Request) -> dict:
    body = _body(req, {"key", "as", "via"})
    return {"batch": writeitem.resolve(_ctx(req), _bid(req), _key(body.get("key")), body.get("as"))}


@_handler
def discard(req: Request) -> dict:
    _body(req, {"via"})
    ctx, bid = _ctx(req), _bid(req)
    rev = store.load(ctx, bid)["rev"]
    batches.discard(ctx, bid)
    ctx.changed(bid, rev)
    return {"ok": True}
