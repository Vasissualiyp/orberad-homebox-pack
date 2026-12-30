"""A whole run on a phone: pick a place, photograph, name, review, write, undo."""

from __future__ import annotations

import pytest
from playwright.sync_api import expect

from browsing import app_page, item
from fake_homebox import LOC, TAG
from served import models_config

pytestmark = pytest.mark.e2e


def test_two_items_are_packed_written_and_undone(chromium, fake, vision, text):
    with app_page(chromium, fake, models_config(vision, text)) as pack:
        page = pack.page
        pack.open()
        expect(pack.get("pack-list")).to_be_visible()
        bid = pack.start(LOC["Crate Seven"])
        expect(pack.get("pack-path")).to_contain_text("Crate Seven")

        pack.shoot(2)
        pack.wait(bid, lambda b: len(item(b, "i1")["photos"]) == 2)
        pack.get("pack-next").click()
        pack.wait(bid, lambda b: b["cur"] == "i2")
        pack.shoot(1, start=2)
        found = pack.wait(bid, lambda b: len(b["items"]) == 2 and len(item(b, "i2")["photos"]) == 1)
        assert [len(it["photos"]) for it in found["items"]] == [2, 1]
        expect(pack.thumbs()).to_have_count(1)

        pack.name(bid, "i1", "USB adapter")
        chip = pack.get(f"pack-chip-{TAG['felt']}")
        chip.click()
        pack.wait(bid, lambda b: item(b, "i1")["tags"] == [TAG["felt"]])
        expect(chip).to_have_attribute("aria-pressed", "true")
        expect(pack.thumbs()).to_have_count(2)

        # the second item is filled by the picture model
        pack.get("pack-item-i2").click()
        expect(pack.get("pack-describe-where")).to_contain_text("the computer that runs agentctl")
        pack.get("pack-ai").click()
        pack.wait(bid, lambda b: item(b, "i2")["name"] == "Monitor mounting bar")
        expect(pack.get("pack-name")).to_have_value("Monitor mounting bar")

        pack.get("pack-note").fill("six cables, one is new")
        expect(pack.get("pack-fill-where")).to_contain_text("Sends this note")
        pack.get("pack-note").blur()
        pack.wait(bid, lambda b: item(b, "i2").get("ramble") == "six cables, one is new")

        pack.get("pack-review").click()
        plan = pack.get("pack-plan")
        expect(plan).to_contain_text("Add 2 items")
        expect(plan).to_contain_text("Crate Seven")
        expect(plan).to_contain_text("USB adapter")
        expect(plan).to_contain_text("Monitor mounting bar")
        write = pack.get("pack-write")
        write.click()
        expect(write).to_contain_text("Press again to write 2 items")
        assert fake.created == []  # the first press only arms it
        write.click()
        found = pack.wait(bid, lambda b: b["state"] == "done", 25_000)
        assert [it["status"] for it in found["items"]] == ["written", "written"]
        names = [fake.items[made]["name"] for made in fake.created]
        assert sorted(names) == ["Monitor mounting bar", "USB adapter"]
        expect(pack.get("pack-added")).to_contain_text("USB adapter · 2 photos")
        assert page.evaluate("() => Object.keys(sessionStorage).length") == 0

        pack.get("pack-undo-all").click()
        sure = pack.get("pack-undo-all-confirm")
        expect(sure).to_contain_text("Delete 2 items")
        sure.click()
        expect(sure).to_contain_text("Press again")
        assert fake.deleted == []
        sure.click()
        expect(pack.get("pack-added")).to_contain_text("undone")
        for _ in range(100):
            if len(fake.deleted) == 2:
                break
            page.wait_for_timeout(100)
        assert len(fake.deleted) == 2 and fake.created == []
        assert pack.sideways() <= 0
