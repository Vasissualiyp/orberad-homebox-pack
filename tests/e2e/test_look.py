"""Every screen at both widths, light and dark: nothing is wider than the window, nothing that is
pressed is small, and pictures are kept when `ACTL_SHOTS` names a directory."""

from __future__ import annotations

import pytest
from agentctl_core.testing import browser
from playwright.sync_api import expect

import drawn
from browsing import app_page
from fake_homebox import LOC, TAG
from served import models_config

pytestmark = pytest.mark.e2e

SIZES = {"phone": browser.PHONE, "desktop": browser.DESKTOP}
LONG = "Printed whiteboard sheet with the old floor plan, second copy, a bit torn"

_WIDE = """() => [...document.querySelectorAll('.page-body *, .page-body')]
  .filter((e) => e.scrollWidth - e.clientWidth > 1 || e.getBoundingClientRect().right > innerWidth)
  .map((e) => `${e.tagName}.${e.className} ${e.scrollWidth}/${e.clientWidth}`).slice(0, 8)"""

_SMALL = """() => [...document.querySelectorAll('.pk-page button, .pk-page input:not([type=file]),'
  + ' .pk-page textarea')]
  .filter((e) => e.offsetParent !== null)
  .map((e) => [e.textContent || e.getAttribute('data-testid'), e.getBoundingClientRect()])
  .filter(([, r]) => r.height < 43.5 || r.width < 43.5)
  .map(([name, r]) => `${name} ${Math.round(r.width)}x${Math.round(r.height)}`)"""


def check(pack, name: str, phone: bool) -> None:
    pack.shot(name)
    assert pack.sideways() <= 0, (name, pack.page.evaluate(_WIDE))
    if phone:
        assert pack.page.evaluate(_SMALL) == [], name


def filled(pack, web) -> str:
    """A batch with three items, one long name and tags."""
    bid = web.new_batch()
    colours = [(188, 143, 96), (96, 136, 168), (150, 104, 132), (112, 148, 116), (170, 120, 100)]
    for n, (name, count) in enumerate((("USB adapter", 3), (LONG, 1), ("Felt doorstop", 1))):
        for k in range(count):
            picture = drawn.png(96, 96, colours.pop())
            web.photo(bid, picture, item="new" if n and not k else f"i{n + 1}", small=picture)
        web.op(bid, op="item-set", key=f"i{n + 1}", name=name)
    web.op(bid, op="item-set", key="i1", tags=[TAG["felt"]], quantity=4)
    web.op(bid, op="item-set", key="i2", description="Blue and grey.\nRolled on a long pole.")
    web.op(bid, op="item-set", key="i1", new_tags=["metal"])
    web.op(bid, op="current", key="i1")
    return bid


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("width", ["phone", "desktop"])
def test_screens(chromium, fake, vision, text, width, theme):
    phone = width == "phone"
    config = models_config(vision, text)
    with app_page(chromium, fake, config, size=SIZES[width], theme=theme) as pack:
        web, page, tag = pack.web, pack.page, f"{width}-{theme}"
        pack.open()
        expect(pack.get("pack-list")).to_contain_text("No batches.")
        check(pack, f"{tag}-empty", phone)

        bid = filled(pack, web)
        quick = web.new_batch("Meeting room", quick=True)
        pack.open()
        expect(pack.get(f"pack-row-{quick}")).to_be_visible()
        check(pack, f"{tag}-list", phone)
        pack.get("pack-new").click()
        expect(pack.get(f"pack-loc-{LOC['Crate Eight']}")).to_be_visible()
        check(pack, f"{tag}-picker", phone)
        pack.get(f"pack-loc-{LOC['Crate Eight']}").click()
        expect(pack.get("pack-start")).to_be_visible()
        check(pack, f"{tag}-start", phone)

        pack.open_batch(bid)
        expect(pack.thumbs()).to_have_count(3)
        if not phone:  # the two columns start at one height
            page.wait_for_function(
                """() => {
                  const [card, edit] = ['pack-item-i1', 'pack-edit'].map((id) =>
                    document.querySelector(`[data-testid="${id}"]`).getBoundingClientRect().top);
                  return Math.abs(card - edit) < 1;
                }"""
            )
        check(pack, f"{tag}-batch", phone)
        page.locator(".page-body").evaluate("(e) => e.scrollTo(0, e.scrollHeight)")
        check(pack, f"{tag}-batch-end", phone)
        pack.get("pack-item-menu").click()
        expect(page.get_by_text("Merge into…")).to_be_visible()
        pack.shot(f"{tag}-menu")
        page.keyboard.press("Escape")

        pack.get("pack-review").click()
        expect(pack.get("pack-plan")).to_contain_text("Add 3 items")
        check(pack, f"{tag}-review", phone)
        pack.get("pack-write").click()
        expect(pack.get("pack-write")).to_contain_text("Press again")
        pack.shot(f"{tag}-armed")

        fake.fail_next("POST", "/items", "400")
        pack.get("pack-review").click()
        write = pack.get("pack-write")
        write.click()
        write.click()
        pack.wait(bid, lambda b: b["state"] == "partial", 25_000)
        expect(pack.get("pack-retry")).to_be_visible()
        pack.get("pack-added").evaluate("(e) => e.scrollIntoView()")
        check(pack, f"{tag}-partial", phone)

        pack.open("live")
        expect(pack.get("pack-live-title")).to_contain_text("Meeting room")
        check(pack, f"{tag}-live", phone)
