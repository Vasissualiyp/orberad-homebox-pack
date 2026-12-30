"""The plugin beside the base and the plugins it works with."""

from __future__ import annotations

import os
import threading
from pathlib import Path

from agentctl_core.testing import plugins

from conftest import HOMEBOX, ROOT, need_homebox


def status(trees) -> tuple:
    entry = plugins.report_of(plugins.boot_with(trees), "homebox-pack")
    return entry.status, entry.reason


def test_the_plugin_check_has_no_errors():
    need_homebox()
    from agentctl_core.kernel import config
    from agentctl_core.kernel.paths import Paths
    from agentctl_core.plugins import lint

    plugins.home_with(HOMEBOX, Path(os.environ["ACTL_HOME"]))  # the check's trial boot needs it
    paths = Paths.from_env()
    found = lint.check(paths, config.load(paths), str(ROOT))
    assert [p["text"] for p in found["problems"] if p["level"] == "error"] == []


def test_boots_with_homebox_and_without_voice():
    need_homebox()
    assert status([HOMEBOX, ROOT])[0] == "ok"


def test_without_homebox_it_is_skipped_with_the_reason():
    from agentctl_core.plugins import loader

    booted = plugins.boot_with(ROOT)
    assert booted.services.get("homebox-pack.client") is None
    [found] = [f for f in loader.last().found if f.id == "homebox-pack"]
    assert found.state != "load" and "homebox" in found.reason


def test_booting_makes_no_file_of_its_own_and_starts_no_thread():
    need_homebox()
    before = set(threading.enumerate())
    booted = plugins.boot_with([HOMEBOX, ROOT])
    new = set(threading.enumerate()) - before
    ours = [t for t in new if "_still_loading" not in repr(getattr(t, "function", ""))]
    assert not ours  # that one is the base's watch over a slow plugin
    assert not (booted.paths.plugin_state_dir / "homebox-pack").exists()
    client = booted.services.require("homebox-pack.client", ">=1,<2")
    assert client._ctx.root == booted.paths.plugin_state_dir / "homebox-pack"
    assert client._ctx.homebox is not None and client._ctx.vision_queue is not None
    assert not (booted.paths.plugin_state_dir / "homebox-pack").exists()
