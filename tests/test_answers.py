"""Reading a model's answer strictly."""

from __future__ import annotations

import json

from orberad_homebox_pack.answers import DESC_MAX, NOTES_MAX
from orberad_homebox_pack.answers import parse_answer as pa


def test_parse_answer_table():
    assert pa("a torn playbill", []) is None
    assert pa("{stage left}", []) is None
    assert pa('{"name": "Reel",}', []) is None  # trailing comma
    assert pa("[]", []) is None
    assert pa('{"description": "a memo without one"}', []) is None
    assert pa('{"name": "   "}', []) is None
    res = pa(json.dumps({"name": "tassel " * 30}), [])
    assert res["name"].startswith("tassel") and len(res["name"]) <= 60

    clean = pa(
        json.dumps(
            {
                "name": '  "Tin \n reel". ',
                "description": "tin\nwith two sticks",
                "quantity": 4,
                "tags": ["Felt"],
                "new_tags": ["HAND-MADE"],
                "notes": "from act one",
                "mood": "loud",
            }
        ),
        ["felt", "cables"],
    )
    assert clean == {
        "name": "Tin reel",
        "description": "tin\nwith two sticks",
        "quantity": 4,
        "tags": ["felt"],
        "new_tags": ["hand-made"],
        "notes": "from act one",
    }
    assert pa('{"name": "Reel"}', []) == {
        "name": "Reel",
        "description": "",
        "quantity": None,
        "tags": [],
        "new_tags": [],
        "notes": "",
    }
    assert pa('```json\n{"name": "Reel"}\n```', [])["name"] == "Reel"
    prose = pa(
        'The answer: {"name": "Reel", "description": "a {wooden} box, lid } off"} That is all.', []
    )
    assert prose["name"] == "Reel" and prose["description"] == "a {wooden} box, lid } off"
    assert pa('I see {"name": "Wig {spare} box"}, I think.', [])["name"] == "Wig {spare} box"
    name = pa(json.dumps({"name": "reel bolt cord hook clip tape glue tray sheet wire " * 2}), [])
    assert len(name["name"]) <= 60

    assert pa('{"quantity": "6", "name": "Tray"}', [])["quantity"] == 6
    for wrong in ("-3", "70000", "false", "1.75"):
        assert pa(f'{{"name": "Tray", "quantity": {wrong}}}', [])["quantity"] is None

    capped = pa(json.dumps({"name": "Reel", "description": "d" * 1337, "notes": "n" * 777}), [])
    assert len(capped["description"]) == DESC_MAX and len(capped["notes"]) == NOTES_MAX


def test_tags_of_an_answer():
    tags = [f"Label{i}" for i in range(12)]
    many = pa(
        json.dumps(
            {
                "name": "Reel",
                "tags": [t.lower() for t in tags],
                "new_tags": [f"new{i}" for i in range(8)],
            }
        ),
        tags,
    )
    assert many["tags"] == tags[:8] and many["new_tags"] == ["new0", "new1", "new2"]

    moved = pa(
        json.dumps(
            {
                "name": "Reel",
                "tags": [],
                "new_tags": [
                    "Felt",
                    "LOUD",
                    "loud!reel",
                    "oak ash elm yew",
                    "a b c",
                    "loud",
                    "re-used",
                    "z" * 41,
                ],
            }
        ),
        ["Felt", "Other"],
    )
    assert moved["tags"] == ["Felt"] and moved["new_tags"] == ["loud", "a b c", "re-used"]


def test_deeply_nested_and_huge_answers_are_refused_quietly():
    assert pa("{" * 100_000, []) is None
    assert pa('{"name": ' + "[" * 100_000, []) is None
    assert pa(None, []) is None and pa("", []) is None
