"""A paired page on a running server, at the width of a phone or a desktop, and what a person
does on it."""

from __future__ import annotations

import base64
import contextlib
import os
import re
from pathlib import Path

import pytest
from orberad.testing import browser
from playwright.sync_api import Page, expect

from served import served

APP = "app/x/homebox-pack"
NO_BROWSER = (
    "no Chromium starts: PLAYWRIGHT_BROWSERS_PATH must name the directory of Playwright's browsers"
)
# read at import: core's isolation clears ORBERAD_* for each test
_SHOTS = os.environ.get("ORBERAD_SHOTS")
SHOTS = Path(_SHOTS).resolve() if _SHOTS else None

_DRAW = """([hue, shape]) => {
  const c = document.createElement('canvas');
  c.width = 640; c.height = 480;
  const g = c.getContext('2d');
  g.fillStyle = `hsl(${hue}, 45%, 75%)`; g.fillRect(0, 0, 640, 480);
  g.fillStyle = `hsl(${hue}, 60%, 35%)`;
  g.beginPath();
  if (shape % 3 === 0) g.arc(320, 240, 150, 0, 7);
  else if (shape % 3 === 1) g.rect(180, 120, 280, 240);
  else { g.moveTo(320, 80); g.lineTo(490, 390); g.lineTo(150, 390); }
  g.fill();
  return c.toDataURL('image/jpeg', 0.85).split(',')[1];
}"""


def pictures(page: Page, n: int = 1, start: int = 0) -> list[dict]:
    """Coloured shapes drawn on a canvas, as files a file input takes."""
    found = []
    for i in range(start, start + n):
        data = page.evaluate(_DRAW, [(i * 67 + 20) % 360, i])
        found.append(
            {"name": f"p{i}.jpg", "mimeType": "image/jpeg", "buffer": base64.b64decode(data)}
        )
    return found


class Pack:
    def __init__(self, page: Page, web, watch) -> None:
        self.page, self.web, self.watch = page, web, watch

    def get(self, name: str):
        return self.page.get_by_test_id(name)

    def open(self, rest: str = "") -> None:
        self.page.goto(f"{self.web.url}{APP}{'/' + rest if rest else ''}")
        expect(self.get("pack-page")).to_be_visible()

    def start(self, place_id: str) -> str:
        """From the list to a new batch, as a person does it."""
        self.open()
        self.get("pack-new").click()
        self.get(f"pack-loc-{place_id}").click()
        self.get("pack-start").click()
        self.page.wait_for_url(re.compile(r"/b/pk-[0-9a-f]{8}$"))
        expect(self.get("pack-edit")).to_be_visible()
        return self.page.url.rsplit("/", 1)[1]

    def open_batch(self, bid: str) -> None:
        self.open(f"b/{bid}")
        expect(self.get("pack-edit")).to_be_visible()

    def shoot(self, n: int = 1, start: int = 0) -> None:
        """One photo at a time, as the phone's camera app gives them."""
        for picture in pictures(self.page, n, start):
            self.get("pack-shoot").set_input_files(picture)

    def thumbs(self):
        return self.page.locator('[data-testid^="pack-thumb-"]')

    def wait(self, bid: str, pred, timeout: int = 15_000) -> dict:
        """The batch as the server has it, once `pred` says so."""
        found = None
        for _ in range(timeout // 100):
            found = self.web.batch(bid)
            if pred(found):
                return found
            self.page.wait_for_timeout(100)
        raise AssertionError(
            f"the batch did not become so: {found}; page errors: {self.watch.errors}"
        )

    def name(self, bid: str, key: str, text: str) -> None:
        self.get(f"pack-item-{key}").click()
        expect(self.get(f"pack-item-{key}")).to_have_attribute("aria-current", "true")
        field = self.get("pack-name")
        expect(field).to_be_editable()
        field.fill(text)
        field.blur()
        self.wait(bid, lambda b: item(b, key)["name"] == text)

    def sideways(self) -> int:
        """How many pixels the page is wider than the window."""
        return self.page.evaluate(
            """() => Math.max(
              document.documentElement.scrollWidth - window.innerWidth,
              ...[...document.querySelectorAll('.page-body')].map(
                (e) => e.scrollWidth - e.clientWidth))"""
        )

    def shot(self, name: str) -> None:
        if SHOTS:
            SHOTS.mkdir(parents=True, exist_ok=True)
            self.page.wait_for_timeout(300)
            self.page.screenshot(path=SHOTS / f"{name}.png")


def item(batch: dict, key: str) -> dict:
    return next(it for it in batch["items"] if it["key"] == key)


def launch(driver, *args: str):
    try:
        return driver.chromium.launch(args=list(args))
    except Exception:  # no browser on this machine
        pytest.skip(NO_BROWSER)


@contextlib.contextmanager
def app_page(
    chromium,
    fake,
    config: dict | None = None,
    *,
    size: dict = browser.PHONE,
    theme: str = "light",
    homebox: bool = True,
    trees=(),
    check: bool = True,
    grant: tuple = (),
    home=None,
    sections: dict | None = None,
):
    """`with app_page(...) as pack:` a real server and a paired page on it."""
    with served(fake, config, homebox=homebox, trees=trees, home=home, sections=sections) as web:
        context = chromium.new_context(**size, color_scheme=theme)
        try:
            context.set_default_timeout(10_000)
            if grant:
                context.grant_permissions(list(grant), origin=web.url.rstrip("/"))
            page = context.new_page()
            watch = browser.watch_console(page)
            # an edit that met a newer revision (a photo or a model was quicker) is sent again
            watch.allow(r"status of 409 \(Conflict\) \[.*/op\]")
            browser.paired_page(web.server, page, web.other_device_link())
            yield Pack(page, web, watch)
            if check:
                assert watch.unexpected() == [], f"the page reported errors: {watch.unexpected()}"
        finally:
            context.close()
