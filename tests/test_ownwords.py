"""The note's own words as fields."""

from __future__ import annotations

from orberad_homebox_pack.ownwords import fallback as fb


def test_fallback_table():
    note = "um this is a paper shredder, the yellow one, for the front desk"
    ex = fb(note)
    assert ex["name"] == "Paper shredder" and ex["description"] == note
    assert ex["quantity"] is None
    assert ex["tags"] == [] and ex["new_tags"] == [] and ex["notes"] == ""
    assert ex["source"] == "fallback" and ex["model"] is None

    assert fb("it's an old bellows")["name"] == "Old bellows"
    assert fb("I have a dock")["name"] == "Dock"
    assert fb("here is the hook")["name"] == "Hook"
    assert fb("some gold braid")["name"] == "Gold braid"
    assert fb("a gadget")["name"] == "Gadget"
    for empty in ("", "   ", "um"):
        assert fb(empty)["name"] == "Item"
    assert fb("five paper fans")["quantity"] == 5
    assert fb("7 wigs")["quantity"] == 7
    assert fb("eleven masks")["quantity"] == 11
    assert fb("one badge")["quantity"] is None
    assert fb("20000 beads")["quantity"] is None
    assert fb("850 beads")["quantity"] == 850
    long = fb("word " * 1000)
    assert len(long["description"]) <= 1000 and len(long["name"]) <= 60
