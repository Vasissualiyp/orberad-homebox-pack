"""The model servers of the settings, checked.

Addresses and keys come from the config file only. Problem texts name a setting and what is wrong
with it, never its value.
"""

from __future__ import annotations

import math
import os
import re
import stat
import unicodedata
import urllib.parse
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from orberad_homebox_pack import providers

MAX_KEY_BYTES = 4096
TIMEOUT_S = 60.0
SIDES = ("vision", "text")
_CLOUD = re.compile(r":cloud|-cloud(?![a-z0-9])")


@dataclass(frozen=True)
class Endpoint:
    url: str
    model: str
    key: str | None
    timeout_s: float
    provider: str = "custom"

    def __repr__(self) -> str:  # neither the address nor the key belongs in a log
        return f"Endpoint(timeout_s={self.timeout_s})"


@dataclass(frozen=True)
class ModelConfig:
    vision: Endpoint | None = None
    text: Endpoint | None = None
    problems: tuple[str, ...] = ()
    vision_provider: str = ""
    text_provider: str = ""

    def problem(self, side: str) -> str:
        return "; ".join(p for p in self.problems if p.startswith(side + "_"))


def one_line(value: str) -> bool:
    """No control characters, line breaks or lone surrogates."""
    return all(unicodedata.category(c) not in ("Cc", "Cs", "Zl", "Zp") for c in value)


def valid_url(url: str) -> bool:
    if not isinstance(url, str) or not url or not url.isascii() or not url.isprintable():
        return False
    if any(c in url for c in " ?#\\"):
        return False
    try:
        parts = urllib.parse.urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    if parts.scheme not in ("http", "https") or not parts.hostname or port == 0:
        return False
    return "@" not in parts.netloc


def is_loopback(url: str) -> bool:
    return providers.destination(url)[1] == "here"


def _read_key_file(file: str) -> tuple[str, str | None]:
    if not os.path.isabs(file):
        return "", "the key file path must be absolute"
    try:
        # O_NONBLOCK: a pipe under that name must not hang the start.
        fd = os.open(file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except (OSError, ValueError):
        return "", "the key file cannot be opened (missing, or a symlink)"
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            return "", "the key file is not a regular file"
        if info.st_uid != os.geteuid():
            return "", "the key file belongs to another user"
        if info.st_mode & 0o077:
            return "", "the key file must not be open to group or others (use mode 0600)"
        if info.st_size > MAX_KEY_BYTES:
            return "", "the key file is larger than 4 KB"
        data = os.read(fd, MAX_KEY_BYTES)
    except OSError:
        return "", "the key file cannot be read"
    finally:
        os.close(fd)
    key = data.decode("utf-8", "replace").strip()
    if not key:
        return "", "the key file is empty"
    if not key.isascii() or not key.isprintable() or " " in key:
        return "", "the key has characters a header cannot carry"
    return key, None


class _Refused(Exception):
    """A server that stays off, with the text that says why."""


def _text(section: Mapping[str, Any], name: str, length: int = 2048) -> str:
    value = section.get(name, "")
    if not isinstance(value, str) or len(value) > length or not one_line(value):
        raise _Refused(f"{name} is not a valid value")
    return value


def _key(section, side: str) -> str | None:
    file = _text(section, f"{side}_key_file")
    if not file:
        return None
    key, problem = _read_key_file(file)
    if problem:
        raise _Refused(f"{side}_key_file: {problem}")
    return key


def _address(section, side: str, preset, key: str | None) -> str:
    name = f"{side}_url"
    url = _text(section, name) or preset.base
    if not url:
        raise _Refused(f"{name} is not set")
    if not valid_url(url):
        raise _Refused(f"{name} is not a valid URL")
    allow = section.get(f"{side}_allow_http", False)
    if not isinstance(allow, bool):
        raise _Refused(f"{side}_allow_http is not true or false")
    if url.lower().startswith("http:") and not is_loopback(url):
        if key is not None:
            raise _Refused(f"{name}: a key is never sent over plain http to another machine")
        if not allow:
            raise _Refused(
                f"{name} is plain http to another machine: set {side}_allow_http to allow it"
            )
    return url.rstrip("/")


def _model(section, side: str, preset, url: str) -> str:
    name = f"{side}_model"
    model = _text(section, name, 200)
    if not model:
        raise _Refused(f"{name} is not set")
    # also behind `custom`: an Ollama of your own answers that kind of request too
    own = preset.shape == "ollama" or providers.destination(url)[1] != "outside"
    if own and _CLOUD.search(model.lower()):
        raise _Refused(f"{name} names a cloud model, which a local Ollama sends to the internet")
    return model


def _timeout(section, side: str) -> float:
    value = section.get(f"{side}_timeout_s", TIMEOUT_S)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or math.isnan(value):
        raise _Refused(f"{side}_timeout_s is not a number")
    return float(max(5.0, min(300.0, value)))


def _endpoint(section, side: str, provider: str) -> Endpoint:
    preset = providers.PRESETS[provider]
    key = _key(section, side)
    if key is None and preset.needs_key:
        raise _Refused(f"{side}_provider {provider} needs a key: set {side}_key_file")
    url = _address(section, side, preset, key)
    model = _model(section, side, preset, url)
    return Endpoint(url, model, key, _timeout(section, side), provider)


def load(section: Mapping[str, Any]) -> ModelConfig:
    """`section` is [plugins.homebox-pack] of the config files, never of the Settings page."""
    problems: list[str] = []
    found: dict = {}
    for side in SIDES:
        name = f"{side}_provider"
        provider = section.get(name, "")
        if provider == "":
            continue
        if not isinstance(provider, str) or provider not in providers.PRESETS:
            problems.append(f"{name} must be one of: {', '.join(providers.PRESETS)}")
            continue
        found[name] = provider
        try:
            found[side] = _endpoint(section, side, provider)
        except _Refused as refusal:
            problems.append(str(refusal))
    return ModelConfig(problems=tuple(problems), **found)
