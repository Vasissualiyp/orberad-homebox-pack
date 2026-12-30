"""The one object that holds what the plugin's functions need: where the store is, the clock,
the log, the bus, the Homebox client, the model servers and the queues."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from orberad.kernel.types import Event

from orberad_homebox_pack import config, jobs
from orberad_homebox_pack.config import ModelConfig

PER_DAY_MAX = 1000


@dataclass
class Caps:
    """What the Settings page may change."""

    vision_per_day: int = 200
    text_per_day: int = 300
    auto_describe: bool = False


@dataclass
class Ctx:
    root: Path
    clock: Any
    log: logging.Logger
    store: Callable[[str], Any]
    bus: Any = None
    homebox: Any = None
    models: Any = field(default_factory=ModelConfig)
    limits: Caps = field(default_factory=Caps)
    vision_queue: Any = None
    text_queue: Any = None
    ai_failures: dict = field(default_factory=dict)
    tag_cache: dict = field(default_factory=dict)

    def changed(self, bid: str, rev: int | None) -> None:
        """Tell browsers and other plugins that a batch changed. No name and no text in it."""
        if self.bus is None:
            return
        try:
            event = Event(
                "homebox-pack.changed", {"id": bid, "rev": rev}, origin="plugin:homebox-pack"
            )
            self.bus.publish(event)
        except Exception as error:  # a failed notice never undoes what was saved
            self.log.warning("cannot publish a change: %s", type(error).__name__)


def caps(settings) -> Caps:
    """The Web settings; anything out of range counts as not set."""
    found = Caps()
    for name in ("vision_per_day", "text_per_day"):
        value = settings.get(name)
        if type(value) is int and 0 <= value <= PER_DAY_MAX:
            setattr(found, name, value)
    found.auto_describe = settings.get("auto_describe") is True
    return found


def build(api) -> Ctx:
    """Made in `register`: no directory, no file and no thread."""
    return Ctx(
        root=api.paths.plugin_state_dir / "homebox-pack",
        clock=api.clock,
        log=api.log,
        store=api.store,
        bus=api.bus,
        limits=caps(api.settings),
    )


def configure(ctx: Ctx, booted) -> None:
    """Run in `on_ready`. The model servers come from the config files only."""
    ctx.homebox = booted.services.require("homebox.client", ">=1,<2")
    ctx.models = config.load(booted.config.section("plugins.homebox-pack"))
    for problem in ctx.models.problems:
        ctx.log.warning("%s", problem)
    jobs.make_queues(ctx)
