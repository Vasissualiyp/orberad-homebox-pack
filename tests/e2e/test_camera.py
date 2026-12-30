"""The camera view, in a Chromium of its own with a made-up camera, and what happens when the
camera is refused."""

from __future__ import annotations

import pytest
from playwright.sync_api import expect, sync_playwright

from browsing import app_page, item, launch, pictures

pytestmark = pytest.mark.e2e

_WATCH = """(() => {
  window.__tracks = [];
  const devices = navigator.mediaDevices;
  if (!devices) return;
  const real = devices.getUserMedia.bind(devices);
  devices.getUserMedia = async (wanted) => {
    const stream = await real(wanted);
    window.__tracks.push(...stream.getTracks());
    return stream;
  };
})();"""

_LIVE = "() => window.__tracks.filter((t) => t.readyState === 'live').length"


def test_shutter_next_done(fake):
    with sync_playwright() as driver:
        chromium = launch(
            driver, "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"
        )
        try:
            with app_page(chromium, fake, grant=("camera",)) as pack:
                bid = pack.web.new_batch()
                pack.page.add_init_script(_WATCH)
                pack.open_batch(bid)
                pack.get("pack-shoot-btn").click()
                view = pack.get("pack-camera")
                expect(view).to_be_visible()
                video = pack.page.locator("video")
                for _ in range(100):
                    if video.evaluate("(v) => v.videoWidth > 0"):
                        break
                    pack.page.wait_for_timeout(100)
                pack.get("pack-camera-shutter").click()
                expect(view).to_contain_text("1 taken")
                pack.wait(bid, lambda b: len(item(b, "i1")["photos"]) == 1)
                pack.get("pack-camera-next").click()
                expect(view).to_contain_text("Item 2 · 0 taken")
                pack.get("pack-camera-shutter").click()
                pack.wait(bid, lambda b: len(b["items"]) == 2 and len(item(b, "i2")["photos"]) == 1)
                pack.shot("phone-light-camera")
                assert pack.page.evaluate(_LIVE) == 1
                pack.get("pack-camera-done").click()
                expect(view).to_have_count(0)
                assert pack.page.evaluate(_LIVE) == 0

                # leaving the screen lets the camera go too
                pack.get("pack-shoot-btn").click()
                expect(view).to_be_visible()
                pack.get("pack-back").evaluate("(e) => e.click()")
                expect(pack.get("pack-list")).to_be_visible()
                assert pack.page.evaluate(_LIVE) == 0
        finally:
            chromium.close()


def test_a_refused_camera_falls_back_to_the_phone(chromium, fake):
    refuse = """navigator.mediaDevices.getUserMedia = () =>
      Promise.reject(new DOMException('no', 'NotAllowedError'));"""
    with app_page(chromium, fake) as pack:
        bid = pack.web.new_batch()
        pack.page.add_init_script(refuse)
        pack.open_batch(bid)
        with pack.page.expect_file_chooser() as chosen:
            pack.get("pack-shoot-btn").click()
        chosen.value.set_files(pictures(pack.page, 1))
        pack.wait(bid, lambda b: len(item(b, "i1")["photos"]) == 1)
        expect(pack.get("pack-camera")).to_have_count(0)
