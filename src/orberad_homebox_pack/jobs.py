"""Work for the models, one job at a time per queue, and the pictures' side of it."""

from __future__ import annotations

import copy
import datetime
import json
import threading

from orberad_homebox_pack import models
from orberad_homebox_pack.batches import view
from orberad_homebox_pack.hbwrite import Writer
from orberad_homebox_pack.limits import (
    AI_FAIL_STOP,
    CLASSIFY_QUEUE,
    DESCRIBE_QUEUE,
    PackError,
    bad,
)
from orberad_homebox_pack.merge import _item_ramble, _vision_of, apply_ai
from orberad_homebox_pack.store import (
    _atomic_write,
    _check_open,
    _find_item,
    _find_item_index,
    _item_by_key,
    _load_unlocked,
    _locked,
    _named,
    _photo_path,
    _save,
    _touch,
    batch_ids,
)

RESTARTED = "the server was restarted: press again"
LIMITS = {
    "vision": ("describe-count.json", "vision_per_day", "describe limit reached for today"),
    "text": ("classify-count.json", "text_per_day", "text model limit reached for today"),
}


class Queue:
    """Jobs waiting for a worker. A new job for the same item replaces the waiting one."""

    def __init__(self, limit: int, full: str, run):
        self.limit, self.full, self.run = limit, full, run
        self._cond = threading.Condition()
        self._jobs: list = []

    def submit(self, job: dict) -> None:
        job = dict(job)
        key = (job.get("bid"), job.get("key"))
        with self._cond:
            for i, j in enumerate(self._jobs):
                if (j.get("bid"), j.get("key")) == key:
                    self._jobs[i] = job
                    self._cond.notify()
                    return
            if len(self._jobs) >= self.limit:
                raise PackError(429, "full", self.full)
            self._jobs.append(job)
            self._cond.notify()

    def take(self, timeout: float = 0.0) -> dict | None:
        with self._cond:
            if not self._jobs and timeout:
                self._cond.wait(timeout)
            return self._jobs.pop(0) if self._jobs else None

    def waiting(self) -> set:
        with self._cond:
            return {(j.get("bid"), j.get("key")) for j in self._jobs}

    def pending(self) -> int:
        with self._cond:
            return len(self._jobs)


def make_queues(ctx) -> None:
    from orberad_homebox_pack.jobs_text import _classify_job

    ctx.vision_queue = Queue(DESCRIBE_QUEUE, "describe queue full", _describe_job)
    ctx.text_queue = Queue(CLASSIFY_QUEUE, "classify queue full", _classify_job)


def run_one(ctx, queue: Queue, timeout: float = 0.0) -> bool:
    job = queue.take(timeout)
    if job is None:
        return False
    try:
        queue.run(ctx, job)
    except Exception as exc:  # one broken job must not end the worker
        ctx.log.warning("a model job failed: %s", type(exc).__name__)
    return True


def _recover_states(ctx, queue: Queue, field: str) -> None:
    """Model work of a server that stopped: say so, instead of showing it as running."""
    waiting = queue.waiting()
    if not ctx.root.is_dir():
        return
    with _locked(ctx):
        for bid in batch_ids(ctx):
            try:
                b = _load_unlocked(ctx, bid)
            except PackError:
                continue
            stale = [
                it[field]
                for it in b["items"]
                if isinstance(it.get(field), dict)
                and it[field].get("status") in ("queued", "thinking")
                and (bid, it["key"]) not in waiting
            ]
            for state in stale:
                state["status"], state["error"] = "failed", RESTARTED
            if stale:
                b["rev"] += 1
                _save(ctx, b)


def run_queue(ctx, queue: Queue, stop) -> None:
    """The body of a worker: one job at a time until the server stops."""
    try:
        _recover_states(ctx, queue, "ai" if queue.run is _describe_job else "cls")
    except (PackError, OSError) as exc:
        ctx.log.warning("cannot look at the batches: %s", type(exc).__name__)
    while not stop.is_set():
        run_one(ctx, queue, timeout=0.5)


