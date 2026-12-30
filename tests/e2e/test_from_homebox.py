"""Pack here, on a row of the Homebox page."""

from __future__ import annotations

import pytest
from playwright.sync_api import expect

from browsing import app_page

pytestmark = pytest.mark.e2e


def test_pack_here_opens_the_start_screen_and_makes_nothing(chromium, fake):
    with app_page(chromium, fake) as pack:
        page = pack.page
        page.goto(f"{pack.web.url}app/x/homebox")
        page.get_by_test_id("homebox-search").fill("Crate Seven")
        page.get_by_role("button", name="Actions for Crate Seven").click()
        page.get_by_role("menuitem", name="Pack here").click()
        expect(pack.get("pack-start")).to_be_visible()
        assert pack.web.ok("/batches")["batches"] == []
        pack.get("pack-start").click()
        expect(pack.get("pack-path")).to_contain_text("Crate Seven")
