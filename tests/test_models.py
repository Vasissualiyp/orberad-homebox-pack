"""Asking the two shapes of server, and what each failure is called."""

from __future__ import annotations

import base64
import logging

import pytest

import drawn
from orberad_homebox_pack import models
from orberad_homebox_pack.config import Endpoint, ModelConfig
from orberad_homebox_pack.prompts import SCHEMA, VISION_SCHEMA
from orberad_homebox_pack.providers import OPTIONS


@pytest.fixture
def seer(ctx, brains):
    return brains.vision


def use(ctx, fake, provider="custom", side="text", timeout=10.0, key=None):
    endpoint = Endpoint(fake.base, "scribe", key, timeout, provider)
    ctx.models = ModelConfig(**{side: endpoint})


def test_classify_success_and_exact_body(ctx, text, caplog):
    caplog.set_level(logging.DEBUG)
    use(ctx, text, "ollama")
    text.answers = [
        {"name": "SECRET_NAME", "description": "SECRET_DESC", "tags": ["felt"],
         "new_tags": ["supplies"], "quantity": 1, "notes": ""}
    ]  # fmt: skip
    res = models.classify(ctx, "SECRET_NOTE about doorstops", ["Loft", "Crate"], ["felt"])
    assert res == {
        "name": "SECRET_NAME",
        "description": "SECRET_DESC",
        "quantity": 1,
        "tags": ["felt"],
        "new_tags": ["supplies"],
        "notes": "",
        "model": "scribe",
        "source": "llm",
    }
    [body] = text.requests
    assert body["model"] == "scribe" and body["format"] == SCHEMA
    assert body["options"] == OPTIONS and body["keep_alive"] == "30m"
    assert len(body["messages"]) == 2
    assert "SECRET" not in caplog.text


def test_a_picture_goes_once(ctx, text, vision):
    picture = drawn.jpeg()
    use(ctx, vision, side="vision")
    res = models.describe(ctx, picture, "jpg", ["cables"], "a hint")
    assert res["name"] == "Monitor mounting bar" and res["quantity"] == 2
    assert res["model"] == "scribe" and res["source"] == "llm"
    assert base64.b64decode(vision.pictures[0]) == picture
    vision.answers = ["no json at all"]
    with pytest.raises(models.ModelError) as ei:
        models.describe(ctx, picture, "jpg", [], "")
    assert ei.value.code == "bad_answer" and len(vision.requests) == 2  # no repair round

    use(ctx, text, "ollama", side="vision")
    models.describe(ctx, drawn.png(), "png", [], "")
    assert text.requests[-1]["options"]["num_ctx"] == 8192
    assert text.requests[-1]["format"] == VISION_SCHEMA
    assert base64.b64decode(text.pictures[-1]) == drawn.png()


def test_classify_photo_only_without_a_note(ctx, text):
    use(ctx, text, "ollama")
    res = models.classify(ctx, "", ["Crate"], [], photo_hint={"name": "reel", "description": ""})
    assert res["name"] == "Felt doorstop" and len(text.requests) == 1


def test_classify_repairs_once(ctx, text):
    use(ctx, text, "ollama")
    text.answers = ["image data {{{"]
    assert models.classify(ctx, "a doorstop", ["Crate"], [])["name"] == "Felt doorstop"
    assert [len(r["messages"]) for r in text.requests] == [2, 4]
    assert text.requests[1]["messages"][-1]["content"] == models.REPAIR
    text.answers = ["nope", "cannot do"]
    with pytest.raises(models.ModelError) as ei:
        models.classify(ctx, "a doorstop", ["Crate"], [])
    assert ei.value.status == 502 and str(ei.value) == "the model answer cannot be used"
    assert len(text.requests) == 4


@pytest.mark.parametrize(
    ("status", "error", "code"),
    [
        (400, {}, "bad_answer"),
        (401, {}, "refused"),
        (403, {}, "refused"),
        (402, {}, "quota"),
        (404, {}, "model"),
        (429, {"code": "insufficient_quota"}, "quota"),
        (429, {"code": "rate_limit"}, "busy"),
        (500, {}, "bad_answer"),
    ],
)
def test_the_error_table(ctx, text, status, error, code):
    use(ctx, text, "ollama")
    text.status, text.error = status, error
    with pytest.raises(models.ModelError) as ei:
        models.classify(ctx, "a doorstop", [], [])
    assert ei.value.code == code and str(ei.value) == models.CODES[code][1]
    assert len(text.requests) == 1


def test_down_slow_huge_and_redirecting_servers(ctx, text, vision):
    use(ctx, text, "ollama", timeout=0.3)
    text.delay_s = 1.0
    with pytest.raises(models.ModelError) as ei:
        models.classify(ctx, "a doorstop", [], [])
    assert ei.value.code == "timeout" and ei.value.status == 504
    text.delay_s = 0.0
    text.size = 70_000
    with pytest.raises(models.ModelError) as ei:
        models.classify(ctx, "a doorstop", [], [])
    assert ei.value.code == "bad_answer"
    text.size = 0
    text.redirect_to = vision.base + "/chat/completions"
    with pytest.raises(models.ModelError) as ei:
        models.classify(ctx, "a doorstop", [], [])
    assert ei.value.code == "bad_answer" and vision.requests == []
    text.close()
    with pytest.raises(models.ModelError) as ei:
        models.classify(ctx, "a doorstop", [], [])
    assert ei.value.code == "unreachable" and str(ei.value) == "the model server cannot be reached"


def test_not_set_up_and_nothing_to_send(ctx):
    for ask in (
        lambda: models.classify(ctx, "a doorstop", [], []),
        lambda: models.describe(ctx, drawn.jpeg(), "jpg", []),
    ):
        with pytest.raises(models.ModelError) as ei:
            ask()
        assert ei.value.code == "off"
    for empty in ("", "   "):
        with pytest.raises(ValueError):
            models.classify(ctx, empty, [], [])
