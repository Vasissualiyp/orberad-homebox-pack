"""The batches on disk: one directory per batch, one lock for every read-check-write."""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from agentctl_core.kernel.store import ensure_dir

from actl_homebox_pack.limits import (
    BID_RE,
    KEY_RE,
    MAX_ITEMS,
    STATES,
    PackError,
    bad,
)

LOCK_WAIT_S = 5.0


@contextmanager
def _locked(ctx):
    r = ctx.root
    ensure_dir(r)
    lock_path = r / "pack.lock"
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        os.fchmod(fd, 0o600)
        deadline = time.monotonic() + LOCK_WAIT_S
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise PackError(503, "busy", "pack store busy") from None
                time.sleep(0.02)
        yield
    finally:
        os.close(fd)  # closing releases the lock


def _atomic_write(path: Path, data: bytes, mode: int = 0o600) -> None:
    path = Path(path)
    ensure_dir(path.parent)
    fd, tmp = tempfile.mkstemp(prefix="." + path.name + ".", dir=str(path.parent))
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def _bd(ctx, bid: str) -> Path:
    return ctx.root / bid


def _photo_path(ctx, bid: str, pid: str, fmt: str) -> Path:
    return _bd(ctx, bid) / f"{pid}.{fmt}"


def _thumb_path(ctx, bid: str, pid: str) -> Path:
    return _bd(ctx, bid) / f"{pid}.t.jpg"


def _save(ctx, b: dict) -> None:
    d = _bd(ctx, b["id"])
    ensure_dir(d)
    raw = json.dumps(b, ensure_ascii=False).encode("utf-8")
    _atomic_write(d / "batch.json", raw)


def _touch(ctx, b: dict) -> None:
    """Save a changed batch under its next revision."""
    b["rev"] += 1
    b["updated"] = ctx.clock.now()
    _save(ctx, b)


def _named(it: dict) -> bool:
    n = it.get("name")
    return isinstance(n, str) and bool(n.strip())


def _valid_batch(b, bid: str) -> bool:
    if not isinstance(b, dict):
        return False
    if b.get("v") != 1 or b.get("id") != bid:
        return False
    rev = b.get("rev")
    if not isinstance(rev, int) or isinstance(rev, bool):
        return False
    if b.get("state") not in STATES:
        return False
    if not isinstance(b.get("target"), dict):
        return False
    items = b.get("items")
    photos = b.get("photos")
    if not isinstance(items, list) or not items or not isinstance(photos, dict):
        return False
    keys = set()
    for it in items:
        if not isinstance(it, dict):
            return False
        k = it.get("key")
        if not isinstance(k, str) or not KEY_RE.match(k) or k in keys:
            return False
        keys.add(k)
        ph = it.get("photos")
        if not isinstance(ph, list) or any(p not in photos for p in ph):
            return False
        if it.get("primary") is not None and it.get("primary") not in ph:
            return False
    return b.get("cur") in keys


def writer_lock(ctx, bid: str):
    """The flock that a write holds while it runs. Taken before the state becomes "writing";
    closing the file releases it, as does the end of the process."""
    d = _bd(ctx, bid)
    ensure_dir(d)
    handle = open(d / "writer.lock", "ab")  # noqa: SIM115 - handed to the writing thread
    try:
        os.fchmod(handle.fileno(), 0o600)
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        raise PackError(409, "writing", "batch is being written") from None
    return handle


def _writer_gone(ctx, b: dict) -> bool:
    """A batch left in "writing" by a write that no longer runs (the server restarted): True."""
    try:
        writer_lock(ctx, b["id"]).close()
    except PackError:
        return False
    return True


def _recover_unlocked(ctx, b: dict) -> dict:
    """Under the lock: an interrupted write becomes "partial" (Retry continues it; nothing is
    created twice)."""
    if b.get("state") != "writing" or not _writer_gone(ctx, b):
        return b
    for it in b["items"]:
        if not it.get("skip") and it.get("status") not in ("written", "unsure"):
            it["status"] = "error"
            it["error"] = "interrupted: press Retry"
    b["state"] = "partial"
    _touch(ctx, b)
    return b


