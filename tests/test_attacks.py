"""Attacks from inside the process and on the files: no other way to write, clean pictures,
private files, and model servers that cannot send data elsewhere."""

from __future__ import annotations

import argparse
import base64
import contextlib
import io
import logging
import os
import stat
import types
import zlib
from pathlib import Path

import pytest

import drawn
from fake_homebox import LOC
from orberad_homebox_pack import config, jobs, models, photos, store, undo, writing
from orberad_homebox_pack.cli import Command
from orberad_homebox_pack.limits import PackError
from orberad_homebox_pack.service import PackClient
from world import add_photo, make_batch, named_batch, write

SECRETS = (b"Exif", drawn.GPS_MARK, b"xmpmeta", b"a private comment", b"trailing-bytes")


def test_a4_no_command_and_no_method_writes(ctx, hb, monkeypatch, capsys):
    bid = named_batch(ctx, "Tin reel")
    write(ctx, bid)
    other = named_batch(ctx, "Paper clips", place="Crate Eight")
    writes = list(hb.writes)

    def never(*args, **kwargs):
        raise AssertionError("a write was reached")

    monkeypatch.setattr(writing, "commit", never)
    monkeypatch.setattr(writing, "_run_commit", never)
    monkeypatch.setattr(undo, "undo", never)
    for name in [n for n in os.environ if n.startswith(("CLAUDE", "CODEX", "ORBERAD_AGENT"))]:
        monkeypatch.delenv(name)  # to anything that asks, this is now a person
    client = PackClient(ctx)
    booted = types.SimpleNamespace(
        services=types.SimpleNamespace(require=lambda name, spec="": client)
    )
    for argv in (["ls"], ["show", other], ["ledger"], ["plan", other], ["undo-plan", bid],
                 ["models"], ["gc"]):  # fmt: skip
        parser = argparse.ArgumentParser()
        Command.configure(parser)
        args = parser.parse_args(argv)
        args.json, args.booted = False, booted
        assert Command().run(args, io.StringIO()) == 0, argv
    rev = client.batch(other)["rev"]
    calls = (
        client.state,
        client.batches,
        client.live,
        lambda: client.batch(other),
        lambda: client.new_batch("location", LOC["Supply shelf"]),
        lambda: client.op(other, {"op": "item-new"}, rev),
        lambda: client.add_photo(other, drawn.jpeg()),
        client.tags,
        lambda: client.plan(other),
        lambda: client.undo_plan(bid),
        client.ledger,
    )
    for call in calls:
        call()
    with pytest.raises(PackError):
        client.photo(other, "p00000000")
    assert hb.writes == writes


def test_a4_no_tool_for_agents():
    from orberad_homebox_pack import Plugin

    points: list = []
    api = types.SimpleNamespace(
        paths=types.SimpleNamespace(plugin_state_dir=Path("/nowhere")),
        clock=None,
        log=logging.getLogger("x"),
        store=None,
        bus=None,
        settings={},
        services=types.SimpleNamespace(provide=lambda *a, **k: None),
        on_ready=lambda fn: None,
        points=types.SimpleNamespace(contribute=lambda point, item: points.append(point)),
    )
    Plugin().register(api)
    assert "core.routes" in points and "core.mcp_tools" not in points


def marked_jpeg() -> bytes:
    plain = drawn.with_exif(drawn.jpeg(96, 96), gps=True)
    xmp = drawn.segment(0xE1, b"http://ns.adobe.com/xap/1.0/\x00<x:xmpmeta/>")
    comment = drawn.segment(0xFE, b"a private comment")
    return plain[:2] + xmp + comment + plain[2:] + b"trailing-bytes"


def marked_png() -> bytes:
    png = drawn.png(96, 96)
    text = drawn.text_chunk(b"a private comment " + drawn.GPS_MARK)
    return png[:33] + text + png[33:] + b"trailing-bytes"


