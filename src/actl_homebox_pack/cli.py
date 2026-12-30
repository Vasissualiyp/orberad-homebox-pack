"""`actl homebox-pack`: look at batches and at what a write or an undo would do.

No subcommand adds, edits, sends or writes: a command line cannot prove that a person types.
`gc` does only what the server does by itself every hour.
"""

from __future__ import annotations

import argparse
import sys
from typing import Any, TextIO

from agentctl_core.cli import output
from agentctl_core.kernel import redact
from agentctl_core.kernel.errors import ActlError

from actl_homebox_pack import batches, clitext
from actl_homebox_pack.limits import BID_RE, KEY_RE, PackError, bad


class Command:
    @staticmethod
    def configure(parser: argparse.ArgumentParser) -> None:
        commands = parser.add_subparsers(dest="sub", metavar="SUBCOMMAND")
        commands.add_parser("ls", help="the batches, newest first (the default)")
        sub = commands.add_parser("show", help="one batch with its items")
        sub.add_argument("bid", metavar="BID")
        sub = commands.add_parser("ledger", help="what was written to Homebox")
        sub.add_argument("--batch", metavar="BID", help="only rows of this batch")
        sub = commands.add_parser("plan", help="what a write would do (dry run)")
        sub.add_argument("bid", metavar="BID")
        sub = commands.add_parser("undo-plan", help="what an undo would delete (dry run)")
        sub.add_argument("bid", metavar="BID")
        sub.add_argument("--item", action="append", metavar="KEY", help="only this item")
        commands.add_parser("models", help="which model servers are set up, and where they are")
        commands.add_parser("gc", help="remove expired batches and old ledger rows")

    def run(self, args: argparse.Namespace, out: TextIO) -> int:
        client = args.booted.services.require("homebox-pack.client", ">=1,<2")
        try:
            data, text = _SUBCOMMANDS[args.sub or "ls"](client, args)
        except PackError as err:
            output.error_line(sys.stderr, str(err), err.code, as_json=args.json)
            return output.EXIT_NOT_FOUND if err.status == 404 else output.EXIT_ERROR
        except ActlError as err:
            message = redact.text(str(err))[:200]
            code = getattr(err, "code", "error")
            output.error_line(sys.stderr, message, code, as_json=args.json)
            return getattr(err, "exit", output.EXIT_ERROR)
        if args.json:
            output.emit_json(out, data)
        else:
            print(text, file=out)
        return output.EXIT_OK


def _bid(value: str) -> str:
    if not BID_RE.match(value):
        raise bad("bad batch id")
    return value


def _ls(client: Any, args) -> tuple:
    rows = client.batches()
    return {"batches": rows}, clitext._batches_text(rows)


def _show(client: Any, args) -> tuple:
    view = client.batch(_bid(args.bid))
    return view, clitext._show_text(view)


def _ledger(client: Any, args) -> tuple:
    rows = client.ledger(None if args.batch is None else _bid(args.batch))
    return {"rows": rows}, clitext._ledger_text(rows)


def _plan(client: Any, args) -> tuple:
    plan = client.plan(_bid(args.bid))
    return {"plan": plan}, clitext._plan_text(plan) + "\n" + clitext.OPEN_THE_PAGE


def _undo_plan(client: Any, args) -> tuple:
    keys = args.item or None
    if keys and not all(KEY_RE.match(key) for key in keys):
        raise bad("bad key")
    plan = client.undo_plan(_bid(args.bid), keys)
    return {"plan": plan}, clitext._undo_text(plan) + "\n" + clitext.OPEN_THE_PAGE


def _models(client: Any, args) -> tuple:
    models = client.state()["models"]
    return {"models": models}, clitext._models_text(models)


def _gc(client: Any, args) -> tuple:
    res = batches.gc(client._ctx)
    return res, clitext._gc_text(res)


_SUBCOMMANDS = {
    "ls": _ls,
    "show": _show,
    "ledger": _ledger,
    "plan": _plan,
    "undo-plan": _undo_plan,
    "models": _models,
    "gc": _gc,
}
