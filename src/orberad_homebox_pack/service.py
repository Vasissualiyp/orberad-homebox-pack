"""The service `homebox-pack.client` 1.0: what another plugin may do with batches.

It reads, adds photos and edits batches, and makes dry runs. It cannot write to Homebox, undo,
decide an item, discard a batch or send anything to a model: those are web routes with a person
behind them.
"""

from __future__ import annotations

from orberad_homebox_pack import (
    batches,
    jobs,
    ledger,
    ops,
    photos,
    planning,
    providers,
    store,
    undo,
)
from orberad_homebox_pack.hbwrite import Writer
from orberad_homebox_pack.limits import (
    CTRL_RE,
    DESC_MAX,
    MAX_ITEMS,
    MAX_PER_ITEM,
    MAX_PHOTOS,
    NAME_MAX,
    PHOTO_MAX,
    QTY_MAX,
    RAMBLE_MAX,
    TAGS_PER_ITEM,
    THUMB_MAX,
    TYPES,
    UUID_RE,
    PackError,
    bad,
)

MIMES = {"jpg": "image/jpeg", "png": "image/png"}
TARGET_NAME_MAX = 80
PATH_MAX = 12
LEDGER_ROWS = 50
LIMITS = {
    "items": MAX_ITEMS,
    "photos": MAX_PHOTOS,
    "per_item": MAX_PER_ITEM,
    "tags": TAGS_PER_ITEM,
    "photo_bytes": PHOTO_MAX,
    "thumb_bytes": THUMB_MAX,
    "note": RAMBLE_MAX,
    "name": NAME_MAX,
    "description": DESC_MAX,
    "quantity": QTY_MAX,
}


def _fit(value) -> str:
    """Homebox names are free text: fit them to the store's limits, without control characters."""
    return CTRL_RE.sub(" ", str(value)).strip()[:TARGET_NAME_MAX]


def target(ctx, kind, hid) -> dict:
    """Name and place are looked up here, never taken from the caller."""
    if kind not in TYPES or not isinstance(hid, str) or not UUID_RE.match(hid):
        raise bad("bad id")
    row = ctx.homebox.place(hid).get("row") if kind == "location" else ctx.homebox.item(hid)
    if not row:
        raise PackError(404, "not_found", "it is not in Homebox any more")
    path = row.get("path") if isinstance(row.get("path"), list) else []
    name = row.get("name")
    return {
        "type": kind,
        "homebox_id": hid,
        "name": _fit(name) if isinstance(name, str) else "",
        "path": [_fit(part) for part in path][-PATH_MAX:],
    }


def plan(ctx, bid: str) -> dict:
    """The dry run of a write, with the tags and the place as Homebox has them now."""
    Writer(ctx).forget()
    kept = store.load(ctx, bid)["target"]
    return planning.plan(ctx, bid, target=target(ctx, kept["type"], kept["homebox_id"]))


def _dest(ctx, side: str) -> dict:
    """Where this side's requests go, in words: never an address, a path or a key."""
    endpoint = getattr(ctx.models, side)
    words, where = providers.destination(endpoint.url) if endpoint else ("", "")
    return {
        "on": endpoint is not None,
        "provider": getattr(ctx.models, f"{side}_provider"),
        "destination": words,
        "where": where,
        "problem": ctx.models.problem(side),
    }


class PackClient:
    def __init__(self, ctx) -> None:
        self._ctx = ctx

    def state(self) -> dict:
        ctx = self._ctx
        setup = ctx.homebox.setup()
        return {
            "v": 1,
            "homebox": {"configured": setup is None, "text": str(setup["text"]) if setup else ""},
            "models": {side: _dest(ctx, side) for side in ("vision", "text")},
            "auto_describe": ctx.limits.auto_describe,
            "left_today": jobs.left_today(ctx),
            "limits": dict(LIMITS),
        }

    def batches(self) -> list:
        return batches.batches(self._ctx)

    def live(self) -> dict | None:
        return batches.live(self._ctx)

    def batch(self, bid: str) -> dict:
        return batches.view(self._ctx, store.load(self._ctx, bid))

    def new_batch(self, kind, hid, *, ref=None, quick=False, auto_fill=False) -> dict:
        ctx = self._ctx
        made = batches.new_batch(ctx, target(ctx, kind, hid), ref, quick, auto_fill)
        ctx.changed(made["id"], made["rev"])
        return batches.view(ctx, made)

    def op(self, bid: str, op: dict, expect_rev: int) -> dict:
        if not isinstance(op, dict):
            raise bad("bad op")
        return ops.apply(self._ctx, bid, {**op, "expect_rev": expect_rev}, expect_rev)

    def add_photo(self, bid, image, thumb=None, item=None, src="headset") -> tuple[dict, str]:
        made, pid = photos.add_photo(self._ctx, bid, image, thumb, item, src)
        return batches.view(self._ctx, made), pid

    def photo(self, bid: str, pid: str, thumb: bool = False) -> tuple[bytes, str]:
        data, fmt = photos.photo_bytes(self._ctx, bid, pid, thumb)
        return data, MIMES[fmt]

    def tags(self, fresh: bool = False) -> list:
        return Writer(self._ctx).list_tags(force=fresh)

    def plan(self, bid: str) -> dict:
        return plan(self._ctx, bid)

    def undo_plan(self, bid: str, keys: list | None = None) -> dict:
        return undo.undo_plan(self._ctx, bid, keys)

    def ledger(self, bid: str | None = None) -> list:
        return ledger.ledger(self._ctx, LEDGER_ROWS, bid)
