"""On a desktop: files dropped on the page, and everything the two menus do."""

from __future__ import annotations

import re

import pytest
from agentctl_core.testing import browser
from playwright.sync_api import expect

from browsing import app_page, item, pictures

pytestmark = pytest.mark.e2e

_DROP = """async ([sent]) => {
  const transfer = new DataTransfer();
  for (const [name, data] of sent) {
    const bytes = Uint8Array.from(atob(data), (c) => c.charCodeAt(0));
    transfer.items.add(new File([bytes], name, { type: 'image/jpeg' }));
  }
  document.querySelector('.pk-batch').dispatchEvent(
    new DragEvent('drop', { dataTransfer: transfer, bubbles: true, cancelable: true }));
}"""


def drop(pack, n: int) -> None:
    import base64

    sent = [[p["name"], base64.b64encode(p["buffer"]).decode()] for p in pictures(pack.page, n)]
    pack.page.evaluate(_DROP, [sent])


def menu(pack, opener, label: str) -> None:
    opener.click()
    pack.page.get_by_role("menuitem", name=label).click()


def photos(batch: dict) -> list[int]:
    return [len(it["photos"]) for it in batch["items"]]


def test_drop_split_move_merge_reorder_delete(chromium, fake):
    with app_page(chromium, fake, size=browser.DESKTOP) as pack:
        bid = pack.web.new_batch()
        pack.open_batch(bid)
        drop(pack, 3)
        pack.wait(bid, lambda b: photos(b) == [3])
        expect(pack.thumbs()).to_have_count(3)

        second = pack.web.batch(bid)["items"][0]["photos"][1]["pid"]
        menu(pack, pack.get(f"pack-thumb-{second}"), "Make primary")
        pack.wait(bid, lambda b: item(b, "i1")["primary"] == second)
        menu(pack, pack.get(f"pack-thumb-{second}"), "Split into a new item")
        pack.wait(bid, lambda b: photos(b) == [2, 1])

        first = pack.web.batch(bid)["items"][0]["photos"][0]["pid"]
        menu(pack, pack.get(f"pack-thumb-{first}"), "Move to…")
        pack.page.get_by_role("menuitem", name="Item 2").click()
        pack.wait(bid, lambda b: photos(b) == [1, 2])

        menu(pack, pack.get("pack-item-menu"), "Move down")
        found = pack.wait(bid, lambda b: photos(b) == [2, 1])
        keys = [it["key"] for it in found["items"]]
        assert keys[1] == "i1"
        menu(pack, pack.get("pack-item-menu"), "Skip")
        pack.wait(bid, lambda b: item(b, "i1")["skip"])
        expect(pack.get("pack-item-i1")).to_contain_text("skipped")

        menu(pack, pack.get("pack-item-menu"), "Merge into…")
        pack.page.get_by_role("menuitem", name=re.compile("^Item 1")).click()
        pack.wait(bid, lambda b: photos(b) == [3])

        left = pack.web.batch(bid)["items"][0]["photos"][0]["pid"]
        menu(pack, pack.get(f"pack-thumb-{left}"), "Delete")
        pack.wait(bid, lambda b: photos(b) == [2])
        pack.get("pack-next").click()
        pack.wait(bid, lambda b: len(b["items"]) == 2)
        expect(pack.get("pack-edit")).to_contain_text("No photo yet.")
        menu(pack, pack.get("pack-item-menu"), "Delete")
        pack.wait(bid, lambda b: len(b["items"]) == 1)

        pack.get("pack-discard").click()
        pack.page.get_by_role("button", name="Discard").last.click()
        expect(pack.get("pack-list")).to_contain_text("No batches.")
        assert fake.writes == []
