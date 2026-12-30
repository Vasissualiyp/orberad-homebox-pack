"""Where a picture or a note can be processed: a server of your own, or a hosted provider.

A preset is an address and a shape of request. This module builds each shape's request and reads
its answer. Nothing here falls back from one service to another.
"""

from __future__ import annotations

import base64
import ipaddress
import json
import re
import urllib.parse
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

# read on phones and other computers too: "this computer" would name the wrong one there
HERE = "the computer that runs agentctl"
NEARBY = "your own network"
OPTIONS = {"temperature": 0.2, "num_ctx": 4096, "num_predict": 400}
PICTURE_CTX = 8192
KEEP_ALIVE = "30m"
ANSWER_TOKENS = 2000


@dataclass(frozen=True)
class Preset:
    name: str  # for people
    base: str  # "" = the person must give vision_url / text_url
    shape: str  # "openai" | "ollama"
    needs_key: bool
    limit_field: str = "max_tokens"


PRESETS = {
    "openai": Preset(
        "OpenAI", "https://api.openai.com/v1", "openai", True, "max_completion_tokens"
    ),
    "openrouter": Preset("OpenRouter", "https://openrouter.ai/api/v1", "openai", True),
    "mistral": Preset("Mistral", "https://api.mistral.ai/v1", "openai", True),
    "gemini": Preset(
        "Gemini", "https://generativelanguage.googleapis.com/v1beta/openai", "openai", True
    ),
    "ollama": Preset("Ollama", "", "ollama", False),
    "custom": Preset("your own server", "", "openai", False),
}


def destination(url: str) -> tuple[str, str]:
    """(words, "here" | "network" | "outside"): where a request to `url` goes, as far as the
    address itself tells. A name is never looked up, so an unknown one counts as outside."""
    host = urllib.parse.urlsplit(url).hostname or ""
    if host == "localhost":
        return HERE, "here"
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        for preset in PRESETS.values():
            if preset.base and urllib.parse.urlsplit(preset.base).hostname == host:
                return f"{preset.name} ({host})", "outside"
        return host, "outside"
    address = getattr(address, "ipv4_mapped", None) or address
    if address.is_loopback:
        return HERE, "here"
    if address.is_global:
        return host, "outside"
    return f"{NEARBY} ({host})", "network"


def _data_url(image: bytes) -> str:
    kind = "png" if image.startswith(b"\x89PNG") else "jpeg"
    return f"data:image/{kind};base64," + base64.b64encode(image).decode("ascii")


def _openai_request(endpoint, messages: list, image: bytes | None) -> tuple[str, dict]:
    preset = PRESETS[endpoint.provider]
    if image is not None:
        last = messages[-1]
        content = [
            {"type": "text", "text": last["content"]},
            {"type": "image_url", "image_url": {"url": _data_url(image)}},
        ]
        messages = [*messages[:-1], {**last, "content": content}]
    body = {
        "model": endpoint.model,
        "messages": messages,
        "stream": False,
        preset.limit_field: ANSWER_TOKENS,
    }
    if endpoint.provider != "openai":  # its current models take no other temperature
        body["temperature"] = OPTIONS["temperature"]
    return endpoint.url + "/chat/completions", body


def _ollama_request(endpoint, messages: list, image, schema) -> tuple[str, dict]:
    options = dict(OPTIONS)
    if image is not None:
        options["num_ctx"] = PICTURE_CTX
        last = messages[-1]
        picture = base64.b64encode(image).decode("ascii")
        messages = [*messages[:-1], {**last, "images": [picture]}]
    body = {
        "model": endpoint.model,
        "messages": messages,
        "stream": False,
        "think": False,
        "format": schema,
        "options": options,
        "keep_alive": KEEP_ALIVE,
    }
    return endpoint.url + "/api/chat", body


def request_for(endpoint, messages: list, image=None, schema=None) -> tuple[str, bytes, dict]:
    """(url, body, headers) of one request to `endpoint`."""
    if PRESETS[endpoint.provider].shape == "ollama":
        url, body = _ollama_request(endpoint, messages, image, schema)
    else:
        url, body = _openai_request(endpoint, messages, image)
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if endpoint.key:
        headers["Authorization"] = f"Bearer {endpoint.key}"
    return url, json.dumps(body, ensure_ascii=False).encode("utf-8"), headers


def text_of(shape: str, answer: Any) -> str:
    """The model's words in a parsed answer; raises KeyError, IndexError or TypeError."""
    if shape == "ollama":
        content = answer["message"]["content"]
    else:
        content = answer["choices"][0]["message"]["content"]
        if isinstance(content, list):
            content = "".join(
                part["text"]
                for part in content
                if isinstance(part, Mapping) and isinstance(part.get("text"), str)
            )
    if not isinstance(content, str):
        raise TypeError("no text")
    return content


_SPENT = re.compile(r"credit|quota|spend|usage[_ ]limit|generation[_ ]limit")


def _error_codes(body: bytes) -> str:
    try:
        found = json.loads(body)
    except (ValueError, RecursionError):
        return ""
    if not isinstance(found, Mapping):
        return ""
    inner = found.get("error", found.get("detail", found))
    if not isinstance(inner, Mapping):
        return ""
    return " ".join(
        str(inner[k]) for k in ("code", "type") if isinstance(inner.get(k), str)
    ).lower()


def refusal(status: int, body: bytes) -> str:
    """The error code for an answer that is not the wanted one. The server's words only choose
    the code: they go no further."""
    if status in (401, 403):
        return "refused"
    if status == 402:
        return "quota"
    if status == 429:
        return "quota" if _SPENT.search(_error_codes(body)) else "busy"
    if status == 404:
        return "model"
    return "bad_answer"
