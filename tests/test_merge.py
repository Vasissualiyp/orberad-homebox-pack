"""The merge rules: a model's answer never overwrites what a person changed."""

from __future__ import annotations

import copy

from orberad_homebox_pack.limits import DESC_MAX
from orberad_homebox_pack.merge import apply_ai, apply_classify
from orberad_homebox_pack.store import _new_item
from world import TAG_CABLES, TAG_FELT, TAGS

NOW = 1_898_600_000.0


def item(**kw):
    it = _new_item("i1")
    it.update(kw)
    return it


def answer(**kw) -> dict:
    return {
        "name": "Paper clips",
        "description": "A golden badge",
        "quantity": 3,
        "tags": ["Felt", "CABLES", "unknown"],
        "new_tags": ["Gold", "gold", "large"],
        "model": "seer",
        **kw,
    }


def test_apply_ai_merge_rule():
    res = answer()
    it = item()
    orig = copy.deepcopy(it)
    out = apply_ai(it, res, False, TAGS)
    assert it == orig  # pure
    assert out["name"] == "Paper clips" and out["description"] == "A golden badge"
    assert out["quantity"] == 3
    assert out["ai"]["suggested_tags"] == [TAG_FELT, TAG_CABLES]
    assert out["ai"]["ai_new"] == ["Gold", "large"]
    assert out["new_tags"] == []  # the model only offers: nothing is chosen
    assert out["ai"]["model"] == "seer"

    # edited fields are kept unless they still hold the earlier answer; force overwrites
    edited = copy.deepcopy(out)
    edited["name"] = "Old badge"
    later = answer(name="Tray", description="Silver", quantity=4, tags=["cables"], new_tags=["x"])
    out2 = apply_ai(edited, later, False, TAGS)
    assert out2["name"] == "Old badge" and out2["description"] == "Silver"
    assert out2["quantity"] == 3  # a count the person typed stays
    named = item(name="x")
    named["ai"]["prev"] = {"name": "x"}
    assert apply_ai(named, res, False, TAGS)["quantity"] == 3
    five = item(name="x", quantity=5)
    assert apply_ai(five, res, False, TAGS)["quantity"] == 5
    assert apply_ai(five, res, True, TAGS)["quantity"] == 3
    # tags only when the item has none, unless forced
    with_tags = item(tags=[TAG_FELT], name="x")
    assert apply_ai(with_tags, later, False, TAGS)["ai"]["suggested_tags"] == []
    forced = apply_ai(with_tags, later, True, TAGS)
    assert forced["ai"]["suggested_tags"] == [TAG_CABLES] and forced["ai"]["ai_new"] == ["x"]
    forced = apply_ai(edited, later, True, TAGS)
    assert forced["name"] == "Tray" and forced["description"] == "Silver"
    assert forced["quantity"] == 4
    assert apply_ai(item(), answer(quantity=0), True, TAGS)["quantity"] == 1
    assert apply_ai(item(), answer(tags=["unknown"]), True, TAGS)["ai"]["suggested_tags"] == []


def said(**kw) -> dict:
    return answer(
        **{"tags": ["felt"], "new_tags": ["supplies"], "notes": "", "source": "llm", **kw}
    )


def test_apply_classify_table():
    it = item()
    orig = copy.deepcopy(it)
    res = said(
        description="A badge",
        notes="from day two",
        quantity=None,
        new_tags=["gold", "large", "part", "fourth"],
    )
    out = apply_classify(it, res, TAGS, NOW)
    assert it == orig  # pure
    assert out["name"] == "Paper clips"
    assert out["description"] == "A badge\n\nNotes: from day two"
    assert out["quantity"] == 1
    assert out["tags"] == [TAG_FELT] and out["new_tags"] == ["gold", "large", "part"]
    cls = out["cls"]
    assert cls["model"] == "seer" and cls["source"] == "llm" and cls["at"] == NOW
    assert cls["prev_tags"] == [TAG_FELT] and cls["prev_new"] == ["gold", "large", "part"]

    assert apply_classify(item(), said(description="Bent"), TAGS, NOW)["description"] == "Bent"
    long = apply_classify(item(), said(description="d" * 850, notes="n" * 420), TAGS, NOW)
    assert len(long["description"]) == DESC_MAX
    assert long["description"].startswith("d" * 850 + "\n\nNotes: ")
    assert apply_classify(item(), said(quantity=3), TAGS, NOW)["quantity"] == 3
    assert apply_classify(item(), said(quantity=0), TAGS, NOW)["quantity"] == 1
    many = apply_classify(item(), said(new_tags=["silk", "wool", "tin", "wood"]), TAGS, NOW)
    assert len(many["new_tags"]) == 3

    # a person's name and description survive; untouched ones follow the new answer
    mine = copy.deepcopy(out)
    mine["name"], mine["description"] = "My badge", "My words"
    nxt = apply_classify(mine, said(name="Other", description="New"), TAGS, NOW)
    assert nxt["name"] == "My badge" and nxt["description"] == "My words"
    mine = copy.deepcopy(out)
    mine["name"] = "My badge"
    nxt = apply_classify(mine, said(name="Other", description="New"), TAGS, NOW)
    assert nxt["name"] == "My badge" and nxt["description"] == "New"
    replaced = apply_classify(out, said(tags=["cables"], new_tags=["fresh"]), TAGS, NOW)
    assert replaced["tags"] == [TAG_CABLES] and replaced["new_tags"] == ["fresh"]
    assert replaced["cls"]["prev_tags"] == [TAG_CABLES]
    assert replaced["cls"]["prev_new"] == ["fresh"]
    touched = copy.deepcopy(out)
    touched["tags"], touched["new_tags"] = [TAG_CABLES], ["mine"]
    kept = apply_classify(touched, said(tags=["felt"], new_tags=["other"]), TAGS, NOW)
    assert kept["tags"] == [TAG_CABLES] and kept["new_tags"] == ["mine"]
    assert kept["description"] == said()["description"]
