"""The list of what was written to Homebox, one row per item, for undo."""

from __future__ import annotations

import copy
import json
from pathlib import Path

from orberad_homebox_pack.store import _atomic_write, _locked


def _ledger_path(ctx) -> Path:
    return ctx.root / "ledger.jsonl"


def _read_ledger_unlocked(ctx) -> list:
    p = _ledger_path(ctx)
    if not p.is_file():
        return []
    out = []
    try:
        text = p.read_text(encoding="utf-8")
    except OSError:
        return []
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            out.append(row)
    return out


def _write_ledger_unlocked(ctx, rows: list) -> None:
    data = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows).encode("utf-8")
    _atomic_write(_ledger_path(ctx), data)


def _ledger_upsert_unlocked(ctx, row: dict) -> None:
    rows = _read_ledger_unlocked(ctx)
    for r in rows:
        if r.get("batch") == row.get("batch") and r.get("hb_id") == row.get("hb_id"):
            r["name"] = row.get("name", r.get("name"))
            r["updated_at"] = row.get("updated_at", r.get("updated_at"))
            r["key"] = row.get("key", r.get("key"))
            _write_ledger_unlocked(ctx, rows)
            return
    rows.append(row)
    _write_ledger_unlocked(ctx, rows)


def _row(ctx, bid: str, key: str, hb_id: str, name: str, updated_at, adopted: bool = False) -> dict:
    return {
        "ts": ctx.clock.now(),
        "batch": bid,
        "key": key,
        "hb_id": hb_id,
        "name": name,
        "updated_at": updated_at,
        "undone": False,
        "adopted": adopted,
        "touched": False,
    }


def known_ids(ctx) -> set:
    """Every Homebox id this plugin already counts as written."""
    with _locked(ctx):
        return {r.get("hb_id") for r in _read_ledger_unlocked(ctx)}


def own_row(ctx, bid: str, key: str) -> dict | None:
    """The row of what this item became, unless that was undone."""
    with _locked(ctx):
        rows = _read_ledger_unlocked(ctx)
    mine = [r for r in rows if r.get("batch") == bid and r.get("key") == key]
    return next((r for r in mine if r.get("hb_id") and not r.get("undone")), None)


def _mark(ctx, bid: str, hb_id: str, field: str) -> None:
    with _locked(ctx):
        rows = _read_ledger_unlocked(ctx)
        for r in rows:
            if r.get("batch") == bid and r.get("hb_id") == hb_id:
                r[field] = True
        _write_ledger_unlocked(ctx, rows)


def mark_undone(ctx, bid: str, hb_id: str) -> None:
    _mark(ctx, bid, hb_id, "undone")


def mark_touched(ctx, bid: str, hb_id: str) -> None:
    """Somebody may have changed the item between two steps of ours: never undo it."""
    _mark(ctx, bid, hb_id, "touched")


def ledger(ctx, n: int = 50, bid: str | None = None) -> list:
    with _locked(ctx):
        rows = _read_ledger_unlocked(ctx)
    if bid is not None:
        rows = [r for r in rows if r.get("batch") == bid]
    if not isinstance(n, int) or isinstance(n, bool) or n < 0:
        n = 50
    if n == 0:
        return []
    return copy.deepcopy(rows[-n:])