def _day(ctx) -> str:
    now = datetime.datetime.fromtimestamp(ctx.clock.now(), datetime.UTC)
    return now.strftime("%Y-%m-%d")


def _peek_count_unlocked(ctx, side: str) -> int:
    p = ctx.root / LIMITS[side][0]
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    if (
        isinstance(d, dict)
        and d.get("day") == _day(ctx)
        and isinstance(d.get("n"), int)
        and not isinstance(d.get("n"), bool)
    ):
        return d["n"]
    return 0


def _spent_unlocked(ctx, side: str) -> bool:
    return _peek_count_unlocked(ctx, side) >= getattr(ctx.limits, LIMITS[side][1])


def take_slot(ctx, side: str) -> bool:
    """Count one request against today's limit, BEFORE it is sent."""
    with _locked(ctx):
        if _spent_unlocked(ctx, side):
            return False
        n = _peek_count_unlocked(ctx, side) + 1
        data = json.dumps({"day": _day(ctx), "n": n}).encode("utf-8")
        _atomic_write(ctx.root / LIMITS[side][0], data)
        return True


def left_today(ctx) -> dict:
    with _locked(ctx):
        return {
            side: max(0, getattr(ctx.limits, names[1]) - _peek_count_unlocked(ctx, side))
            for side, names in LIMITS.items()
        }


def check_model(ctx, side: str) -> None:
    """Refuse at once what cannot be sent: no server, or today's limit used up."""
    if getattr(ctx.models, side) is None:
        kind = "picture" if side == "vision" else "text"
        raise PackError(409, "model_off", f"no {kind} model is set up")
    with _locked(ctx):
        if _spent_unlocked(ctx, side):
            raise PackError(429, "model_limit", LIMITS[side][2])


def _tag_list(ctx) -> list:
    try:
        return Writer(ctx).list_tags()
    except Exception:  # without tags the model still names the thing
        return []


def _at_rest(ctx, b: dict, state: dict) -> None:
    """Nothing came of a model job: do not show it as running."""
    if state.get("status") in ("queued", "thinking"):
        state["status"] = "idle"
        _touch(ctx, b)
        ctx.changed(b["id"], b["rev"])


def _ai_failed(ctx, bid: str, key: str, pid: str, msg: str) -> None:
    with _locked(ctx):
        try:
            b = _load_unlocked(ctx, bid)
        except PackError:
            return
        if b.get("state") != "open":
            return
        it = _find_item(b, key)
        if it is None:
            return
        if pid not in (it.get("photos") or []):
            return _at_rest(ctx, b, it["ai"])
        it["ai"]["status"] = "failed"
        it["ai"]["error"] = msg
        n = ctx.ai_failures.get(bid, 0) + 1
        ctx.ai_failures[bid] = n
        if n >= AI_FAIL_STOP:
            b["ai_auto"] = False
        _touch(ctx, b)
    ctx.changed(bid, b["rev"])


def _start_describe(ctx, bid: str, key: str, pid: str) -> tuple | None:
    """(picture, format, hint), with the item marked "thinking"; None when nothing is to do."""
    with _locked(ctx):
        try:
            b = _load_unlocked(ctx, bid)
        except PackError:
            return None
        it = _find_item(b, key)
        if b.get("state") != "open" or it is None:
            return None
        if pid not in (it.get("photos") or []):
            return _at_rest(ctx, b, it["ai"])
        meta = b.get("photos", {}).get(pid)
        if not isinstance(meta, dict) or meta.get("fmt") not in ("jpg", "png"):
            return None
        try:
            image = _photo_path(ctx, bid, pid, meta["fmt"]).read_bytes()
        except OSError:
            return _at_rest(ctx, b, it["ai"])
        it["ai"]["status"] = "thinking"
        it["ai"]["error"] = None
        _touch(ctx, b)
        hint = ((it.get("name") or "") + " " + (it.get("description") or "")).strip()
    ctx.changed(bid, b["rev"])
    return image, meta["fmt"], hint


