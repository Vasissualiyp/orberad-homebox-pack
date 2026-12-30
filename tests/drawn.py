"""Pictures made by code: no photograph is used anywhere."""

from __future__ import annotations

import struct
import zlib

GPS_MARK = b"GPS-MARK-2030"


def chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def png(w: int = 96, h: int = 96, colour: tuple = (200, 80, 60), extra: bytes = b"") -> bytes:
    """A plain coloured PNG; `extra` chunks go before the pixels."""
    rows = (b"\x00" + bytes(colour) * w) * h
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
        + extra
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


def text_chunk(text: bytes) -> bytes:
    return chunk(b"tEXt", b"Comment\x00" + text)


def segment(marker: int, body: bytes) -> bytes:
    return bytes((0xFF, marker)) + struct.pack(">H", len(body) + 2) + body


def _huffman(table: int, symbols: list) -> bytes:
    """One code of length 1, and if there are two symbols, one of length 2."""
    counts = bytes([1, len(symbols) - 1] + [0] * 14)
    return segment(0xC4, bytes([table]) + counts + bytes(symbols))


def jpeg(w: int = 96, h: int = 96, shade: int = 90) -> bytes:
    """A real grey baseline JPEG: every block holds the one value `shade`."""
    value = (shade - 128) * 8
    size = abs(value).bit_length()
    amplitude = value if value >= 0 else value + (1 << size) - 1
    first = "0" if size == 0 else "10" + format(amplitude, f"0{size}b")
    blocks = ((w + 7) // 8) * ((h + 7) // 8)
    bits = first + "0" + "00" * (blocks - 1)
    bits += "1" * (-len(bits) % 8)
    data = bytes(int(bits[i : i + 8], 2) for i in range(0, len(bits), 8))
    return (
        b"\xff\xd8"
        + segment(0xDB, b"\x00" + bytes([1]) * 64)
        + segment(0xC0, b"\x08" + struct.pack(">HHB", h, w, 1) + b"\x01\x11\x00")
        + _huffman(0x00, [0, size] if size else [0])
        + _huffman(0x10, [0])
        + segment(0xDA, b"\x01\x01\x00\x00\x3f\x00")
        + data.replace(b"\xff", b"\xff\x00")
        + b"\xff\xd9"
    )


def with_exif(picture: bytes, gps: bool = True) -> bytes:
    """An APP1 with orientation 6 and, if wanted, a made-up position text."""
    text = (GPS_MARK if gps else b"none") + b"\x00"
    entries = struct.pack("<HHII", 0x010E, 2, len(text), 38)
    entries += struct.pack("<HHIHH", 0x0112, 3, 1, 6, 0)
    tiff = b"II*\x00" + struct.pack("<IH", 8, 2) + entries + struct.pack("<I", 0) + text
    return picture[:2] + segment(0xE1, b"Exif\x00\x00" + tiff) + picture[2:]
