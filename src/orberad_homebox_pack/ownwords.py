"""Fill the fields from the note itself, with no model: the button "Use my words"."""

from __future__ import annotations

import re

from orberad_homebox_pack.answers import DESC_MAX, QTY_MAX, _cut_words
from orberad_homebox_pack.prompts import _clean

_LEADINS = sorted(
    (
        "this is",
        "it's",
        "it is",
        "that's",
        "here is",
        "here's",
        "i have",
        "i've got",
        "a",
        "an",
        "the",
        "my",
        "some",
        "um",
        "uh",
    ),
    key=len,
    reverse=True,
)

_COUNTS = {
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
}


def fallback(ramble: str) -> dict:
    raw = _clean(ramble if isinstance(ramble, str) else "")
    lines = [" ".join(line.split()) for line in raw.split("\n")]
    text = "\n".join(lines).strip()
    description = text[:DESC_MAX]
    qty = None
    m = re.match(
        r"^(two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|[0-9]+)\b",
        text,
        re.IGNORECASE,
    )
    if m:
        tok = m.group(1).lower()
        if tok in _COUNTS:
            qty = _COUNTS[tok]
        else:
            n = int(tok)
            if 2 <= n <= QTY_MAX:
                qty = n
    clause = re.split(r"[.,;!?\n…]|\s+and\s+", text, maxsplit=1, flags=re.IGNORECASE)[0]
    name = clause.strip()
    for _ in range(20):
        changed = False
        for lead in _LEADINS:
            pat = re.compile(r"^" + re.escape(lead) + r"(?=\s|$)", re.IGNORECASE)
            m2 = pat.match(name)
            if m2:
                name = name[m2.end() :].lstrip()
                changed = True
                break
        if not changed:
            break
    name = name.strip()
    if name:
        name = name[0].upper() + name[1:]
        name = _cut_words(name, 60)
    if not name:
        name = "Item"
    return {
        "name": name,
        "description": description,
        "quantity": qty,
        "tags": [],
        "new_tags": [],
        "notes": "",
        "source": "fallback",
        "model": None,
    }
