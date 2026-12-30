"""Taking photos in: what is kept, what is refused, and what a picture header says."""

from __future__ import annotations

import hashlib

import pytest

import drawn
from orberad_homebox_pack import photos, pictures, store
from orberad_homebox_pack.limits import PID_RE, THUMB_MAX, PackError
from world import add_photo, make_batch


def test_add_photo_header_thumb_and_bytes(ctx):
    bid = make_batch(ctx)
    img = drawn.jpeg(90, 132)
    thumb = drawn.jpeg(72, 66)
    b, pid = photos.add_photo(ctx, bid, img, thumb, None, "phone")
    assert PID_RE.match(pid)
    meta = b["photos"][pid]
    stored = pictures.strip(img)
    assert meta["w"] == 90 and meta["h"] == 132 and meta["bytes"] == len(stored)
    assert meta["fmt"] == "jpg" and meta["src"] == "phone" and meta["thumb"] is True
    assert meta["sha256"] == hashlib.sha256(stored).hexdigest()
    it = b["items"][0]
    assert it["photos"] == [pid] and it["primary"] == pid
    data, fmt = photos.photo_bytes(ctx, bid, pid)
    assert data == stored and fmt == "jpg"
    tdata, tfmt = photos.photo_bytes(ctx, bid, pid, thumb=True)
    assert tdata == pictures.strip(thumb) and tfmt == "jpg"

    p2 = drawn.png(68, 76)
    b, pid2 = photos.add_photo(ctx, bid, p2, b"plain words", None, "file")
    meta2 = b["photos"][pid2]
    assert meta2["fmt"] == "png" and meta2["w"] == 68 and meta2["h"] == 76
    assert meta2["thumb"] is False
    assert b["items"][0]["primary"] == pid  # the second does not take the mark
    data2, fmt2 = photos.photo_bytes(ctx, bid, pid2)
    assert data2 == p2 and fmt2 == "png"
    data2b, fmt2b = photos.photo_bytes(ctx, bid, pid2, thumb=True)
    assert data2b == p2 and fmt2b == "png"  # without a small one the photo itself is served

    # an unusable small picture costs nothing but itself: wrong kind, size or content
    for bad_thumb in (
        drawn.png(70, 70),
        drawn.jpeg(96, 96) + b"\x00" * THUMB_MAX,
        drawn.jpeg(388, 96),
        b"a torn ticket",
        None,
    ):
        b, p = photos.add_photo(ctx, bid, drawn.jpeg(), bad_thumb, "new", "headset")
        assert b["photos"][p]["thumb"] is False

    with pytest.raises(PackError) as ei:
        photos.add_photo(ctx, bid, b"a torn ticket", None, None, "file")
    assert ei.value.status == 400 and str(ei.value) == "bad image"
    for w, h in ((2, 96), (96, 63), (4097, 96), (96, 4321)):
        with pytest.raises(PackError) as ei:
            photos.add_photo(ctx, bid, drawn.jpeg(w, h), None, None, "file")
        assert ei.value.status == 400 and str(ei.value) == "bad image"
    with pytest.raises(PackError) as ei:
        photos.add_photo(ctx, bid, drawn.jpeg(), None, None, "ftp")
    assert ei.value.status == 400
    with pytest.raises(PackError) as ei:
        photos.photo_bytes(ctx, bid, "p0000beef")
    assert ei.value.status == 404
    with pytest.raises(PackError) as ei:
        photos.photo_bytes(ctx, "../stage", "p0000beef")
    assert ei.value.status == 400


def test_add_photo_caps_and_store_max(ctx, monkeypatch):
    bid = make_batch(ctx)
    base = drawn.jpeg()
    for _ in range(6):
        add_photo(ctx, bid)
    with pytest.raises(PackError) as ei:
        photos.add_photo(ctx, bid, base, None, None, "phone")
    assert ei.value.status == 409 and str(ei.value) == "item is full (6 photos)"

    bid2 = make_batch(ctx)
    monkeypatch.setattr(photos, "MAX_PHOTOS", 2)
    add_photo(ctx, bid2)
    add_photo(ctx, bid2, item="new")
    with pytest.raises(PackError) as ei:
        photos.add_photo(ctx, bid2, base, None, None, "phone")
    assert ei.value.status == 409 and str(ei.value) == "batch is full (2 photos)"
    monkeypatch.setattr(photos, "MAX_PHOTOS", 60)

    bid3 = make_batch(ctx)
    monkeypatch.setattr(photos, "MAX_ITEMS", 2)
    add_photo(ctx, bid3, item="new")
    with pytest.raises(PackError) as ei:
        photos.add_photo(ctx, bid3, base, None, "new", "phone")
    assert ei.value.status == 409 and str(ei.value) == "too many items (2)"


def test_store_and_photo_size_limits(ctx, monkeypatch):
    bid = make_batch(ctx)
    monkeypatch.setattr(photos, "STORE_MAX", store._store_bytes_unlocked(ctx))
    with pytest.raises(PackError) as ei:
        photos.add_photo(ctx, bid, drawn.jpeg(), None, None, "phone")
    assert ei.value.status == 507 and str(ei.value) == "pack storage full"
    monkeypatch.setattr(photos, "STORE_MAX", 500 * 1024 * 1024)
    monkeypatch.setattr(photos, "PHOTO_MAX", 100)
    with pytest.raises(PackError) as ei:
        photos.add_photo(ctx, bid, drawn.jpeg(), None, None, "phone")
    assert ei.value.status == 413 and str(ei.value) == "photo too large"


def test_store_files_0600_dirs_0700(ctx):
    old = __import__("os").umask(0)
    try:
        bid = make_batch(ctx)
        add_photo(ctx, bid)
    finally:
        __import__("os").umask(old)
    r = ctx.root
    assert (r.stat().st_mode & 0o777) == 0o700
    assert ((r / bid).stat().st_mode & 0o777) == 0o700
    files = [p for p in r.rglob("*") if p.is_file()]
    assert files
    for p in files:
        assert (p.stat().st_mode & 0o777) == 0o600, p


def test_a_photo_publishes_an_event_without_names(ctx):
    seen = []
    ctx.bus = type("Bus", (), {"publish": staticmethod(seen.append)})()
    bid = make_batch(ctx)
    add_photo(ctx, bid)
    assert [(e.name, e.data["id"]) for e in seen] == [("homebox-pack.changed", bid)]
    assert set(seen[0].data) == {"id", "rev"}
