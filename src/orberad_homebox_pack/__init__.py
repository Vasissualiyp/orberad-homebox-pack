"""Pack boxes by photo: a plan you check, written to Homebox only after you confirm, with undo.

`register` only declares things. It runs in trial boots and in every command, so it writes
nothing, reads no file of its own, opens no connection and starts no thread.
"""

from __future__ import annotations

from pathlib import Path

from orberad.kernel.contrib import (
    AssetBundle,
    CliCommand,
    Policy,
    RateCategory,
    Route,
    SettingsSchema,
    SseEvent,
    Worker,
)
from orberad.kernel.lazy import lazy

__version__ = "0.1.0"

BASE = "/api/x/homebox-pack"
GC_EVERY_S = 3600.0
PHOTO_BODY_MAX = 2_200_000
RATES = (
    ("homebox-pack", 120),
    ("homebox-pack-read", 240),
    ("homebox-pack-photo", 30),
    ("homebox-pack-model", 20),
    ("homebox-pack-write", 6),
)
# path under BASE, handler, what it answers
READS = (
    ("state", "state", "what is set up"),
    ("places", "places", "the places of Homebox"),
    ("batches", "batch_list", "the batches"),
    ("live", "live", "the newest open quick batch"),
    ("tags", "tags", "the tags of Homebox"),
    ("ledger", "ledger", "what was written"),
    ("batches/{bid}", "batch", "one batch"),
    ("batches/{bid}/photos/{pid}", "photo", "a photo of a batch"),
)
# path under BASE, handler, module, rate, human, audit, what it does
POSTS = (
    ("batches", "new_batch", "routes", "", False, "new", "open a batch"),
    ("batches/{bid}/op", "op", "routes", "", False, "op", "change a batch"),
    ("batches/{bid}/photos", "add_photo", "routes", "-photo", False, "photo", "add a photo"),
    ("batches/{bid}/describe", "describe", "routes", "-model", True, "describe", "send photos"),
    ("batches/{bid}/fill", "fill", "routes", "-model", True, "fill", "fill in from a note"),
    ("batches/{bid}/plan", "plan", "routes_confirm", "", False, "", "what a write would do"),
    ("batches/{bid}/write", "write", "routes_confirm", "-write", True, "write", "write"),
    ("batches/{bid}/undo-plan", "undo_plan", "routes_confirm", "", False, "", "what undo would do"),
    ("batches/{bid}/undo", "undo", "routes_confirm", "-write", True, "undo", "undo"),
    ("batches/{bid}/resolve", "resolve", "routes_confirm", "", True, "resolve", "decide an item"),
    ("batches/{bid}/discard", "discard", "routes_confirm", "", True, "discard", "drop a batch"),
)


def _routes(add) -> None:
    for path, handler, doc in READS:
        target = lazy(f"orberad_homebox_pack.routes:{handler}")
        policy = Policy(role="owner", rate="homebox-pack-read", own_rate=True)
        add("core.routes", Route("GET", f"{BASE}/{path}", target, policy, doc))
    for path, handler, module, rate, human, audit, doc in POSTS:
        target = lazy(f"orberad_homebox_pack.{module}:{handler}")
        policy = Policy(
            role="owner",
            human=human,
            rate=f"homebox-pack{rate}",
            own_rate=True,
            audit=f"homebox-pack.{audit}" if audit else None,
            audit_text=False,
            max_body=PHOTO_BODY_MAX if handler == "add_photo" else Policy.max_body,
        )
        add("core.routes", Route("POST", f"{BASE}/{path}", target, policy, doc))


def _workers(add, ctx) -> None:
    from orberad_homebox_pack import batches, jobs

    add(
        "core.workers",
        Worker("homebox-pack.gc", run=lambda stop: batches.gc(ctx), every=GC_EVERY_S),
    )
    for side in ("vision", "text"):

        def run(stop, side=side) -> None:
            jobs.run_queue(ctx, getattr(ctx, f"{side}_queue"), stop)

        add("core.workers", Worker(f"homebox-pack.{side}", run=run))


class Plugin:
    id = owner = "homebox-pack"

    def register(self, api) -> None:
        from orberad_homebox_pack import ctx as context
        from orberad_homebox_pack import schema
        from orberad_homebox_pack.service import PackClient

        ctx = context.build(api)
        api.services.provide("homebox-pack.client", PackClient(ctx), version="1.0")
        api.on_ready(lambda booted: context.configure(ctx, booted))
        add = api.points.contribute
        add(
            "core.settings",
            SettingsSchema("homebox-pack", "server", schema.server_schema(api.settings)),
        )
        for name, per_minute in RATES:
            add("core.rate_limits", RateCategory(name, per_minute))
        _routes(add)
        add(
            "core.cli",
            CliCommand(
                "homebox-pack",
                "photo batches for Homebox: look and dry run",
                "orberad_homebox_pack.cli:Command",
                inside_agent="allow",
            ),
        )
        add(
            "core.assets",
            AssetBundle(
                "homebox-pack",
                str(Path(__file__).parent / "static"),
                entries=("entry.js",),
                surface="app",
                css=("pack.css",),
                permissions=("camera",),
            ),
        )
        add("core.sse_events", SseEvent("homebox-pack.changed", scope="all", role="owner"))
        _workers(add, ctx)


def contributor() -> Plugin:
    return Plugin()
