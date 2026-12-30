"""A real `actl web serve` with the plugins homebox and homebox-pack over the fake Homebox."""

from __future__ import annotations

import base64
import contextlib
import json
import os
from pathlib import Path

from agentctl_core.testing import plugins
from agentctl_core.testing.web import ServerProcess, pair

import drawn
from conftest import HOMEBOX, ROOT, need_homebox
from fake_homebox import LOC
from world import wait_for

BASE = "/api/x/homebox-pack"
CLICK = {"via": "click"}


def toml(value) -> str:
    return json.dumps(value)


def write_config(
    home: Path, fake, pack: dict | None = None, homebox: bool = True, sections: dict | None = None
) -> None:
    config = home / "config"
    config.mkdir(parents=True, exist_ok=True)
    lines = []
    if homebox:
        token = fake.write_token(home / "homebox-token")
        lines += [
            "[plugins.homebox]",
            f"url = {toml(fake.url)}",
            f"token_file = {toml(str(token))}",
        ]
    for plugin, values in (sections or {}).items():
        lines.append(f"[plugins.{plugin}]")
        lines += [f"{name} = {toml(value)}" for name, value in values.items()]
    lines.append("[plugins.homebox-pack]")
    lines += [f"{name} = {toml(value)}" for name, value in (pack or {}).items()]
    (config / "config.toml").write_text("\n".join(lines) + "\n", encoding="utf-8")


def models_config(vision=None, text=None) -> dict:
    found = {}
    if vision:
        found |= {"vision_provider": "custom", "vision_url": vision.base, "vision_model": "seer"}
    if text:
        found |= {"text_provider": "ollama", "text_url": text.base, "text_model": "scribe"}
    return found


def make_home(
    fake, pack: dict | None = None, homebox: bool = True, trees=(), sections: dict | None = None
) -> Path:
    need_homebox()
    home = plugins.home_with([HOMEBOX, ROOT, *trees])
    write_config(home, fake, pack, homebox, sections)
    return home


class Served:
    """A running server and an owner's session on it."""

    def __init__(self, server: ServerProcess, home: Path, session=None) -> None:
        self.server, self.home, self.url = server, home, server.url
        self.session = session or pair(server.url, server.pair_link)

    def get(self, path: str):
        return self.session.get(BASE + path)

    def ok(self, path: str, body: dict | None = None):
        """GET without a body, else POST; the answer must be 200."""
        found = self.get(path) if body is None else self.session.post(BASE + path, body)
        assert found.status == 200, (path, found.status, found.body[:400])
        return found.json()

    def post(self, path: str, body: dict):
        return self.session.post(BASE + path, body)

    def other_device_link(self) -> str:
        return self.session.post("/api/pair", dict(CLICK)).json()["link"]

    def other_device(self):
        return pair(self.url, self.other_device_link())

    def new_batch(self, place: str = "Crate Seven", **more) -> str:
        body = {"target": {"type": "location", "id": LOC[place]}, **more}
        return self.ok("/batches", body)["batch"]["id"]

    def batch(self, bid: str) -> dict:
        return self.ok(f"/batches/{bid}")["batch"]

    def op(self, bid: str, **op):
        rev = self.batch(bid)["rev"]
        return self.ok(f"/batches/{bid}/op", {"expect_rev": rev, **op})["batch"]

    def photo(self, bid: str, data: bytes | None = None, item=None, small=None) -> str:
        image = base64.b64encode(data or drawn.jpeg(96, 96)).decode()
        thumb = base64.b64encode(small or drawn.jpeg(80, 80)).decode()
        body = {"item": item, "image": image, "thumb": thumb, "src": "phone"}
        return self.ok(f"/batches/{bid}/photos", body)["pid"]

    def named(self, *names: str, place: str = "Crate Seven") -> str:
        bid = self.new_batch(place)
        for n, name in enumerate(names):
            self.photo(bid, item="new" if n else None)
            self.op(bid, op="item-set", key=f"i{n + 1}", name=name)
        return bid

    def plan(self, bid: str) -> dict:
        return self.ok(f"/batches/{bid}/plan", {})["plan"]

    def write(self, bid: str, digest: str | None = None):
        digest = digest or self.plan(bid)["digest"]
        return self.post(f"/batches/{bid}/write", {"digest": digest, **CLICK})

    def wait_state(self, bid: str, *states: str) -> dict:
        assert wait_for(lambda: self.batch(bid)["state"] in states, 20), self.batch(bid)
        return self.batch(bid)


@contextlib.contextmanager
def served(
    fake, pack: dict | None = None, *, homebox: bool = True, home=None, trees=(), sections=None
):
    home = home or make_home(fake, pack, homebox, trees, sections)
    env = {"ACTL_HOME": str(home), "PATH": os.environ["PATH"]}
    with ServerProcess(env=env) as server:
        yield Served(server, home)
