"""`orberad homebox-pack`: it looks and it makes dry runs."""

from __future__ import annotations

import argparse
import io
import json
import types

import pytest

from fake_homebox import LOC, TAG
from orberad_homebox_pack import store
from orberad_homebox_pack.cli import Command
from orberad_homebox_pack.service import PackClient
from world import edit, named_batch, write


@pytest.fixture
def run(ctx, hb, capsys):
    """(exit code, stdout, stderr) of one command line."""
    client = PackClient(ctx)

    def run(*argv, as_json: bool = False):
        parser = argparse.ArgumentParser(prog="orberad homebox-pack")
        Command.configure(parser)
        args = parser.parse_args(list(argv))
        args.json = as_json
        args.booted = types.SimpleNamespace(
            services=types.SimpleNamespace(require=lambda name, spec="": client)
        )
        out = io.StringIO()
        code = Command().run(args, out)
        return code, out.getvalue(), capsys.readouterr().err

    return run


def test_the_parser():
    parser = argparse.ArgumentParser()
    Command.configure(parser)
    assert parser.parse_args([]).sub is None
    assert parser.parse_args(["ledger", "--batch", "pk-0000000a"]).batch == "pk-0000000a"
    args = parser.parse_args(["undo-plan", "pk-0000000a", "--item", "i1", "--item", "i2"])
    assert args.item == ["i1", "i2"]
    for wrong in (["commit", "pk-0000000a"], ["undo", "pk-0000000a"], ["plan", "x", "--yes"]):
        with pytest.raises(SystemExit):
            parser.parse_args(wrong)


def test_ls_text_and_json(ctx, run):
    assert run()[:2] == (0, "no batches\n")
    assert json.loads(run("ls", as_json=True)[1]) == {"batches": []}
    bid = named_batch(ctx, "Tin reel", photos_each=2)
    code, out, _err = run("ls")
    assert code == 0 and bid in out and "open" in out and "Crate Seven" in out
    assert "1 items" in out and "2 photos" in out and "1 named" in out
    assert json.loads(run("ls", as_json=True)[1])["batches"][0]["id"] == bid


def test_show_text_and_json(ctx, run):
    bid = named_batch(ctx, "Tin reel")
    edit(ctx, bid, op="item-set", key="i1", quantity=6, tags=[TAG["felt"]], new_tags=["spare"])
    out = run("show", bid)[1]
    assert f"batch {bid}" in out and "path: Branch office › Storeroom › Crate Seven" in out
    assert "counts: 1 items · 1 photos · 1 named · 0 skipped" in out
    assert "i1  Tin reel ×6  1 photos" in out and "new tags spare" in out
    assert json.loads(run("show", bid, as_json=True)[1])["id"] == bid


def test_plan_is_a_dry_run(ctx, hb, run):
    bid = named_batch(ctx, "Tin reel")
    edit(ctx, bid, op="item-set", key="i1", tags=[TAG["felt"]], new_tags=["spare"])
    code, out, _err = run("plan", bid)
    assert code == 0 and "Tin reel ×1  1 photos  tags felt,+spare" in out
    assert out.rstrip().endswith("To write this, open the page Pack and confirm it there.")
    plan = json.loads(run("plan", bid, as_json=True)[1])["plan"]
    assert f"plan {plan['digest']}" in out
    assert hb.writes == [] and not (ctx.root.parent / "grants.json").exists()


def test_ledger_and_undo_plan(ctx, hb, run):
    assert run("ledger")[1] == "no ledger rows\n"
    bid = named_batch(ctx, "Tin reel", "Paper clips")
    write(ctx, bid)
    out = run("ledger")[1]
    assert bid in out and "Tin reel" in out and hb.created[0] in out
    assert "Paper clips" in run("ledger", "--batch", bid)[1]
    assert run("ledger", "--batch", "pk-00000000")[1] == "no ledger rows\n"
    code, out, _err = run("undo-plan", bid, "--item", "i2")
    assert code == 0 and "i2  Paper clips  ok" in out and "Tin reel" not in out
    assert "open the page Pack" in out
    assert hb.deleted == []


def test_problems_and_errors(ctx, hb, run):
    bid = named_batch(ctx, "Tin reel")
    edit(ctx, bid, op="item-set", key="i1", name="")
    assert "problem: " in run("plan", bid)[1]
    code, out, err = run("show", "pk-00000000")
    assert code == 4 and out == "" and err.strip()
    for argv in (("show", "../x"), ("undo-plan", bid, "--item", "no"), ("ledger", "--batch", "x")):
        assert run(*argv)[0] == 1, argv
    code, _out, err = run("show", "pk-00000000", as_json=True)
    assert json.loads(err)["code"] == "not_found"


def test_control_characters_from_homebox_do_not_reach_the_terminal(ctx, hb, run):
    bid = named_batch(ctx, "Tin reel")
    edit(ctx, bid, op="item-set", key="i1", tags=[TAG["felt"]])
    hb.tags[1]["name"] = "felt\x1b[31m\u202e"
    hb.names[LOC["Crate Seven"]] = "Loft\x1b[2J"
    b = store.load(ctx, bid)
    b["target"]["path"] = ["Loft\x1b[2J", "Bin\x07"]
    with store._locked(ctx):
        store._save(ctx, b)
    for out in (run("ls")[1], run("show", bid)[1], run("plan", bid)[1]):
        assert not set("\x1b\x07\u202e") & set(out) and "Loft" in out


def test_models_and_gc(ctx, run):
    out = run("models")[1]
    assert "picture model: off" in out and "text model: off" in out
    assert "nothing is sent by this command" in out
    assert json.loads(run("models", as_json=True)[1])["models"]["vision"]["on"] is False
    bid = named_batch(ctx, "Tin reel", photos_each=2)
    assert run("gc")[1] == "removed 0 batches, freed 0 photos\n"
    ctx.clock.advance(8 * 86400)
    assert json.loads(run("gc", as_json=True)[1]) == {"removed": [bid], "photos_freed": 2}
