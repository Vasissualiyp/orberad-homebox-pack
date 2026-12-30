"""Every limit of a packing batch, its states and ops, and the one error type of the plugin."""

from __future__ import annotations

import re

BID_RE = re.compile(r"^pk-[0-9a-f]{8}\Z")
PID_RE = re.compile(r"^p[0-9a-f]{8}\Z")
KEY_RE = re.compile(r"^i[0-9]{1,3}\Z")
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\Z")
TYPES = ("location", "item")
SOURCES = ("phone", "headset", "file")

MAX_OPEN = 3
MAX_PHOTOS = 60
MAX_ITEMS = 40
MAX_PER_ITEM = 6
PHOTO_MAX = 1_500_000
THUMB_MAX = 64_000
DIM_MIN = 64
DIM_MAX = 4096
THUMB_DIM_MAX = 320
KEEP_OPEN_S = 7 * 86400
KEEP_DONE_S = 86400
UNDO_S = 7 * 86400
STORE_MAX = 500 * 1024 * 1024
DESCRIBE_QUEUE = 40
AI_FAIL_STOP = 2
MAX_QUICK_OPEN = 3
KEEP_QUICK_OPEN_S = 86400
LIVE_S = 1800
RAMBLE_MAX = 4000
CLASSIFY_QUEUE = 20
REF_MAX = 80
STATES = ("open", "writing", "done", "partial")
OPS = (
    "item-new",
    "item-set",
    "item-move",
    "current",
    "skip",
    "photo-move",
    "photo-delete",
    "primary",
    "split",
    "merge",
    "item-delete",
    "ramble",
)

NAME_MAX = 100
DESC_MAX = 1000
QTY_MAX = 9999
TAGS_PER_ITEM = 10
NEW_TAGS_PER_ITEM = 5
TAG_NAME_MAX = 40
LEDGER_KEEP_S = 30 * 86400
GRANT_S = 600
GRANTS_KEPT = 20

# control characters, line separators, and the marks that turn the direction of the text around:
# with them a name can look like another one
CTRL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069]")

_OP_FIELDS = {
    "item-new": {"op", "expect_rev", "after"},
    "item-set": {
        "op",
        "expect_rev",
        "key",
        "name",
        "description",
        "quantity",
        "tags",
        "new_tags",
    },
    "item-move": {"op", "expect_rev", "key", "before"},
    "current": {"op", "expect_rev", "key"},
    "skip": {"op", "expect_rev", "key", "skip"},
    "primary": {"op", "expect_rev", "key", "pid"},
    "photo-move": {"op", "expect_rev", "pid", "to"},
    "photo-delete": {"op", "expect_rev", "pid"},
    "split": {"op", "expect_rev", "key", "pid"},
    "merge": {"op", "expect_rev", "key", "into"},
    "item-delete": {"op", "expect_rev", "key"},
    "ramble": {"op", "expect_rev", "key", "text", "mode"},
}


class PackError(Exception):
    """A refusal with an HTTP status, a stable code and a text that people read."""

    def __init__(self, status: int, code: str, message: str, extra: dict | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.extra = dict(extra or {})


def bad(message: str) -> PackError:
    return PackError(400, "bad_request", message)
