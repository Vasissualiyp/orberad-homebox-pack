"""The HTTP handlers that read, edit batches, take photos and send to the models."""

from __future__ import annotations

import base64
import functools
from collections.abc import Callable
from typing import Any

from agentctl_core.kernel import redact
from agentctl_core.kernel.errors import ActlError
from agentctl_core.web.http import HttpError, Request, Response

from actl_homebox_pack import jobs, jobs_text, service
from actl_homebox_pack.limits import BID_RE, KEY_RE, PID_RE, PackError, bad

IMAGE_B64_MAX = 2_100_000
THUMB_B64_MAX = 90_000
ERROR_MAX = 200


def _handler(fn: Callable[[Request], Any]) -> Callable[[Request], Any]:
    """Turn the plugin's refusals, and those of the Homebox client, into HTTP answers."""

    @functools.wraps(fn)
    def run(req: Request) -> Any:
        try:
            return fn(req)
        except PackError as err:
            error = HttpError(err.status, err.code, str(err))
            error.extra = dict(err.extra)
        except HttpError:
            raise
        except ActlError as err:
            message = redact.text(str(err))[:ERROR_MAX]
            error = HttpError(getattr(err, "status", 502), getattr(err, "code", "error"), message)
        raise error from None

    return run


def _client(req: Request) -> Any:
    return req.app.services.require("homebox-pack.client", ">=1,<2")


def _ctx(req: Request) -> Any:
    return _client(req)._ctx


def _body(req: Request, allowed: set) -> dict:
    body = req.json
    if not isinstance(body, dict):
        raise bad("bad body")
    if set(body) - allowed:
        raise bad("unknown field")
    return body


def _bid(req: Request) -> str:
    bid = req.params.get("bid", "")
    if not BID_RE.match(bid):
        raise PackError(404, "not_found", "no such batch")
    return bid


def _key(value) -> str:
    if not isinstance(value, str) or not KEY_RE.match(value):
        raise bad("bad key")
    return value


def _flag(req: Request, name: str) -> bool:
    value = req.arg(name)
    if value not in (None, "1"):
        raise bad("bad query")
    return value == "1"


def _decode_b64(value, cap: int) -> bytes:
    if not isinstance(value, str) or not value:
        raise bad("bad image")
    if len(value) > cap:
        raise PackError(413, "too_large", "photo too large")
    try:
        return base64.b64decode(value, validate=True)
    except ValueError:
        raise bad("bad image") from None


@_handler
def state(req: Request) -> dict:
    return _client(req).state()


@_handler
def places(req: Request) -> dict:
    # one place or item by id, for the screen that an address opens
    if req.arg("id") is not None:
        return {"target": service.target(_ctx(req), req.arg("type"), req.arg("id"))}
    homebox = _ctx(req).homebox
    q = (req.arg("q") or "").strip()
    if q:
        return {"results": homebox.find(q)}
    return {"tree": homebox.tree()}


@_handler
def batch_list(req: Request) -> dict:
    return {"batches": _client(req).batches()}


@_handler
def live(req: Request) -> dict:
    return {"batch": _client(req).live()}


@_handler
def tags(req: Request) -> dict:
    fresh = _flag(req, "fresh")
    return {"tags": _client(req).tags(fresh)}


@_handler
def ledger(req: Request) -> dict:
    bid = req.arg("batch")
    if bid is not None and not BID_RE.match(bid):
        raise bad("bad batch")
    return {"rows": _client(req).ledger(bid)}


@_handler
def batch(req: Request) -> dict:
    return {"batch": _client(req).batch(_bid(req))}


@_handler
def photo(req: Request) -> Response:
    pid = req.params.get("pid", "")
    if not PID_RE.match(pid):
        raise PackError(404, "not_found", "no such photo")
    data, mime = _client(req).photo(_bid(req), pid, _flag(req, "thumb"))
    headers = {"x-content-type-options": "nosniff"}
    return Response(status=200, body=data, content_type=mime, headers=headers, inline=True)


@_handler
def new_batch(req: Request) -> dict:
    body = _body(req, {"target", "ref", "quick", "auto_fill"})
    target = body.get("target")
    if not isinstance(target, dict) or set(target) - {"type", "id"}:
        raise bad("bad target")
    made = _client(req).new_batch(
        target.get("type"),
        target.get("id"),
        ref=body.get("ref"),
        quick=body.get("quick", False),
        auto_fill=body.get("auto_fill", False),
    )
    return {"batch": made}


@_handler
def op(req: Request) -> dict:
    body = req.json
    if not isinstance(body, dict):
        raise bad("bad body")
    # the fields of each op are checked where the op is known
    return {"batch": _client(req).op(_bid(req), body, body.get("expect_rev"))}


@_handler
def add_photo(req: Request) -> dict:
    body = _body(req, {"item", "image", "thumb", "src"})
    image = _decode_b64(body.get("image"), IMAGE_B64_MAX)
    thumb = body.get("thumb")
    small = None if thumb is None else _decode_b64(thumb, THUMB_B64_MAX)
    item = body.get("item")
    if item not in (None, "new"):
        item = _key(item)
    view, pid = _client(req).add_photo(_bid(req), image, small, item, body.get("src"))
    return {"batch": view, "pid": pid}


def _check_place(ctx, side: str, body: dict) -> None:
    """`to` is the destination that the page showed beside the button. After a restart with other
    settings it may be another one: then nothing is sent."""
    if body.get("to") not in (None, service._dest(ctx, side)["destination"]):
        message = "it would be sent to another place now: look where, then press again"
        raise PackError(409, "destination_changed", message)


@_handler
def describe(req: Request) -> dict:
    body = _body(req, {"key", "pid", "force", "all", "to", "via"})
    ctx, bid = _ctx(req), _bid(req)
    _check_place(ctx, "vision", body)
    if body.get("all") is True:
        view, _queued = jobs.describe_all(ctx, bid)
    else:
        pid, force = body.get("pid"), body.get("force", False)
        if pid is not None and (not isinstance(pid, str) or not PID_RE.match(pid)):
            raise bad("bad pid")
        if not isinstance(force, bool):
            raise bad("bad force")
        view = jobs.describe_item(ctx, bid, _key(body.get("key")), pid, force)
    return {"batch": view, "queued": ctx.vision_queue.pending()}


@_handler
def fill(req: Request) -> dict:
    body = _body(req, {"key", "how", "to", "via"})
    how = body.get("how")
    if how not in ("model", "words"):
        raise bad("bad how")
    ctx, run = _ctx(req), jobs_text.fill_words
    if how == "model":
        _check_place(ctx, "text", body)
        run = jobs_text.classify_item
    return {"batch": run(ctx, _bid(req), _key(body.get("key")))}