def test_a6_nothing_but_the_picture_leaves(ctx, brains):
    bid = named_batch(ctx, "Tin reel")
    for data in (marked_jpeg(), marked_png()):
        assert any(mark in data for mark in SECRETS)
        photos.add_photo(ctx, bid, data, marked_jpeg()[:60_000], "i1", "file")
    for pid in list(store.load(ctx, bid)["photos"]):
        jobs.describe_item(ctx, bid, "i1", pid, True)
        brains.run()
    write(ctx, bid)
    stored = [p.read_bytes() for p in ctx.root.rglob("*") if p.suffix in (".jpg", ".png")]
    sent = [base64.b64decode(p) for p in brains.vision.pictures]
    assert len(stored) >= 3 and len(sent) == 3 and len(brains.hb.files) == 3
    for data in [*stored, *sent, *brains.hb.files]:
        assert not [mark for mark in SECRETS if mark in data]


def test_a6_broken_and_huge_headers_and_odd_ids(ctx):
    bid = make_batch(ctx)
    huge = bytearray(drawn.png(96, 96))
    huge[16:24] = (60_000).to_bytes(4, "big") * 2
    huge[29:33] = zlib.crc32(bytes(huge[12:29])).to_bytes(4, "big")
    for data in (bytes(huge), b"\xff\xd8\xff", drawn.jpeg()[:40], b"GIF89a" + bytes(100), b""):
        with pytest.raises(PackError) as ei:
            photos.add_photo(ctx, bid, data, None, None, "file")
        assert ei.value.status == 400
    for wrong in ("../x", "pk-0000000a/..", "", "pk-0000000a\n"):
        with pytest.raises(PackError):
            add_photo(ctx, wrong)
        with pytest.raises(PackError):
            photos.photo_bytes(ctx, bid, wrong)


def test_a6_files_are_private_whatever_the_umask(ctx, hb):
    before = os.umask(0)
    try:
        bid = named_batch(ctx, "Tin reel")
        write(ctx, bid)
    finally:
        os.umask(before)
    for path in [ctx.root, *ctx.root.rglob("*")]:
        mode = stat.S_IMODE(path.stat().st_mode)
        assert mode == (0o700 if path.is_dir() else 0o600), (path.name, oct(mode))


def section(vision, **more) -> dict:
    return {"vision_provider": "custom", "vision_url": vision.base, "vision_model": "seer", **more}


def test_a8_a_redirect_gets_nothing(ctx, vision, text, tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    key = tmp_path / "key"
    key.write_text("k-very-secret")
    key.chmod(0o600)
    ctx.models = config.load(section(vision, vision_key_file=str(key)))
    vision.redirect_to = text.url + "/api/chat"
    with pytest.raises(models.ModelError) as ei:
        models.describe(ctx, drawn.jpeg(), "jpg", [])
    assert ei.value.code == "bad_answer" and text.requests == []
    assert vision.headers[0]["authorization"] == "Bearer k-very-secret"
    vision.redirect_to, vision.status = "", 401
    with pytest.raises(models.ModelError) as ei:
        models.describe(ctx, drawn.jpeg(), "jpg", [])
    for shown in (caplog.text, str(ei.value), repr(ei.value), repr(ctx.models)):
        assert "k-very-secret" not in shown


def test_a8_a_dead_local_server_never_falls_back(ctx, vision, text):
    loaded = config.load(
        {
            **section(vision),
            "text_provider": "ollama",
            "text_url": text.url,
            "text_model": "scribe",
        }
    )
    ctx.models = loaded
    vision.close()
    with contextlib.suppress(models.ModelError):
        models.describe(ctx, drawn.jpeg(), "jpg", [])
    assert text.requests == []


def test_a8_no_model_means_no_connection_but_homebox(ctx, hb, monkeypatch):
    import socket

    reached = []
    connect = socket.socket.connect

    def watch(self, address):
        reached.append(address[1])
        return connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", watch)
    bid = named_batch(ctx, "Tin reel")
    write(ctx, bid)
    port = int(hb.url.rsplit(":", 1)[1])
    assert reached and set(reached) == {port}
