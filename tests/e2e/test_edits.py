"""What a person types, taps and skips is not lost, whatever the connection or a change does."""

from __future__ import annotations

import pytest
from playwright.sync_api import expect

from browsing import app_page, item
from fake_homebox import LOC, TAG
from served import models_config

pytestmark = pytest.mark.e2e


def test_text_typed_while_offline_is_sent_later(chromium, fake):
    with app_page(chromium, fake) as pack:
        bid = pack.web.named("USB adapter")
        pack.open_batch(bid)
        pack.watch.allow("ERR_INTERNET_DISCONNECTED")
        pack.page.context.set_offline(True)
        pack.get("pack-name").fill("Label printer")
        pack.get("pack-note").fill("has a dent")
        pack.get("pack-note").blur()
        expect(pack.page.locator("[role=alert], .toast").first).to_be_visible()
        expect(pack.get("pack-name")).to_have_value("Label printer")
        pack.page.context.set_offline(False)
        pack.wait(bid, lambda b: item(b, "i1")["name"] == "Label printer")
        pack.wait(bid, lambda b: item(b, "i1").get("ramble") == "has a dent")


def test_a_photo_taken_before_the_batch_is_there_is_kept(chromium, fake):
    with app_page(chromium, fake) as pack:
        bid = pack.web.new_batch()
        held = []

        def hold(route):
            held.append(route)

        pack.page.route(f"**/batches/{bid}", hold)
        pack.open(f"b/{bid}")
        expect(pack.get("pack-shoot-btn")).to_be_disabled()
        pack.shoot(1)
        for route in held:
            route.continue_()
        pack.page.unroute(f"**/batches/{bid}")
        pack.wait(bid, lambda b: b["items"] and len(item(b, "i1")["photos"]) == 1)
        expect(pack.get("pack-shoot-btn")).to_be_enabled()


def test_two_quick_taps_choose_two_tags(chromium, fake):
    with app_page(chromium, fake) as pack:
        bid = pack.web.named("USB adapter")
        pack.open_batch(bid)
        expect(pack.get(f"pack-chip-{TAG['felt']}")).to_be_visible()
        pack.page.evaluate(
            """(ids) => ids.forEach((id) =>
              document.querySelector(`[data-testid="pack-chip-${id}"]`).click())""",
            [TAG["felt"], TAG["cables"]],
        )
        pack.wait(bid, lambda b: len(item(b, "i1")["tags"]) == 2)


def test_a_refused_item_is_skipped_to_finish_the_batch(chromium, fake):
    with app_page(chromium, fake) as pack:
        bid = pack.web.named("USB adapter", "Webcam")
        fake.fail_next("POST", "/items", "400")
        pack.web.write(bid)
        pack.web.wait_state(bid, "partial")
        pack.open_batch(bid)
        pack.get("pack-item-i1").click()
        pack.get("pack-item-menu").click()
        expect(pack.page.get_by_text("Merge into…")).to_have_count(0)
        pack.page.get_by_text("Skip", exact=True).click()
        pack.wait(bid, lambda b: b["state"] == "done")
        assert len(fake.created) == 1


def test_a_change_leaves_the_open_places_open(chromium, fake):
    with app_page(chromium, fake) as pack:
        pack.open()
        pack.get("pack-new").click()
        pack.get("pack-search").fill("Crate")
        expect(pack.get(f"pack-loc-{LOC['Crate Eight']}")).to_be_visible()
        bid = pack.web.new_batch()
        expect(pack.get(f"pack-row-{bid}")).to_be_visible()
        expect(pack.get("pack-search")).to_have_value("Crate")


def test_after_a_restart_with_another_server_nothing_is_sent_unseen(chromium, fake, text):
    """The page is open, the server starts again and the notes would go elsewhere now."""
    with app_page(chromium, fake, models_config(None, text)) as pack:
        bid = pack.web.named("USB adapter")
        pack.web.op(bid, op="ramble", key="i1", text="has a dent", mode="replace")
        pack.open_batch(bid)
        expect(pack.get("pack-fill-where")).to_contain_text("the computer that runs agentctl")
        pack.watch.allow("status of 409")

        def as_if_elsewhere(route):
            body = {**route.request.post_data_json, "to": "models.example.com"}
            route.continue_(post_data=body)

        pack.page.route("**/fill", as_if_elsewhere)
        pack.get("pack-fill").click()
        expect(pack.page.get_by_text("another place now")).to_be_visible()
        assert text.requests == []
