"""The notes' side of the model work: fill an item from what was said about it."""

from __future__ import annotations

from orberad_homebox_pack import models, ownwords
from orberad_homebox_pack.batches import view
from orberad_homebox_pack.jobs import LIMITS, _at_rest, _tag_list, check_model, take_slot
from orberad_homebox_pack.limits import PackError, bad
from orberad_homebox_pack.merge import _item_ramble, _item_vision, _quick_cls, apply_classify
from orberad_homebox_pack.store import (
    _check_open,
    _find_item,
    _find_item_index,
    _item_by_key,
    _load_unlocked,
    _locked,
    _save,
    _touch,
)


def _with_note(b: dict, key: str) -> dict:
    it = _item_by_key(b, key)
    if not _item_ramble(it).strip() and _item_vision(it) is None:
        raise bad("nothing to classify")
    return it


def fill_words(ctx, bid: str, key: str) -> dict:
    """ "Use my words": the fields from the note itself. Nothing is sent to a model."""
    tags = _tag_list(ctx)
    with _locked(ctx):
        b = _load_unlocked(ctx, bid)
        _check_open(b)
        it = _with_note(b, key)
        res = ownwords.fallback(_item_ramble(it))
        out = apply_classify(it, res, tags, ctx.clock.now())
        out["cls"]["status"] = "off"
        out["cls"]["error"] = None
        b["items"][_find_item_index(b, key)] = out
        _touch(ctx, b)
        snap = view(ctx, b)
    ctx.changed(bid, b["rev"])
    return snap


def classify_item(ctx, bid: str, key: str) -> dict:
    check_model(ctx, "text")
    with _locked(ctx):
        b = _load_unlocked(ctx, bid)
        _check_open(b)
        it = _with_note(b, key)
        old_cls = it.get("cls")
        cls = _quick_cls(it)
        previous = (cls["status"], cls["error"])
        cls["status"] = "queued"
        cls["error"] = None
        _touch(ctx, b)
        try:
            ctx.text_queue.submit({"bid": bid, "key": key})
        except PackError:
            if old_cls is None:
                it.pop("cls", None)
            else:
                cls["status"], cls["error"] = previous
            _save(ctx, b)
            raise
        snap = view(ctx, b)
    ctx.changed(bid, b["rev"])
    return snap


def _start_classify(ctx, bid: str, key: str) -> tuple | None:
    """(note, place path, what the photo showed, the fields so far), with the item "thinking"."""
    with _locked(ctx):
        try:
            b = _load_unlocked(ctx, bid)
        except PackError:
            return None
        it = _find_item(b, key)
        if b.get("state") != "open" or it is None:
            return None
        ramble, vision = _item_ramble(it), _item_vision(it)
        if not ramble.strip() and vision is None:
            return _at_rest(ctx, b, _quick_cls(it))
        target = b.get("target") if isinstance(b.get("target"), dict) else {}
        tpath = target.get("path") if isinstance(target.get("path"), list) else []
        path = [str(x) for x in tpath]
        if path[-1:] != [target.get("name")]:
            path.append(str(target.get("name") or ""))
        current = {
            "name": it.get("name") if isinstance(it.get("name"), str) else "",
            "description": it.get("description") if isinstance(it.get("description"), str) else "",
        }
        cls = _quick_cls(it)
        cls["status"] = "thinking"
        cls["error"] = None
        _touch(ctx, b)
    ctx.changed(bid, b["rev"])
    return ramble, path, vision, current


def _keep_classify(ctx, bid, key, ramble: str, res: dict | None, error: str, tags: list) -> None:
    with _locked(ctx):
        try:
            b = _load_unlocked(ctx, bid)
        except PackError:
            return
        it = _find_item(b, key)
        if b.get("state") != "open" or it is None:
            return
        cls = _quick_cls(it)
        if _item_ramble(it) != ramble:  # the note changed meanwhile: drop the answer
            if cls["status"] != "thinking":
                return
            cls["status"] = "idle"
        elif res is None:
            cls["status"], cls["error"] = "failed", error
        else:
            out = apply_classify(it, res, tags, ctx.clock.now())
            out["cls"]["status"] = "ok"
            out["cls"]["error"] = None
            b["items"][_find_item_index(b, key)] = out
        _touch(ctx, b)
    ctx.changed(bid, b["rev"])


def _classify_job(ctx, job: dict) -> None:
    bid, key = job.get("bid"), job.get("key")
    if ctx.models.text is None:
        return
    started = _start_classify(ctx, bid, key)
    if started is None:
        return
    ramble, path, vision, current = started
    tags = _tag_list(ctx)
    tag_names = [t.get("name") for t in tags if isinstance(t.get("name"), str)]
    res, error = None, ""
    if not take_slot(ctx, "text"):
        error = LIMITS["text"][2]
    else:
        try:
            res = models.classify(ctx, ramble, path, tag_names, photo_hint=vision, current=current)
        except models.ModelError as exc:
            error = str(exc)
        except Exception as exc:
            # only fixed texts reach the item: another exception's text could carry data
            ctx.log.warning("classify failed: %s", type(exc).__name__)
            error = "the model server cannot be reached"
    _keep_classify(ctx, bid, key, ramble, res, error, tags)
