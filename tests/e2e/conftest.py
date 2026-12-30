"""One Chromium for the browser tests of a module."""

from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import sync_playwright

from browsing import launch


@pytest.fixture(scope="module")
def chromium():
    with sync_playwright() as driver:
        found = launch(driver)
        try:
            yield found
        finally:
            found.close()
