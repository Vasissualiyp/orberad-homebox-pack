"""The command's answers as text. Names come from Homebox and from people, so every line is
freed of control characters before it reaches a terminal."""

from __future__ import annotations

from orberad_homebox_pack.limits import CTRL_RE

OPEN_THE_PAGE = "To write this, open the page Pack and confirm it there."


def clean(value) -> str:
    return CTRL_RE.sub("", str(value))


def _lines(lines: list) -> str:
    return "\n".join(clean(line) for line in lines)


def _target_path(target) -> str:
    if not isinstance(target, dict):
        return "?"
    path = target.get("path")
    if isinstance(path, list) and path:
        return " › ".join(str(x) for x in path)
    return str(target.get("name") or "?")


def _batches_text(rows) -> str:
    if not rows:
        return "no batches"
    lines = []
    for r in rows:
        lines.append(
            f"{r.get('id')}  {r.get('state') or '?'!s:<7}  {_target_path(r.get('target'))}  "
            f"{r.get('items', 0)} items · {r.get('photos', 0)} photos · {r.get('named', 0)} named"
        )
    return _lines(lines)


def _item_line(it: dict) -> str:
    name = it.get("name") or "(unnamed)"
    photos = it.get("photos") if isinstance(it.get("photos"), list) else []
    bits = [f"  {it.get('key')}  {name} ×{it.get('quantity', 1)}  {len(photos)} photos"]
    if it.get("skip"):
        bits.append("skipped")
    if it.get("tags"):
        bits.append("tags " + ",".join(str(t) for t in it.get("tags") or []))
    if it.get("new_tags"):
        bits.append("new tags " + ",".join(str(t) for t in it.get("new_tags") or []))
    st = it.get("status")
    if st and st != "pending":
        bits.append(str(st) + (f": {it.get('error')}" if it.get("error") else ""))
    ai = it.get("ai") if isinstance(it.get("ai"), dict) else {}
    if ai.get("status") and ai.get("status") != "idle":
        bits.append(
            "AI " + str(ai.get("status")) + (f" ({ai.get('error')})" if ai.get("error") else "")
        )
    return "  ".join(bits)


def _show_text(v: dict) -> str:
    counts = v.get("counts") or {}
    lines = [
        f"batch {v.get('id')}  {v.get('state')}  rev {v.get('rev')}",
        "path: " + _target_path(v.get("target")),
        f"counts: {counts.get('items', 0)} items · {counts.get('photos', 0)} photos · "
        f"{counts.get('named', 0)} named · {counts.get('skipped', 0)} skipped",
    ]
    lines.extend(_item_line(it) for it in v.get("items") or [])
    return _lines(lines)


def _plan_text(plan: dict) -> str:
    lines = [
        f"pack into {_target_path(plan.get('target'))}  "
        f"{len(plan.get('creates') or [])} items · {plan.get('photos', 0)} photos · "
        f"{plan.get('skipped', 0)} skipped"
    ]
    for c in plan.get("creates") or []:
        tags = [t.get("name") for t in c.get("tags") or []]
        tags += ["+" + str(t) for t in c.get("new_tags") or []]
        line = (
            f"  {c.get('key')}  {c.get('name')} ×{c.get('quantity', 1)}  "
            f"{len(c.get('photos') or [])} photos"
        )
        if tags:
            line += "  tags " + ",".join(str(x) for x in tags if x)
        if c.get("step") != "create":
            line += f"  ({c.get('step')})"
        lines.append(line)
    lines.extend(f"  problem: {text}" for text in plan.get("problems") or [])
    lines.extend(f"  note: {text}" for text in plan.get("notes") or [])
    lines.append(f"plan {plan.get('digest')}")
    return _lines(lines)


def _undo_text(res: dict) -> str:
    rows = res.get("rows") or []
    if not rows:
        return "nothing to undo"
    lines = []
    for r in rows:
        line = f"  {r.get('key')}  {r.get('name') or ''}  {'ok' if r.get('ok') else 'refused'}"
        if r.get("why"):
            line += f": {r['why']}"
        lines.append(line)
    lines.append(f"plan {res.get('digest')}")
    return _lines(lines)


def _ledger_text(rows: list) -> str:
    if not rows:
        return "no ledger rows"
    return _lines(
        [
            f"  {r.get('batch')}  {r.get('key')}  {r.get('name') or ''}  {r.get('hb_id') or ''}"
            + ("  undone" if r.get("undone") else "")
            for r in rows
        ]
    )


def _models_text(models: dict) -> str:
    lines = []
    for side, kind in (("vision", "picture model"), ("text", "text model")):
        dest = models[side]
        if dest["on"]:
            line = f"{kind}: {dest['provider']}, goes to {dest['destination']}"
        else:
            line = f"{kind}: off"
        if dest["problem"]:
            line += f"  problem: {dest['problem']}"
        lines.append(line)
    lines.append("nothing is sent by this command")
    return _lines(lines)


def _gc_text(res: dict) -> str:
    removed = len(res.get("removed") or [])
    return f"removed {removed} batches, freed {res.get('photos_freed', 0)} photos"
