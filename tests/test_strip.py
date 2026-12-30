"""Metadata is taken out of every picture, and what does not parse is refused."""

from __future__ import annotations

import struct

import pytest

import drawn
from orberad_homebox_pack import pictures
from orberad_homebox_pack.limits import PackError


def test_a_jpeg_keeps_its_picture_and_loses_everything_else():
    plain = drawn.jpeg(96, 80, shade=40)
    comment = b"\xff\xfe" + struct.pack(">H", 2 + 9) + b"a secret!"
    xmp = b"\xff\xe1" + struct.pack(">H", 2 + 24) + b"http://ns.adobe.com/xap/"
    dirty = drawn.with_exif(plain)
    dirty = dirty[:2] + xmp + comment + dirty[2:] + b"TRAILING-WORDS"
    clean = pictures.strip(dirty)
    assert clean == pictures.strip(plain)
    for mark in (drawn.GPS_MARK, b"Exif", b"adobe", b"a secret!", b"TRAILING-WORDS"):
        assert mark not in clean
    assert pictures.image_info(clean) == (96, 80, "jpg")
    assert clean.startswith(b"\xff\xd8\xff\xe0") and clean.endswith(b"\xff\xd9")
    assert pictures.strip(clean) == clean


def test_the_adobe_colour_segment_stays_and_only_that():
    adobe = b"\xff\xee" + struct.pack(">H", 14) + b"Adobe\x00\x64\x00\x00\x00\x00\x00"
    other = b"\xff\xee" + struct.pack(">H", 2 + 5) + b"other"
    plain = drawn.jpeg()
    out = pictures.strip(plain[:2] + adobe + other + plain[2:])
    assert adobe in out and b"other" not in out


def test_a_png_keeps_its_picture_and_loses_text():
    clean = drawn.png(70, 70)
    dirty = drawn.png(70, 70, extra=drawn.text_chunk(b"where it was taken")) + b"behind the end"
    assert pictures.strip(dirty) == clean
    assert pictures.image_info(pictures.strip(dirty)) == (70, 70, "png")


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"junk",
        b"\xff\xd8",
        b"\xff\xd8\xff\xd9",
        drawn.jpeg()[:-2],  # no end
        drawn.jpeg()[:40],
        b"\xff\xd8\xff\xdb\xff\xff" + b"\x00" * 30,  # a length past the end
        b"\xff\xd8" + b"\xff\x01" + drawn.jpeg()[2:],
        drawn.png()[:-12],  # no end chunk
        drawn.png()[:8],
        b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 2**31) + b"IHDR" + b"\x00" * 20,
        drawn.png()[:29] + bytes([drawn.png()[29] ^ 1]) + drawn.png()[30:],  # a wrong checksum
    ],
    ids=range(12),
)
def test_broken_and_huge_headers_are_refused(data):
    with pytest.raises(PackError) as ei:
        pictures.strip(data)
    assert ei.value.status == 400 and str(ei.value) == "bad image"


def test_image_info_on_headers():
    assert pictures.image_info(drawn.jpeg(120, 96)) == (120, 96, "jpg")
    assert pictures.image_info(drawn.png(65, 66)) == (65, 66, "png")
    assert pictures.image_info(b"\xff\xd8\xff\xda\x00\x02") is None
    assert pictures.image_info("text") is None


def test_no_jfif_header_beside_adobes():
    """With both, a reader takes the colours of an RGB picture for YCbCr."""
    adobe = b"\xff\xee" + struct.pack(">H", 14) + b"Adobe\x00\x64\x00\x00\x00\x00\x00"
    plain = drawn.jpeg()
    assert b"JFIF" in pictures.strip(plain)
    out = pictures.strip(plain[:2] + adobe + plain[2:])
    assert b"JFIF" not in out and out.startswith(b"\xff\xd8")
    assert pictures.strip(out) == out


@pytest.mark.parametrize("kind", [b"gAMA", b"sRGB", b"tRNS"])
def test_a_kept_chunk_cannot_carry_more_than_its_own(kind):
    body = b"where it was taken" * 20
    with pytest.raises(PackError):
        pictures.strip(drawn.png(70, 70, extra=drawn.chunk(kind, body)))


def test_what_a_camera_adds_is_gone():
    """A colour profile, the second picture of a phone, a small one inside Exif, PNG's own Exif."""
    plain, small = drawn.jpeg(96, 96, 90), drawn.jpeg(64, 64, 7)
    extra = [
        drawn.segment(0xE1, b"Exif\x00\x00MM\x00*" + small),
        drawn.segment(0xE2, b"ICC_PROFILE\x00\x01\x01made by box1"),
        drawn.segment(0xE2, b"MPF\x00MM\x00*" + b"index"),
        drawn.segment(0xED, b"Photoshop 3.0\x008BIM by alice"),
    ]
    out = pictures.strip(plain[:2] + b"".join(extra) + plain[2:] + small)
    assert out == pictures.strip(plain) and out.count(b"\xff\xd8") == 1
    chunks = b"".join(drawn.chunk(k, b"by alice") for k in (b"eXIf", b"iTXt", b"tIME", b"prVt"))
    assert pictures.strip(drawn.png(70, 70, extra=chunks)) == drawn.png(70, 70)