def _keep_description(ctx, bid, key, pid, res: dict, force: bool, tags: list) -> bool:
    """Put a picture's answer into the item. True when the note is now to be read as well."""
    with _locked(ctx):
        try:
            b = _load_unlocked(ctx, bid)
        except PackError:
            return False
        it = _find_item(b, key)
        if b.get("state") != "open" or it is None:
            return False
        if pid not in (it.get("photos") or []):  # the photo is gone: drop the answer
            _at_rest(ctx, b, it["ai"])
            return False
        src = copy.deepcopy(it)
        src["vision"] = _vision_of(res)
        read_note = bool(
            b.get("quick")
            and b.get("auto_fill")
            and ctx.models.text is not None
            and _item_ramble(it).strip()
        )
        updated = src if read_note else apply_ai(src, res, force, tags)
        updated["ai"]["status"] = "ok"
        updated["ai"]["error"] = None
        b["items"][_find_item_index(b, key)] = updated
        ctx.ai_failures.pop(bid, None)
        _touch(ctx, b)
    ctx.changed(bid, b["rev"])
    return read_note


def _describe_job(ctx, job: dict) -> None:
    bid, key, pid = job.get("bid"), job.get("key"), job.get("pid")
    if ctx.models.vision is None:
        return
    started = _start_describe(ctx, bid, key, pid)
    if started is None:
        return
    image, fmt, hint = started
    tags = _tag_list(ctx)
    tag_names = [t.get("name") for t in tags if isinstance(t.get("name"), str)]
    if not take_slot(ctx, "vision"):
        _ai_failed(ctx, bid, key, pid, LIMITS["vision"][2])
        return
    try:
        res = models.describe(ctx, image, fmt, tag_names, hint)
    except models.ModelError as exc:
        _ai_failed(ctx, bid, key, pid, str(exc))
        return
    except Exception as exc:
        ctx.log.warning("describe failed: %s", type(exc).__name__)
        _ai_failed(ctx, bid, key, pid, "describe failed")
        return
    if _keep_description(ctx, bid, key, pid, res, bool(job.get("force")), tags):
        from orberad_homebox_pack.jobs_text import classify_item

        try:
            classify_item(ctx, bid, key)
        except PackError as exc:
            ctx.log.info("the note was not sent: %s", exc.code)


def _primary_of(it: dict) -> str | None:
    photos = it.get("photos") or []
    return it.get("primary") if it.get("primary") in photos else next(iter(photos), None)


def describe_item(ctx, bid: str, key: str, pid: str | None = None, force: bool = False) -> dict:
    check_model(ctx, "vision")
    with _locked(ctx):
        b = _load_unlocked(ctx, bid)
        _check_open(b)
        it = _item_by_key(b, key)
        if pid is None:
            pid = _primary_of(it)
        if not isinstance(pid, str) or pid not in (it.get("photos") or []):
            raise bad("bad photo")
        before = copy.deepcopy(b)
        it["ai"]["status"] = "queued"
        it["ai"]["error"] = None
        _touch(ctx, b)
        try:
            ctx.vision_queue.submit({"bid": bid, "key": key, "pid": pid, "force": bool(force)})
        except PackError:
            _save(ctx, before)
            raise
        snap = view(ctx, b)
    ctx.changed(bid, b["rev"])
    return snap


def describe_all(ctx, bid: str) -> tuple[dict, int]:
    """Queue every unnamed item that has a photo: (the batch, how many)."""
    check_model(ctx, "vision")
    with _locked(ctx):
        b = _load_unlocked(ctx, bid)
        _check_open(b)
        queued = 0
        for it in b["items"]:
            pid = _primary_of(it)
            if it.get("skip") or _named(it) or pid is None:
                continue
            old_ai = copy.deepcopy(it["ai"])
            it["ai"]["status"] = "queued"
            it["ai"]["error"] = None
            try:
                job = {"bid": bid, "key": it["key"], "pid": pid, "force": False}
                ctx.vision_queue.submit(job)
            except PackError:
                it["ai"] = old_ai
                if not queued:
                    raise
                break
            queued += 1
        if queued:
            _touch(ctx, b)
        snap = view(ctx, b)
    if queued:
        ctx.changed(bid, b["rev"])
    return snap, queued
