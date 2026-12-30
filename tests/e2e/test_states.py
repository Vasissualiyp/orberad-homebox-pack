"""The states a person can meet: nothing set up, Homebox away, offline, a doubtful write."""

from __future__ import annotations

import re

import pytest
from playwright.sync_api import expect

from browsing import app_page, item
from served import models_config

pytestmark = pytest.mark.e2e


def test_homebox_not_set_up(chromium, fake):
    with app_page(chromium, fake) as pack:
        bid = pack.web.named("USB adapter")
        # the plugin homebox looks for its token at each call: without it, it is not set up
        (pack.web.home / "homebox-token").unlink()
        pack.watch.allow("status of 503")
        pack.open()
        expect(pack.get("pack-setup")).to_have_text("Homebox is not set up.")
        expect(pack.get("pack-new")).to_have_count(0)
        pack.get(f"pack-row-{bid}").click()
        expect(pack.get("pack-setup")).to_be_visible()
        expect(pack.get("pack-review")).to_be_disabled()
        expect(pack.page.get_by_text("Review is not possible")).to_be_visible()
        pack.name(bid, "i1", "USB adapter, dented")
        pack.shot("phone-light-not-set-up")


def test_homebox_does_not_answer(chromium, fake):
    with app_page(chromium, fake) as pack:
        bid = pack.web.named("USB adapter")
        fake.close()
        pack.watch.allow("status of 50")
        pack.open_batch(bid)
        expect(pack.get("pack-tags-error")).to_have_text("Tags cannot be loaded.")
        pack.name(bid, "i1", "USB adapter, dented")
        pack.get("pack-review").click()
        expect(pack.get("pack-review-note")).to_contain_text("Review failed")
        assert pack.web.batch(bid)["state"] == "open"
        pack.shot("phone-light-away")


def test_no_models(chromium, fake):
    with app_page(chromium, fake) as pack:
        pack.open()
        expect(pack.get("pack-models")).to_have_text(
            "No picture model is set up. Everything works by hand."
        )
        bid = pack.web.named("USB adapter")
        pack.open_batch(bid)
        expect(pack.get("pack-ai")).to_have_count(0)
        expect(pack.get("pack-fill")).to_have_count(0)
        pack.get("pack-note").fill("Edit: ten of them")
        pack.get("pack-words").click()
        pack.wait(bid, lambda b: item(b, "i1")["description"] == "Edit: ten of them")
        assert item(pack.web.batch(bid), "i1")["name"] == "USB adapter"
        pack.shot("phone-light-words")


def test_offline_photos_wait_and_are_sent(chromium, fake):
    with app_page(chromium, fake) as pack:
        bid = pack.web.new_batch()
        pack.open_batch(bid)
        pack.watch.allow("ERR_INTERNET_DISCONNECTED")
        pack.page.context.set_offline(True)
        pack.shoot(2)
        expect(pack.get("pack-offline")).to_have_text("Offline. 2 photos wait on this page.")
        pack.shot("phone-light-offline")
        asked = pack.page.evaluate(
            """() => {
              const event = new Event('beforeunload', { cancelable: true });
              window.dispatchEvent(event);
              return event.defaultPrevented;
            }"""
        )
        assert asked
        assert pack.page.evaluate("() => localStorage.getItem('homebox-pack')") is None
        pack.page.context.set_offline(False)
        pack.wait(bid, lambda b: len(item(b, "i1")["photos"]) == 2)
        expect(pack.get("pack-queue")).to_have_text("")


def press_write(pack) -> None:
    pack.get("pack-review").click()
    write = pack.get("pack-write")
    write.click()
    write.click()


def test_a_doubtful_write_asks_the_person(chromium, fake, vision):
    with app_page(chromium, fake, models_config(vision)) as pack:
        bid = pack.web.named("Webcam")
        pack.open_batch(bid)
        fake.fail_next("POST", "/items", "cut_before")
        press_write(pack)
        pack.wait(bid, lambda b: b["state"] == "partial", 25_000)
        fake.add("Webcam", quantity=7)
        expect(pack.get("pack-retry")).to_be_visible()
        pack.get("pack-retry").click()
        write = pack.get("pack-write")
        write.click()
        write.click()
        pack.wait(bid, lambda b: item(b, "i1")["status"] == "unsure", 25_000)
        there = pack.get("pack-unsure-there-i1")
        expect(there).to_be_visible()
        expect(pack.get("pack-unsure-new-i1")).to_be_visible()
        pack.shot("phone-light-unsure")
        there.click()
        pack.wait(bid, lambda b: item(b, "i1")["status"] == "written")
        expect(pack.get("pack-added")).to_contain_text("finish it in Homebox")


def test_a_change_closes_the_review(chromium, fake):
    with app_page(chromium, fake) as pack:
        bid = pack.web.named("USB adapter")
        pack.open_batch(bid)
        pack.get("pack-review").click()
        expect(pack.get("pack-plan")).to_be_visible()
        pack.web.op(bid, op="item-set", key="i1", name="Label printer")
        expect(pack.get("pack-plan")).to_have_count(0)
        expect(pack.get("pack-review-note")).to_have_text("The batch changed: review again")
        expect(pack.get("pack-name")).to_have_value("Label printer")
        assert fake.created == []


def test_markup_in_names_stays_text(chromium, fake):
    mark = '<img src=x onerror="window.__ran=1">'
    with app_page(chromium, fake) as pack:
        bid = pack.web.named(mark)
        pack.web.op(bid, op="item-set", key="i1", new_tags=["<b>bold</b>"], description=mark)
        pack.web.op(bid, op="ramble", key="i1", text=mark, mode="replace")
        pack.open_batch(bid)
        pack.get("pack-review").click()
        expect(pack.get("pack-plan")).to_contain_text(mark)
        pack.open()
        expect(pack.get("pack-list")).to_be_visible()
        assert pack.page.evaluate("() => window.__ran === undefined")
        assert pack.page.locator(".pk-page img[onerror], .pk-page b").count() == 0


def test_a_missing_batch_says_so(chromium, fake):
    with app_page(chromium, fake) as pack:
        pack.watch.allow("status of 404")
        pack.open("b/pk-00000000")
        expect(pack.get("pack-error")).to_be_visible()
        pack.get("pack-back").click()
        expect(pack.page).to_have_url(re.compile(r"/app/x/homebox-pack$"))


def test_a_written_batch_that_is_gone_can_still_be_undone(chromium, fake):
    with app_page(chromium, fake) as pack:
        bid = pack.web.named("USB adapter", "Webcam")
        pack.web.write(bid)
        pack.web.wait_state(bid, "done")
        pack.web.ok(f"/batches/{bid}/discard", {"via": "click"})  # as after a day
        pack.watch.allow("status of 404")
        pack.open()
        pack.get(f"pack-past-{bid}").click()
        expect(pack.get("pack-past")).to_contain_text("Webcam")
        pack.shot("phone-light-past")
        pack.get("pack-undo-all").click()
        sure = pack.get("pack-undo-all-confirm")
        sure.click()
        sure.click()
        expect(pack.get("pack-past")).to_contain_text("Webcam · undone")
        assert fake.created == [] and len(fake.deleted) == 2
