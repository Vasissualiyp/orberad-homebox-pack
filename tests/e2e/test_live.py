"""The live page follows the newest quick batch and takes photos for it."""

from __future__ import annotations

import pytest
from playwright.sync_api import expect

from browsing import app_page, item, pictures
from fake_homebox import LOC

pytestmark = pytest.mark.e2e


def test_live_page_follows_the_quick_batch_and_takes_a_photo(chromium, fake):
    with app_page(chromium, fake) as pack:
        pack.open()
        pack.get("pack-live-link").click()
        expect(pack.get("pack-live-title")).to_have_text("Waiting for a quick batch…")
        expect(pack.get("pack-live-shoot-btn")).to_be_disabled()
        assert pack.web.ok("/batches")["batches"] == []  # looking makes no batch

        body = {"target": {"type": "location", "id": LOC["Crate Eight"]}, "quick": True}
        bid = pack.web.ok("/batches", body)["batch"]["id"]
        expect(pack.get("pack-live-title")).to_have_text("Add to Crate Eight · item 1")
        pack.get("pack-live-shoot").set_input_files(pictures(pack.page, 1)[0])
        pack.wait(bid, lambda b: len(item(b, "i1")["photos"]) == 1)
        assert fake.created == []
        pack.get("pack-live-open").click()
        expect(pack.thumbs()).to_have_count(1)


def test_a_late_answer_does_not_take_the_batch_away_again(chromium, fake):
    with app_page(chromium, fake) as pack:
        held = []

        def hold_the_first(route):
            answer = route.fetch()
            if held:
                route.fulfill(response=answer)
            else:
                held.append((route, answer))

        pack.page.route("**/api/x/homebox-pack/live", hold_the_first)
        pack.open("live")
        for _ in range(100):
            if held:
                break
            pack.page.wait_for_timeout(50)
        assert held[0][1].json()["batch"] is None

        body = {"target": {"type": "location", "id": LOC["Crate Eight"]}, "quick": True}
        bid = pack.web.ok("/batches", body)["batch"]["id"]
        expect(pack.get("pack-live-title")).to_have_text("Add to Crate Eight · item 1")
        route, answer = held[0]
        route.fulfill(response=answer)
        pack.page.wait_for_timeout(300)
        expect(pack.get("pack-live-title")).to_have_text("Add to Crate Eight · item 1")
        pack.get("pack-live-shoot").set_input_files(pictures(pack.page, 1)[0])
        pack.wait(bid, lambda b: len(item(b, "i1")["photos"]) == 1)


def test_a_photo_that_no_batch_can_take_is_told(chromium, fake):
    with app_page(chromium, fake) as pack:
        pack.open("live")
        pack.get("pack-live-shoot").set_input_files(pictures(pack.page, 1)[0])
        expect(pack.page.get_by_text("The photo was not kept")).to_be_visible()
