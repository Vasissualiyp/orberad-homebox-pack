"""Where a request goes, in words that a person understands."""

from __future__ import annotations

import pytest

from orberad_homebox_pack import providers
from orberad_homebox_pack.config import Endpoint, ModelConfig
from orberad_homebox_pack.schema import server_schema
from orberad_homebox_pack.service import _dest


@pytest.mark.parametrize(
    ("url", "words", "where"),
    [
        ("http://127.0.0.1:1", providers.HERE, "here"),
        ("http://[::1]:1", providers.HERE, "here"),
        ("http://localhost:1", providers.HERE, "here"),
        ("http://192.0.2.7:1", "your own network (192.0.2.7)", "network"),
        ("http://8.8.8.8", "8.8.8.8", "outside"),
        ("https://api.openai.com/v1", "OpenAI (api.openai.com)", "outside"),
        ("https://models.example.com", "models.example.com", "outside"),
        ("http://box1:11434", "box1", "outside"),
    ],
)
def test_where_a_request_goes_in_words(url, words, where):
    assert providers.destination(url) == (words, where)


def test_a_state_holds_the_words_and_never_the_address(ctx):
    address = "http://192.0.2.7:8080/v1"
    ctx.models = ModelConfig(
        vision=Endpoint(address, "m", "k-secret", 5, "custom"),
        problems=("text_model is not set",),
        vision_provider="custom",
        text_provider="openai",
    )
    assert _dest(ctx, "vision") == {
        "on": True,
        "provider": "custom",
        "destination": "your own network (192.0.2.7)",
        "where": "network",
        "problem": "",
    }
    off = {"on": False, "provider": "openai", "destination": "", "where": ""}
    assert _dest(ctx, "text") == {**off, "problem": "text_model is not set"}


def test_the_settings_page_says_where_things_go():
    def words(section, side):
        return server_schema(section)["properties"][f"{side}_provider"]["description"]

    assert words({}, "vision").startswith("No picture model: nothing is sent.")
    assert words({}, "text").startswith("No text model: nothing is sent.")
    local = {"vision_provider": "ollama", "vision_url": "http://127.0.0.1:11434"}
    assert words(local, "vision").startswith(
        "Photos and your tag names stay on the computer that runs Orberad."
    )
    assert words({"text_provider": "mistral"}, "text").startswith(
        "Notes, places and your tag names go to Mistral (api.mistral.ai)."
    )
    broken = {"text_provider": "custom", "text_url": "nonsense"}
    assert words(broken, "text").startswith("No text model")
