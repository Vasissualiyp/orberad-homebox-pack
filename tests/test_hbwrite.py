"""What is sent to Homebox, against the fake Homebox only."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from orberad.kernel.errors import OrberadError

import drawn
from fake_homebox import ITEM, LOC, TAG
from orberad_homebox_pack import hbwrite
from orberad_homebox_pack.hbwrite import Writer
from orberad_homebox_pack.limits import (
    DESC_MAX,
    NAME_MAX,
    PHOTO_MAX,
    QTY_MAX,
    TAGS_PER_ITEM,
    PackError,
)
from world import uid

LOFT = LOC["Crate Seven"]


def test_create_item_body_exact_and_parent(ctx, hb):
    writer = Writer(ctx)
    iid = writer.create_item("  Steel clip  ", "a small one", 2, LOFT, [TAG["felt"], TAG["cables"]])
    assert iid == hb.created[0]
    assert hb.bodies[0] == {
        "name": "Steel clip",
        "description": "a small one",
        "quantity": 2,
        "locationId": LOFT,
        "tagIds": [TAG["felt"], TAG["cables"]],
    }
    child = writer.create_item("Adapter", "", 1, LOFT, [], parent_id=ITEM["Paper shredder"])
    assert child != iid
    assert hb.bodies[1] == {
        "name": "Adapter",
        "description": "",
        "quantity": 1,
        "locationId": LOFT,
        "tagIds": [],
        "parentId": ITEM["Paper shredder"],
    }


def test_create_item_validation_no_request(ctx, hb):
    writer = Writer(ctx)
    good = {"name": "Clip", "description": "", "quantity": 1, "location_id": LOFT, "tag_ids": []}
    wrong_id = LOFT[:-2] + "zz"
    for patch in (
        {"name": ""},
        {"name": "   "},
        {"name": "o" * (NAME_MAX + 1)},
        {"name": None},
        {"description": None},
        {"description": "d" * (DESC_MAX + 1)},
        {"quantity": 0},
        {"quantity": -4},
        {"quantity": QTY_MAX + 1},
        {"quantity": True},
        {"quantity": 2.0},
        {"quantity": "3"},
        {"location_id": "bad"},
        {"location_id": None},
        {"location_id": wrong_id},
        {"parent_id": "bad"},
        {"parent_id": wrong_id},
        {"tag_ids": "bad"},
        {"tag_ids": ["bad"]},
        {"tag_ids": [TAG["felt"]] * (TAGS_PER_ITEM + 1)},
    ):
        with pytest.raises(PackError) as ei:
            writer.create_item(**{**good, **patch})
        assert ei.value.status == 400 and str(ei.value) == "bad item", patch
    assert hb.gets == [] and hb.writes == []
    edge = {
        **good,
        "name": "n" * NAME_MAX,
        "description": "d" * DESC_MAX,
        "quantity": QTY_MAX,
        "tag_ids": [TAG["felt"]] * TAGS_PER_ITEM,
    }
    assert writer.create_item(**edge)
    assert len(hb.created) == 1


def test_upload_photo_multipart_fields_and_checks(ctx, hb):
    writer = Writer(ctx)
    iid = writer.create_item("Glove", "", 1, LOFT, [])
    data = drawn.jpeg(112, 72)
    writer.upload_photo(iid, data, "Left side.JPEG", True)
    assert hb.attachments == [(iid, "Left_side.jpg", len(data), True, "photo")]
    assert hb.files == [data]
    picture = drawn.png()
    writer.upload_photo(iid, picture, "../../somewhere/else", False)
    assert hb.attachments[1] == (iid, "else.png", len(picture), False, "photo")
    writer.upload_photo(iid, picture, "", True)
    assert hb.attachments[2][1] == "photo.png" and hb.attachments[2][3] is True

    before = (len(hb.gets), len(hb.writes))
    for data_bad, status, text in (
        (b"plain words", 400, "bad image"),
        (b"", 400, "bad image"),
        (b"\x89PNG\r\n\x1a\n" + b"\x00" * 5, 400, "bad image"),
        (drawn.jpeg() + b"\x00" * PHOTO_MAX, 413, "photo too large"),
    ):
        with pytest.raises(PackError) as ei:
            writer.upload_photo(iid, data_bad, "clip.jpg", False)
        assert ei.value.status == status and str(ei.value) == text
    with pytest.raises(PackError) as ei:
        writer.upload_photo("bad", picture, "clip.png", False)
    assert ei.value.status == 400 and str(ei.value) == "bad id"
    assert (len(hb.gets), len(hb.writes)) == before


def test_multipart_encoding():
    body, ctype = hbwrite._multipart(
        [("type", "photo"), ("name", "clip.jpg")], ("clip.jpg", b"image data", "image/jpeg")
    )
    m = re.fullmatch(r"multipart/form-data; boundary=(homeboxpack[0-9a-f]{24})", ctype)
    assert m
    b = m.group(1).encode()
    assert body.startswith(b"--" + b + b"\r\n")
    assert b'Content-Disposition: form-data; name="type"\r\n\r\nphoto\r\n' in body
    assert b'name="file"; filename="clip.jpg"' in body
    assert b"Content-Type: image/jpeg\r\n\r\nimage data\r\n" in body
    assert body.endswith(b"--" + b + b"--\r\n")


def test_create_tag_reuses_casefold_or_posts(ctx, hb):
    writer = Writer(ctx)
    assert [t["name"] for t in writer.list_tags(force=True)] == ["cables", "felt", "desk light"]
    assert writer.create_tag("  FELT  ") == {"id": TAG["felt"], "name": "felt"}
    assert hb.tags_created == [] and hb.writes == []
    created = writer.create_tag("supplies")
    assert created == {"id": created["id"], "name": "supplies"}
    assert hb.tags_created == [created]
    assert writer.create_tag("SUPPLIES") == created and len(hb.tags_created) == 1
    assert [t["name"] for t in writer.list_tags(force=True)][-1] == "supplies"
    for wrong in ("", "   ", "w" * 41, "fe\x00lt", "stage\nlight", None, 7):
        with pytest.raises(PackError) as ei:
            writer.create_tag(wrong)
        assert ei.value.status == 400 and str(ei.value) == "bad tag"
    assert len(hb.tags_created) == 1


def test_delete_item(ctx, hb):
    writer = Writer(ctx)
    iid = writer.create_item("Handbell", "", 1, LOFT, [])
    assert writer.delete_item(iid) is None
    assert iid not in hb.items and hb.deleted == [iid]
    with pytest.raises(OrberadError) as ei:
        writer.delete_item(iid)
    assert hbwrite.upstream_status(ei.value) == 404 and hbwrite.refused(ei.value)
    for wrong in ("bad", None, iid[:-2] + "zz"):
        with pytest.raises(PackError) as ei:
            writer.delete_item(wrong)
        assert ei.value.status == 400 and str(ei.value) == "bad id"


def test_two_lost_connections_in_a_row_give_up_and_forget(ctx, hb):
    writer = Writer(ctx)
    hb.fail_next("POST", "/items", "cut_before")
    with pytest.raises(OrberadError) as ei:
        writer.create_item("Clip", "", 1, LOFT, [])
    assert str(ei.value) == "homebox unreachable" and not hbwrite.refused(ei.value)
    assert writer.failures == 1 and not writer.gave_up and ctx.homebox.forgotten == 1
    assert writer.list_tags(force=True)
    assert writer.failures == 1  # a read in between changes nothing
    writer.create_item("Reel", "", 1, LOFT, [])
    assert writer.failures == 0  # a write that worked starts the count again
    hb.fail_next("POST", "/items", "cut_after")
    hb.fail_next("GET", "/tags", "500")
    with pytest.raises(OrberadError):
        writer.create_item("Second clip", "", 1, LOFT, [])
    with pytest.raises(OrberadError):
        writer.list_tags(force=True)
    assert writer.gave_up
    assert [i["name"] for i in hb.items.values() if "clip" in i["name"]] == ["Second clip"]


def test_a_refusal_is_not_a_lost_connection(ctx, hb):
    writer = Writer(ctx)
    hb.fail_next("POST", "/items", "400")
    with pytest.raises(OrberadError) as ei:
        writer.create_item("Clip", "", 1, LOFT, [])
    assert hbwrite.refused(ei.value) and writer.failures == 0
    assert str(ei.value) == "homebox answered 400"


def test_container_and_item_state(ctx, hb):
    writer = Writer(ctx)
    assert writer.container("location", LOFT) == {
        "location_id": LOFT,
        "parent_id": None,
        "name": "Crate Seven",
    }
    assert writer.container("item", ITEM["Network switch"]) == {
        "location_id": LOC["Supply shelf"],
        "parent_id": ITEM["Network switch"],
        "name": "Network switch",
    }
    unknown = uid("an empty peg")
    for kind in ("location", "item"):
        with pytest.raises(PackError) as ei:
            writer.container(kind, unknown)
        assert ei.value.status == 404 and str(ei.value) == "container not found"
    for kind, hid in (("thing", LOFT), ("location", "bad"), ("item", None)):
        with pytest.raises(PackError) as ei:
            writer.container(kind, hid)
        assert ei.value.status == 400 and str(ei.value) == "bad id"

    state = writer.item_state(ITEM["Paper shredder"])
    assert state["name"] == "Paper shredder" and state["updatedAt"].startswith("2030-03-04T")
    assert writer.item_state(unknown) is None
    with pytest.raises(PackError) as ei:
        writer.item_state("bad")
    assert ei.value.status == 400 and str(ei.value) == "bad id"

    iid = writer.create_item("New reel", "", 1, LOFT, [])
    before = writer.item_state(iid)
    assert before["id"] == iid and before["name"] == "New reel"
    asked = hb.gets.count(f"/items/{iid}")
    writer.item_state(iid)
    assert hb.gets.count(f"/items/{iid}") == asked + 1
    assert writer.attachments(iid) == ([], hb.items[iid]["updatedAt"])
    writer.upload_photo(iid, drawn.png(), "p.png", True)
    assert writer.item_state(iid)["updatedAt"] != before["updatedAt"]
    assert len(writer.attachments(iid)[0]) == 1
    assert writer.item_text(iid) == ("", 1)


def test_same_name_pages_and_has_content(ctx, hb, monkeypatch):
    writer = Writer(ctx)
    cont = writer.container("location", LOFT)
    assert writer.same_name(cont, "Reel") == []
    one, two = hb.add("Reel"), hb.add("Reel")
    hb.add("Reelholder")
    hb.add("Reel", place="Supply shelf")
    monkeypatch.setattr(hbwrite, "PAGE_SIZE", 2)
    assert sorted(writer.same_name(cont, "Reel")) == sorted([one, two])
    assert "q=" not in "".join(hb.gets)
    monkeypatch.setattr(hbwrite, "PAGES_MAX", 1)
    assert writer.same_name(cont, "Reel") is None
    assert writer.has_content(one) is False
    hb.add("Skin", parent=one)
    assert writer.has_content(one) is True


def test_list_tags_cache_ttl(ctx, hb):
    writer = Writer(ctx)
    tags = writer.list_tags()
    assert len(tags) == 3 and hb.gets.count("/tags") == 1
    tags[0]["name"] = "changed"
    assert writer.list_tags()[0]["name"] == "cables"
    ctx.clock.advance(hbwrite.TAGS_TTL - 1)
    writer.list_tags()
    assert hb.gets.count("/tags") == 1
    ctx.clock.advance(2)
    writer.list_tags()
    assert hb.gets.count("/tags") == 2
    writer.list_tags(force=True)
    assert hb.gets.count("/tags") == 3


def test_the_package_never_changes_an_existing_item():
    package = Path(hbwrite.__file__).parent
    for path in package.rglob("*.py"):
        assert not re.search(r"\b(PUT|PATCH)\b", path.read_text()), path.name


def test_the_real_homebox_client_is_enough(ctx, fake, homebox_tree, tmp_path):
    """The same calls through `homebox.client` of the plugin homebox."""
    from orberad_homebox.client import HomeboxClient

    token = fake.write_token(tmp_path / "token")
    ctx.homebox = HomeboxClient(
        settings={"url": fake.url, "token_file": str(token)},
        cache_dir=tmp_path / "cache",
        log=ctx.log,
    )
    writer = Writer(ctx)
    iid = writer.create_item("Steel clip", "", 1, LOFT, [TAG["felt"]])
    writer.upload_photo(iid, drawn.jpeg(), "one.jpg", True)
    assert writer.item_state(iid)["name"] == "Steel clip"
    assert writer.same_name(writer.container("location", LOFT), "Steel clip") == [iid]
    fake.fail_next("POST", "/items", "400")
    with pytest.raises(OrberadError) as ei:
        writer.create_item("Other clip", "", 1, LOFT, [])
    assert hbwrite.refused(ei.value)
    writer.delete_item(iid)
    assert writer.item_state(iid) is None
