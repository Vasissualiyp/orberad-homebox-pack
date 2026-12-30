"""Ask a model: describe a picture, or turn a note into the fields of an item.

Neither tries another server. Nothing of the picture, the note or the answer is logged.
"""

from __future__ import annotations

import http.client
import json

from orberad_homebox_pack import nethttp, providers
from orberad_homebox_pack.answers import ANSWER_MAX, parse_answer
from orberad_homebox_pack.prompts import (
    SCHEMA,
    VISION_SCHEMA,
    build_messages,
    build_vision_messages,
)

REPAIR = "Answer again with only the JSON object for the schema."

# code -> (HTTP status, what people read)
CODES = {
    "off": (409, "no model is set up"),
    "refused": (502, "the model server refused the key"),
    "quota": (429, "the model account has no credit left"),
    "model": (502, "the model server does not know this model"),
    "busy": (429, "the model server is busy: try again later"),
    "timeout": (504, "the model did not answer in time"),
    "unreachable": (502, "the model server cannot be reached"),
    "bad_answer": (502, "the model answer cannot be used"),
}


class ModelError(Exception):
    def __init__(self, code: str, message: str | None = None):
        status, text = CODES[code]
        super().__init__(message or text)
        self.status, self.code, self.message = status, code, message or text


def _ask(endpoint, messages: list, image=None, schema=None) -> str:
    url, body, headers = providers.request_for(endpoint, messages, image, schema)
    try:
        answer = nethttp.post(
            url, body, headers, timeout_s=endpoint.timeout_s, max_answer=ANSWER_MAX
        )
    except TimeoutError:
        raise ModelError("timeout") from None
    except nethttp.AnswerTooLarge:
        raise ModelError("bad_answer") from None
    except (OSError, http.client.HTTPException, ValueError):
        raise ModelError("unreachable") from None
    if answer.status != 200:
        raise ModelError(providers.refusal(answer.status, answer.body))
    try:
        shape = providers.PRESETS[endpoint.provider].shape
        return providers.text_of(shape, json.loads(answer.body))
    except (KeyError, IndexError, TypeError, ValueError, RecursionError):
        raise ModelError("bad_answer") from None


def _result(found: dict, endpoint) -> dict:
    return {**found, "model": endpoint.model, "source": "llm"}


def describe(ctx, image: bytes, fmt: str, tag_names: list, hint: str = "") -> dict:
    """The picture is sent once: no repair round, which would send it again."""
    endpoint = ctx.models.vision
    if endpoint is None:
        raise ModelError("off", "no picture model is set up")
    if fmt not in ("jpg", "png"):
        raise ModelError("bad_answer", "this picture cannot be sent")
    messages = build_vision_messages(tag_names, hint)
    content = _ask(endpoint, messages, image=image, schema=VISION_SCHEMA)
    found = parse_answer(content, tag_names)
    if found is None:
        raise ModelError("bad_answer")
    found["quantity"] = found["quantity"] or 1
    return _result(found, endpoint)


def classify(ctx, ramble, path, tag_names, photo_hint=None, current=None) -> dict:
    if (not isinstance(ramble, str) or not ramble.strip()) and not photo_hint:
        raise ValueError("nothing to classify")
    endpoint = ctx.models.text
    if endpoint is None:
        raise ModelError("off", "no text model is set up")
    messages = build_messages(ramble, path, tag_names, photo_hint, current)
    content = _ask(endpoint, messages, schema=SCHEMA)
    found = parse_answer(content, tag_names)
    if found is None:
        repair = [
            *messages,
            {"role": "assistant", "content": content},
            {"role": "user", "content": REPAIR},
        ]
        found = parse_answer(_ask(endpoint, repair, schema=SCHEMA), tag_names)
        if found is None:
            raise ModelError("bad_answer")
    return _result(found, endpoint)
