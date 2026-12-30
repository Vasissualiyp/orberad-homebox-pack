"""The microphone of the plugin voice beside the note."""

from __future__ import annotations

import pytest
from playwright.sync_api import expect, sync_playwright

from browsing import app_page, item, launch
from conftest import NEEDS_VOICE, VOICE

pytestmark = pytest.mark.e2e


def test_dictation_goes_into_the_note(fake):
    if VOICE is None:
        pytest.skip(NEEDS_VOICE)
    from orberad_voice.testing import FakeSpeechServer

    with FakeSpeechServer() as speech, sync_playwright() as driver:
        chromium = launch(
            driver, "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"
        )
        try:
            config = {"stt_url": speech.url_stt}
            with app_page(
                chromium, fake, trees=(VOICE,), grant=("microphone",), sections={"voice": config}
            ) as pack:
                bid = pack.web.named("USB adapter")
                pack.open_batch(bid)
                expect(pack.get("pack-note-speech")).to_contain_text("Dictation is sent to")
                mic = pack.page.locator(".pk-mic .voice-mic")
                mic.click()
                expect(mic).to_have_attribute("aria-pressed", "true")
                pack.page.wait_for_timeout(1500)
                mic.click()
                pack.wait(bid, lambda b: item(b, "i1").get("ramble"))
                expect(pack.get("pack-note")).not_to_have_value("")
                pack.get("pack-note").scroll_into_view_if_needed()
                assert pack.get("pack-note").bounding_box()["width"] > 200
                pack.shot("phone-light-voice")
        finally:
            chromium.close()
