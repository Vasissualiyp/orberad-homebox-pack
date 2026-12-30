"""Read a model's answer: find the JSON object in it and keep only what is allowed."""

from __future__ import annotations

import json
import re

from orberad_homebox_pack.prompts import TAGS_IN_MAX, _clean, _clean_collapse

ANSWER_MAX = 64 * 1024
NAME_MAX = 100
DESC_MAX = 1000
NOTES_MAX = 500
TAGS_OUT = 8
NEW_TAGS_OUT = 3
QTY_MAX = 9999
_TAG_RE = re.compile(r"^[a-z0-9][a-z0-9 -]{0,39}$")
_TAG_EDGE = "\"'“”‘’`"
OPENINGS_MAX = 50
_TRAILING_PUNCT = ".,;:!?…"


def _cut_words(s: str, max_len: int) -> str:
    if len(s) <= max_len:
        return s
    cut = s[:max_len]
    if max_len < len(s) and s[max_len] not in " \n\t":
        idx = cut.rfind(" ")
        if idx > 0:
            cut = cut[:idx]
    return cut.rstrip()


def _strip_name_edges(s: str) -> str:
    prev = None
    out = s
    while out and out != prev:
        prev = out
        out = out.strip().strip(_TAG_EDGE).strip()
        out = out.rstrip(_TRAILING_PUNCT).strip()
        out = out.strip(_TAG_EDGE).strip()
    return out


def _balanced_object(text: str) -> str | None:
    start = text.find("{")
    tries = 0
    while start != -1 and tries < OPENINGS_MAX:  # an answer of only braces must not take hours
        tries += 1
        depth = 0
        in_str = False
        esc = False
        for i in range(start, len(text)):
            ch = text[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return text[start : i + 1]
        start = text.find("{", start + 1)
    return None


def _strip_fence(s: str) -> str:
    t = s.strip()
    if t.startswith("```"):
        nl = t.find("\n")
        if nl == -1:
            rest = t[3:]
            # "```json{...}" without a newline: keep from the first brace
            idx = rest.find("{")
            t = rest[idx:] if idx != -1 else ""
        else:
            t = t[nl + 1 :]
    if t.rstrip().endswith("```"):
        t = t.rstrip()[:-3]
    return t.strip()


def _load_object(text: str) -> dict | None:
    """The JSON object of an answer, also out of a code fence or surrounding words."""
    s = _strip_fence(text.strip())
    try:
        obj = json.loads(s)
    except (ValueError, RecursionError):
        cand = _balanced_object(s)
        if cand is None:
            return None
        try:
            obj = json.loads(cand)
        except (ValueError, RecursionError):
            return None
    return obj if isinstance(obj, dict) else None


def _tags_by_fold(tag_names) -> dict:
    existing = []
    for t in tag_names if isinstance(tag_names, (list, tuple)) else []:
        if isinstance(t, str):
            c = _clean_collapse(t)
            if c:
                existing.append(c)
    by_fold = {}
    for t in existing[:TAGS_IN_MAX]:
        by_fold.setdefault(t.casefold(), t)
    return by_fold


def _quantity(qty_raw) -> int | None:
    if isinstance(qty_raw, int) and not isinstance(qty_raw, bool):
        if 1 <= qty_raw <= QTY_MAX:
            return qty_raw
    elif isinstance(qty_raw, str) and re.fullmatch(r"[0-9]{1,6}", qty_raw.strip()):
        n = int(qty_raw.strip())
        if 1 <= n <= QTY_MAX:
            return n
    return None


def _tags(obj: dict, by_fold: dict) -> tuple[list, list]:
    """(known tags in their own spelling, new ones) of an answer."""
    tags_out = []
    seen_tags = set()

    def add_tag(spelling: str) -> None:
        if len(tags_out) >= TAGS_OUT:
            return
        key = spelling.casefold()
        if key in seen_tags:
            return
        seen_tags.add(key)
        tags_out.append(spelling)

    raw_tags = obj.get("tags")
    if isinstance(raw_tags, list):
        for t in raw_tags:
            if not isinstance(t, str):
                continue
            key = _clean_collapse(t).casefold()
            if key in by_fold:
                add_tag(by_fold[key])

    new_out = []
    seen_new = set()
    raw_new = obj.get("new_tags")
    if isinstance(raw_new, list):
        for t in raw_new:
            if not isinstance(t, str):
                continue
            norm = _clean_collapse(t).lower()
            if not norm or not _TAG_RE.fullmatch(norm):
                continue
            if len(norm.split(" ")) > 3:
                continue
            key = norm.casefold()
            if key in by_fold:
                add_tag(by_fold[key])
                continue
            if len(new_out) >= NEW_TAGS_OUT:
                continue
            if key in seen_new:
                continue
            seen_new.add(key)
            new_out.append(norm)
    return tags_out, new_out


def parse_answer(text: str, tag_names: list) -> dict | None:
    if not isinstance(text, str) or not text.strip():
        return None
    obj = _load_object(text)
    if obj is None:
        return None

    name_raw = obj.get("name")
    if not isinstance(name_raw, str):
        return None
    name = _clean_collapse(_strip_name_edges(_clean_collapse(name_raw)))
    if not name:
        return None
    name = _cut_words(name, NAME_MAX)
    if len(name) > 60:
        name = _cut_words(name, 60)
    if not name:
        return None

    desc_raw = obj.get("description")
    desc = _clean(desc_raw)[:DESC_MAX] if isinstance(desc_raw, str) else ""
    notes_raw = obj.get("notes")
    notes = _clean(notes_raw)[:NOTES_MAX] if isinstance(notes_raw, str) else ""
    tags_out, new_out = _tags(obj, _tags_by_fold(tag_names))

    return {
        "name": name,
        "description": desc,
        "quantity": _quantity(obj.get("quantity")),
        "tags": tags_out,
        "new_tags": new_out,
        "notes": notes,
    }
