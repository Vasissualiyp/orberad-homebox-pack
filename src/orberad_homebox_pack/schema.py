"""The settings. Servers, addresses, models and key files can be set in the config files only."""

from __future__ import annotations

from typing import Any

from orberad_homebox_pack import config, providers

SIDES = {
    "vision": ("Picture model", "Photos and your tag names", "No picture model: nothing is sent."),
    "text": ("Text model", "Notes, places and your tag names", "No text model: nothing is sent."),
}


def _file(kind: str, default: Any, description: str, **extra: Any) -> dict:
    return {
        "type": kind,
        "default": default,
        "description": description,
        "x-file-only": True,
        "x-restart": True,
        **extra,
    }


def _web(kind: str, default: Any, description: str, **extra: Any) -> dict:
    return {
        "type": kind,
        "default": default,
        "description": description,
        "x-restart": True,
        **extra,
    }


def _server(side: str, title: str) -> dict:
    names = ", ".join(providers.PRESETS)
    return {
        f"{side}_provider": _file("string", "", f"{title}: empty (off) or one of {names}"),
        f"{side}_url": _file("string", "", f"{title}: address, needed for ollama and custom"),
        f"{side}_model": _file("string", "", f"{title}: model name, always needed"),
        f"{side}_key_file": _file(
            "string", "", f"{title}: absolute path of a file with the key (mode 600)"
        ),
        f"{side}_allow_http": _file(
            "boolean", False, f"{title}: allow plain http to another machine"
        ),
        f"{side}_timeout_s": _file(
            "number", config.TIMEOUT_S, f"{title}: seconds to wait", minimum=5, maximum=300
        ),
    }


SCHEMA: dict[str, Any] = {
    "type": "object",
    "title": "Homebox packing",
    "additionalProperties": False,
    "properties": {
        **_server("vision", "Picture model"),
        **_server("text", "Text model"),
        "vision_per_day": _web(
            "integer", 200, "Photos sent to the picture model per day", minimum=0, maximum=1000
        ),
        "text_per_day": _web(
            "integer", 300, "Notes sent to the text model per day", minimum=0, maximum=1000
        ),
        "auto_describe": _web(
            "boolean", False, "Send the first photo of each item to the picture model by itself"
        ),
    },
}


def _where(section, side: str) -> str:
    """Where the set-up server is, from its address alone: nothing is read and nothing checked."""
    preset = providers.PRESETS.get(str(section.get(f"{side}_provider") or ""))
    if preset is None:
        return ""
    url = section.get(f"{side}_url") or preset.base
    if not isinstance(url, str) or not config.valid_url(url):
        return ""
    return providers.destination(url)[0]


def server_schema(section) -> dict[str, Any]:
    """SCHEMA saying where, with these settings, pictures and notes go. Only the descriptions
    depend on `section`: the servers in use are read from the config files in `on_ready`."""
    properties = dict(SCHEMA["properties"])
    for side, (_title, what, off) in SIDES.items():
        words = _where(section, side)
        where = off
        if words:
            verb = "stay on" if words == providers.HERE else "go to"
            where = f"{what} {verb} {words}."
        rule = properties[f"{side}_provider"]
        properties[f"{side}_provider"] = {**rule, "description": f"{where} {rule['description']}"}
    return {**SCHEMA, "properties": properties}
