"""One confirm, one use: what a person was shown, on which device, for ten minutes."""

from __future__ import annotations

from orberad_homebox_pack.limits import GRANT_S, GRANTS_KEPT, PackError


def _grants(data: dict, now: float) -> list:
    rows = data.get("grants")
    rows = rows if isinstance(rows, list) else []
    return [g for g in rows if isinstance(g, dict) and g.get("until", 0) > now]


def issue(ctx, req, kind: str, bid: str, digest: str, keys: list | None) -> None:
    """Remember that this device was shown the plan with this digest."""
    device = req.actor.device
    if not device:
        return
    now = ctx.clock.now()
    grant = {
        "kind": kind,
        "bid": bid,
        "digest": digest,
        "device": device,
        "keys": keys,
        "until": now + GRANT_S,
    }

    def add(data: dict) -> dict:
        same = ("kind", "bid", "device")
        rows = [g for g in _grants(data, now) if any(g.get(k) != grant[k] for k in same)]
        return {**data, "grants": [*rows, grant][-GRANTS_KEPT:]}

    ctx.store("grants").update(add)


def consume(ctx, req, kind: str, bid: str, digest: str) -> dict:
    """The grant for this confirm, removed in the same step that finds it."""
    actor = req.actor
    if not (actor.surface == "web" and actor.human and actor.device):
        raise PackError(403, "not_shown", "review again")
    now = ctx.clock.now()
    wanted = {"kind": kind, "bid": bid, "digest": digest, "device": actor.device}
    found: list = []

    def take(data: dict) -> dict | None:
        rows = _grants(data, now)
        for grant in rows:
            if all(grant.get(k) == v for k, v in wanted.items()):
                found.append(grant)
                rows.remove(grant)
                return {**data, "grants": rows}
        return None

    ctx.store("grants").update(take)
    if not found:
        raise PackError(409, "not_shown", "review again")
    return found[0]
