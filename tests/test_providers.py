"""Each provider's request, its answer and where it goes."""

from __future__ import annotations

import json

import pytest

import drawn
from orberad_homebox_pack import providers
from orberad_homebox_pack.config import Endpoint

MESSAGES = [{"role": "system", "content": "be brief"}, {"role": "user", "content": "{}"}]


def request(provider, url="https://models.example.com/v1", key="k-1", **kwargs):
    endpoint = Endpoint(url, "m", key, 10, provider)
    url, body, headers = providers.request_for(endpoint, MESSAGES, **kwargs)
    return url, json.loads(body), headers


def test_openai_takes_its_own_limit_field_and_no_temperature():
    url, body, headers = request("openai")
    assert url == "https://models.example.com/v1/chat/completions"
    assert body == {
        "model": "m",
        "messages": MESSAGES,
        "stream": False,
        "max_completion_tokens": 2000,
    }
    assert headers["Authorization"] == "Bearer k-1"


@pytest.mark.parametrize("provider", ["openrouter", "mistral", "gemini", "custom"])
def test_the_openai_shape(provider):
    _url, body, headers = request(provider, key=None, image=drawn.png(), schema={"type": "object"})
    assert body["max_tokens"] == 2000 and body["temperature"] == 0.2
    assert "response_format" not in body and "Authorization" not in headers
    text, image = body["messages"][1]["content"]
    assert text == {"type": "text", "text": "{}"}
    assert image["image_url"]["url"].startswith("data:image/png;base64,")
    assert MESSAGES[1]["content"] == "{}"  # the caller's messages are not changed
    _url, body, _headers = request(provider, image=drawn.jpeg())
    assert body["messages"][1]["content"][1]["image_url"]["url"].startswith("data:image/jpeg;")


def test_the_ollama_shape():
    url, body, _headers = request("ollama", url="http://box1:11434", schema={"type": "object"})
    assert url == "http://box1:11434/api/chat"
    assert body["think"] is False and body["format"] == {"type": "object"}
    assert body["options"] == {"temperature": 0.2, "num_ctx": 4096, "num_predict": 400}
    _url, body, _headers = request("ollama", image=drawn.jpeg(), schema={})
    assert body["options"]["num_ctx"] == 8192 and len(body["messages"][1]["images"]) == 1


def test_the_text_of_an_answer():
    assert providers.text_of("openai", {"choices": [{"message": {"content": "a"}}]}) == "a"
    parts = [{"type": "text", "text": "a"}, {"type": "other"}, {"type": "text", "text": "b"}]
    assert providers.text_of("openai", {"choices": [{"message": {"content": parts}}]}) == "ab"
    assert providers.text_of("ollama", {"message": {"content": "c"}}) == "c"
    for shape, wrong in (("openai", {}), ("openai", {"choices": []}), ("ollama", {"message": 1})):
        with pytest.raises((KeyError, IndexError, TypeError)):
            providers.text_of(shape, wrong)
