"""Writing a confirmed batch to Homebox, in a thread that holds the batch's writer lock."""

from __future__ import annotations

import copy
import threading

from orberad.kernel import redact

from orberad_homebox_pack.batches import view
from orberad_homebox_pack.hbwrite import Writer
from orberad_homebox_pack.limits import PackError
from orberad_homebox_pack.planning import _collect_new_tags, plan_of
from orberad_homebox_pack.store import (
    _check_commit_state,
    _find_item,
    _load_unlocked,
    _locked,
    _touch,
    load,
    writer_lock,
)

ERROR_MAX = 200


def _err_text(exc) -> str:
    if isinstance(exc, PackError) or getattr(exc, "code", None):
        return redact.text(str(exc))[:ERROR_MAX] or "homebox unreachable"
    return "homebox unreachable"


def change_item(ctx, bid: str, key: str, fn) -> bool:
    """Change one item of a batch that is being written; False when it no longer is."""
    with _locked(ctx):
        try:
            b = _load_unlocked(ctx, bid)
        except PackError:
            return False
        it = _find_item(b, key)
        if b.get("state") != "writing" or it is None:
            return False
        fn(b, it)
        _touch(ctx, b)
    ctx.changed(bid, b["rev"])
    return True


def _progress_done(b: dict) -> None:
    prog = b.get("progress")
    if not isinstance(prog, dict):
        prog = {"done": 0, "total": sum(1 for it in b["items"] if not it.get("skip"))}
        b["progress"] = prog
    prog["done"] = min(int(prog.get("done", 0)) + 1, int(prog.get("total", 0)))


def _mark_item_error(ctx, bid: str, key: str, err: str, status: str = "error") -> None:
    def mark(b, it):
        it["status"] = status
        it["error"] = err
        _progress_done(b)

    change_item(ctx, bid, key, mark)


def _end_run(ctx, bid: str, error: str | None = None) -> None:
    """The batch leaves "writing": done when every item is written, else partial."""
    with _locked(ctx):
        b = _load_unlocked(ctx, bid)
        if b.get("state") != "writing":
            return
        items = [it for it in b["items"] if not it.get("skip")]
        done = bool(items) and all(it.get("status") == "written" for it in items)
        if error:
            for it in items:
                if it.get("status") not in ("written", "unsure"):
                    it["status"] = "error"
                    it["error"] = error
        b["state"] = "done" if done else "partial"
        handled = sum(1 for it in items if it.get("status") != "pending")
        b["progress"] = {"done": handled, "total": len(items)}
        _touch(ctx, b)
    ctx.changed(bid, b["rev"])


def _fail_unwritten(ctx, bid: str, err: str) -> None:
    _end_run(ctx, bid, error=err)


def _create_new_tags(writer: Writer, names: list) -> tuple[dict, dict]:
    created, failed = {}, {}
    for cf, nm in names:
        try:
            created[cf] = writer.create_tag(nm)["id"]
        except Exception as exc:
            failed[cf] = _err_text(exc)
    return created, failed


def _write_batch(ctx, bid: str, writer: Writer) -> None:
    from orberad_homebox_pack.writeitem import _process_item

    b = load(ctx, bid)
    if b.get("state") != "writing":
        return
    target = copy.deepcopy(b.get("target"))
    names = _collect_new_tags(b)
    keys = [it["key"] for it in b["items"] if not it.get("skip")]
    writer.forget()
    try:
        cont = writer.container(target["type"], target["homebox_id"])
    except Exception as exc:
        _fail_unwritten(ctx, bid, _err_text(exc))
        return
    created, failed = _create_new_tags(writer, names)
    for key in keys:
        if writer.gave_up:
            break  # the rest stays pending
        _process_item(ctx, bid, key, writer, cont, created, failed)
    _end_run(ctx, bid)


def _run_commit(ctx, bid: str, handle) -> None:
    writer = Writer(ctx)
    try:
        _write_batch(ctx, bid, writer)
    except Exception as exc:
        ctx.log.warning("write of %s stopped: %s", bid, type(exc).__name__)
        try:
            _end_run(ctx, bid, error="interrupted: press Retry")
        except Exception as inner:
            ctx.log.warning("cannot save the end of %s: %s", bid, type(inner).__name__)
    finally:
        try:
            writer.forget()
        finally:
            handle.close()  # the last act: from here on the write is over


def _start_unlocked(ctx, b: dict) -> None:
    total = already = 0
    for it in b["items"]:
        if it.get("skip"):
            continue
        total += 1
        if it.get("status") == "written":
            already += 1
        elif it.get("status") == "error":
            it["status"] = "pending"
            it["error"] = None
    b["state"] = "writing"
    b["progress"] = {"done": already, "total": total}
    _touch(ctx, b)


def commit(ctx, bid: str, digest: str, tags: list, target=None, wait: bool = False) -> dict:
    """Start writing the plan that has this digest. Only the confirm route calls this, after it
    consumed the person's grant."""
    with _locked(ctx):
        b = _load_unlocked(ctx, bid)
        _check_commit_state(b)
        plan = plan_of(b, tags, target)
        if digest != plan["digest"]:
            raise PackError(409, "plan_changed", "plan changed: review again")
        if plan["problems"]:
            raise PackError(400, "bad_request", plan["problems"][0])
        # what was shown is what is written, also when a place or a tag changed in Homebox
        b["target"] = plan["target"]
        for row in plan["creates"]:
            _find_item(b, row["key"])["tags"] = [tag["id"] for tag in row["tags"]]
        handle = writer_lock(ctx, bid)
        try:
            _start_unlocked(ctx, b)
        except BaseException:
            handle.close()
            raise
        snap = view(ctx, b)
    ctx.changed(bid, b["rev"])
    if wait:
        _run_commit(ctx, bid, handle)
        return view(ctx, load(ctx, bid))
    threading.Thread(
        target=_run_commit, args=(ctx, bid, handle), name="homebox-pack-write", daemon=True
    ).start()
    return snap