def _load_unlocked(ctx, bid: str) -> dict:
    if not isinstance(bid, str) or not BID_RE.match(bid):
        raise bad("bad id")
    p = _bd(ctx, bid) / "batch.json"
    if not p.is_file():
        raise PackError(404, "not_found", "no such batch")
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise PackError(409, "damaged", "damaged batch") from None
    if not _valid_batch(data, bid):
        raise PackError(409, "damaged", "damaged batch")
    return _recover_unlocked(ctx, data)


def load(ctx, bid: str) -> dict:
    with _locked(ctx):
        return _load_unlocked(ctx, bid)


def batch_ids(ctx) -> list:
    r = ctx.root
    if not r.exists():
        return []
    return [e.name for e in r.iterdir() if e.is_dir() and BID_RE.match(e.name)]


def _check_open(b: dict) -> None:
    st = b.get("state")
    if st == "writing":
        raise PackError(409, "writing", "batch is being written")
    if st != "open":
        raise PackError(409, "closed", "batch is closed")


def _check_commit_state(b: dict) -> None:
    st = b.get("state")
    if st == "writing":
        raise PackError(409, "writing", "batch is being written")
    if st not in ("open", "partial"):
        raise PackError(409, "closed", "batch is closed")


def _finish_partial(b: dict) -> None:
    """A half-written batch is done once every item that is not skipped is written."""
    left = [it for it in b["items"] if not it.get("skip")]
    if b["state"] == "partial" and left and all(it.get("status") == "written" for it in left):
        b["state"] = "done"


def _find_item(b: dict, key):
    if not isinstance(key, str):
        return None
    for it in b.get("items", []):
        if it.get("key") == key:
            return it
    return None


def _find_item_index(b: dict, key):
    for i, it in enumerate(b.get("items", [])):
        if it.get("key") == key:
            return i
    return None


def _item_by_key(b: dict, key) -> dict:
    if not isinstance(key, str) or not KEY_RE.match(key):
        raise bad("bad key")
    it = _find_item(b, key)
    if it is None:
        raise bad("bad key")
    return it


def _next_key(b: dict) -> str:
    mx = 0
    for it in b.get("items", []):
        k = it.get("key", "")
        if isinstance(k, str) and k.startswith("i") and k[1:].isdigit():
            mx = max(mx, int(k[1:]))
    n = mx + 1
    if n > 999:
        raise PackError(409, "full", f"too many items ({MAX_ITEMS})")
    return f"i{n}"


def _new_item(key: str) -> dict:
    return {
        "key": key,
        "name": "",
        "description": "",
        "quantity": 1,
        "tags": [],
        "new_tags": [],
        "photos": [],
        "primary": None,
        "skip": False,
        "ai": {
            "status": "idle",
            "error": None,
            "prev": {},
            "suggested_tags": [],
            "ai_new": [],
            "model": None,
        },
        "status": "pending",
        "error": None,
        "hb_id": None,
        "written_photos": [],
        "intent": None,
        "photo_intent": None,
    }


def _fix_primary(it: dict) -> None:
    ph = it.get("photos") or []
    if not ph:
        it["primary"] = None
    elif it.get("primary") not in ph:
        it["primary"] = ph[0]


def _unlink_photo(ctx, bid: str, pid: str, thumb: bool = True) -> None:
    paths = [_photo_path(ctx, bid, pid, ext) for ext in ("jpg", "png")]
    if thumb:
        paths.append(_thumb_path(ctx, bid, pid))
    for path in paths:
        with contextlib.suppress(OSError):
            path.unlink()


def _store_bytes_unlocked(ctx) -> int:
    r = ctx.root
    if not r.exists():
        return 0
    total = 0
    for base, _dirs, files in os.walk(r):
        for fn in files:
            with contextlib.suppress(OSError):
                total += os.path.getsize(os.path.join(base, fn))
    return total
