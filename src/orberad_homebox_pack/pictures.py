"""Picture headers, and the removal of everything that is not the picture itself.

Nothing is decoded: a JPEG or PNG is read segment by segment, what carries no pixels (Exif with
its position, XMP, comments, text chunks, bytes after the end) is dropped, and anything that does
not parse is refused.
"""

from __future__ import annotations

import struct
import zlib

from orberad_homebox_pack.limits import bad

_SOF_MARKERS = {
    0xC0,
    0xC1,
    0xC2,
    0xC3,
    0xC5,
    0xC6,
    0xC7,
    0xC9,
    0xCA,
    0xCB,
    0xCD,
    0xCE,
    0xCF,
}
_PNG = b"\x89PNG\r\n\x1a\n"
# kept chunks and the most bytes each may have: a longer one could carry something else
_PNG_KEEP = {
    b"IHDR": 13,
    b"PLTE": 768,
    b"tRNS": 256,
    b"sRGB": 1,
    b"gAMA": 4,
    b"IDAT": 0x7FFFFFFF,
    b"IEND": 0,
}
# DQT, DHT, DAC, DRI: the tables a picture cannot be drawn without
_TABLES = {0xDB, 0xC4, 0xCC, 0xDD}
_JFIF = b"\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"


def image_info(raw) -> tuple[int, int, str] | None:
    """(width, height, "jpg" | "png") of a picture's header, or None."""
    if not isinstance(raw, (bytes, bytearray, memoryview)):
        return None
    data = bytes(raw)
    if len(data) >= 4 and data[:2] == b"\xff\xd8":
        return _jpeg_info(data)
    if len(data) >= 24 and data[:8] == _PNG and data[12:16] == b"IHDR":
        w = int.from_bytes(data[16:20], "big")
        h = int.from_bytes(data[20:24], "big")
        if w <= 0 or h <= 0:
            return None
        return (w, h, "png")
    return None


def _jpeg_info(data: bytes) -> tuple[int, int, str] | None:
    i = 2
    n = len(data)
    while i < n:
        while i < n and data[i] == 0xFF:
            i += 1
        if i >= n:
            return None
        marker = data[i]
        i += 1
        if marker in (0xD8, 0xD9, 0x01) or 0xD0 <= marker <= 0xD7:
            continue
        if marker == 0xDA:
            return None
        if i + 2 > n:
            return None
        seglen = int.from_bytes(data[i : i + 2], "big")
        if seglen < 2 or i + seglen > n:
            return None
        if marker in _SOF_MARKERS:
            if seglen < 7:
                return None
            h = int.from_bytes(data[i + 3 : i + 5], "big")
            w = int.from_bytes(data[i + 5 : i + 7], "big")
            if w <= 0 or h <= 0:
                return None
            return (w, h, "jpg")
        i += seglen
    return None


def strip(raw: bytes) -> bytes:
    """The picture without its metadata. Raises PackError("bad image") for anything malformed."""
    data = bytes(raw)
    if data[:2] == b"\xff\xd8":
        return _strip_jpeg(data)
    if data[:8] == _PNG:
        return _strip_png(data)
    raise bad("bad image")


def _scan_end(data: bytes, i: int) -> int:
    """Where the coded data that starts at `i` ends: at the next marker that is not a restart."""
    n = len(data)
    while True:
        i = data.find(0xFF, i)
        if i < 0 or i + 1 >= n:
            raise bad("bad image")
        nxt = data[i + 1]
        if nxt == 0x00 or 0xD0 <= nxt <= 0xD7:
            i += 2
        elif nxt == 0xFF:
            i += 1
        else:
            return i


def _segment(data: bytes, i: int) -> tuple[int, int, int]:
    """(marker, start of the length field, end of the segment) of the segment at `i`."""
    n = len(data)
    if i >= n or data[i] != 0xFF:
        raise bad("bad image")
    while i < n and data[i] == 0xFF:
        i += 1
    if i >= n:
        raise bad("bad image")
    marker = data[i]
    start = i + 1
    if marker == 0xD9:
        return marker, start, start
    if start + 2 > n:
        raise bad("bad image")
    size = int.from_bytes(data[start : start + 2], "big")
    if size < 2 or start + size > n:
        raise bad("bad image")
    return marker, start, start + size


def _wanted_jpeg(marker: int, segment: bytes) -> bool:
    if marker in _TABLES or marker in _SOF_MARKERS or marker == 0xDA:
        return True
    if marker == 0xEE:  # Adobe's colour transform, a fixed 14 bytes
        return len(segment) == 14 and segment[2:7] == b"Adobe"
    if 0xE0 <= marker <= 0xEF or marker == 0xFE:
        return False
    raise bad("bad image")


def _strip_jpeg(data: bytes) -> bytes:
    out = bytearray()
    adobe = False
    i = 2
    frames = scans = 0
    while True:
        marker, start, end = _segment(data, i)
        if marker == 0xD9:
            break
        if _wanted_jpeg(marker, data[start:end]):
            out += bytes((0xFF, marker)) + data[start:end]
            adobe = adobe or marker == 0xEE
        if marker in _SOF_MARKERS:
            frames += 1
        i = end
        if marker == 0xDA:
            scans += 1
            i = _scan_end(data, end)
            out += data[end:i]
    if frames != 1 or not scans:
        raise bad("bad image")
    # a JFIF header beside Adobe's would make a reader take RGB for YCbCr
    head = b"\xff\xd8" + (b"" if adobe else _JFIF)
    return head + bytes(out) + b"\xff\xd9"


def _strip_png(data: bytes) -> bytes:
    out = bytearray(_PNG)
    i = 8
    kinds: list[bytes] = []
    while not kinds or kinds[-1] != b"IEND":
        if i + 12 > len(data):
            raise bad("bad image")
        (size,) = struct.unpack(">I", data[i : i + 4])
        end = i + 12 + size
        if size > 0x7FFFFFFF or end > len(data):
            raise bad("bad image")
        kind, body = data[i + 4 : i + 8], data[i + 8 : i + 8 + size]
        if not kinds and (kind != b"IHDR" or size != 13):
            raise bad("bad image")
        kinds.append(kind)
        if kind in _PNG_KEEP:
            if size > _PNG_KEEP[kind]:
                raise bad("bad image")
            if zlib.crc32(kind + body) != int.from_bytes(data[end - 4 : end], "big"):
                raise bad("bad image")
            out += data[i:end]
        i = end
    if b"IDAT" not in kinds:
        raise bad("bad image")
    return bytes(out)
