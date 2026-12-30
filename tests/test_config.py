"""The model servers of the settings."""

from __future__ import annotations

import os

import pytest

from orberad_homebox_pack import config, providers


def load(side="vision", **settings):
    return config.load({f"{side}_{name}": value for name, value in settings.items()})


def custom(**settings):
    return load(provider="custom", url="http://127.0.0.1:8080/v1", model="m", **settings)


def key_file(tmp_path, text="k-123456\n", mode=0o600):
    path = tmp_path / "key"
    path.write_text(text)
    path.chmod(mode)
    return str(path)


def test_nothing_set_is_off_without_problems():
    cfg = config.load({})
    assert cfg.vision is None and cfg.text is None and cfg.problems == ()


def test_the_two_sides_are_read_apart(tmp_path):
    cfg = config.load(
        {
            "vision_provider": "ollama",
            "vision_url": "http://localhost:11434/",
            "vision_model": "seer",
            "text_provider": "openai",
            "text_model": "scribe",
            "text_key_file": key_file(tmp_path),
        }
    )
    assert cfg.problems == ()
    assert cfg.vision.url == "http://localhost:11434" and cfg.vision.timeout_s == 60
    assert cfg.text.url == "https://api.openai.com/v1" and cfg.text.key == "k-123456"
    assert repr(cfg.text) == "Endpoint(timeout_s=60.0)"
    assert "k-123456" not in repr(cfg) and "api.openai.com" not in repr(cfg)


@pytest.mark.parametrize(
    "url",
    [
        "127.0.0.1:8080",
        "ftp://127.0.0.1:8080",
        "http://alice:pw@127.0.0.1:8080",
        "http://127.0.0.1:8080/?q=1",
        "http://127.0.0.1:8080/?",
        "http://127.0.0.1:8080/#part",
        "http:///attic",
        "http://127.0.0.1:8080/ x",
        "http://127.0.0.1:8080/\x01",
        "http://127.0.0.1:0",
        "http://box1.exämple.com",
    ],
)
def test_bad_addresses(url):
    cfg = load(provider="custom", url=url, model="m")
    assert cfg.vision is None
    [problem] = cfg.problems  # a control character is already not a valid value
    assert problem.startswith("vision_url is not a valid ")
    assert url not in cfg.problem("vision")


def test_a_server_needs_an_address_a_model_and_maybe_a_key(tmp_path):
    for settings, problem in (
        ({"provider": "custom", "model": "m"}, "vision_url is not set"),
        ({"provider": "custom", "url": "http://127.0.0.1:1"}, "vision_model is not set"),
        ({"provider": "nope"}, "vision_provider must be one of: openai, openrouter, mistral, "
         "gemini, ollama, custom"),
        ({"provider": "mistral", "model": "m"},
         "vision_provider mistral needs a key: set vision_key_file"),
    ):  # fmt: skip
        cfg = load(**settings)
        assert cfg.vision is None and cfg.problems == (problem,), settings
        assert cfg.problem("vision") == problem and cfg.problem("text") == ""
    cfg = load(
        provider="openrouter",
        model="m",
        key_file=key_file(tmp_path),
        url="https://models.example.com/v1",
    )
    assert cfg.vision.url == "https://models.example.com/v1"


def test_cloud_models_of_a_local_ollama_are_refused():
    for model in ("big:cloud", "big-cloud", "Big:CLOUD"):
        cfg = load(provider="ollama", url="http://127.0.0.1:11434", model=model)
        assert cfg.vision is None and "cloud model" in cfg.problems[0]
        assert model not in cfg.problems[0]
    for url in ("http://localhost:11434/v1", "http://[::ffff:127.0.0.1]:1/v1", "https://192.0.2.7"):
        cfg = load(provider="custom", url=url, model="big:120b-cloud")  # the same server
        assert cfg.vision is None and "cloud model" in cfg.problems[0], url
    outside = load(provider="custom", url="https://models.example.com", model="big-cloud")
    assert outside.vision  # there the page says "outside" anyway
    assert load(provider="custom", url="http://localhost:1", model="soft-cloudy").vision


def test_every_loopback_address_counts_as_this_computer():
    for host in ("localhost", "127.0.0.9", "[::1]", "[::ffff:127.0.0.1]"):
        url = f"http://{host}:8080/v1"
        assert load(provider="custom", url=url, model="m").vision, host
        assert providers.destination(url)[1] == "here"


def test_plain_http_to_another_machine(tmp_path):
    for url in ("http://192.0.2.7:8080", "http://box1:8080"):
        off = load(provider="custom", url=url, model="m")
        assert off.vision is None and "set vision_allow_http" in off.problems[0]
        assert load(provider="custom", url=url, model="m", allow_http=True).vision
        keyed = load(
            provider="custom", url=url, model="m", allow_http=True, key_file=key_file(tmp_path)
        )
        assert keyed.vision is None and "a key is never sent over plain http" in keyed.problems[0]
    assert custom(key_file=key_file(tmp_path)).vision.key == "k-123456"  # loopback
    assert load(provider="custom", url="https://box1", model="m").vision


def test_key_files_that_are_refused(tmp_path):
    good = key_file(tmp_path)
    assert custom(key_file=good).problems == ()
    link = tmp_path / "link"
    link.symlink_to(good)
    pipe = tmp_path / "pipe"
    os.mkfifo(pipe, 0o600)
    for path, why in (
        (str(link), "cannot be opened"),
        (str(pipe), "not a regular file"),
        (str(tmp_path), "not a regular file"),
        (str(tmp_path / "missing"), "cannot be opened"),
        ("~/key", "must be absolute"),
        ("key", "must be absolute"),
    ):
        cfg = custom(key_file=path)
        assert cfg.vision is None and why in cfg.problems[0], path
        assert (
            cfg.problems[0].startswith("vision_key_file: ") and str(tmp_path) not in cfg.problems[0]
        )
    for text, mode, why in (
        ("k\n", 0o644, "open to group or others"),
        ("", 0o600, "empty"),
        ("tape reel", 0o600, "cannot carry"),
        ("k" * 5000, 0o600, "larger than 4 KB"),
    ):
        cfg = custom(key_file=key_file(tmp_path, text, mode))
        assert cfg.vision is None and why in cfg.problems[0]


def test_wrong_types_and_the_timeout_range():
    for name, value in (("url", 5), ("model", ["m"]), ("allow_http", "yes"), ("timeout_s", "9")):
        cfg = load(**{"provider": "custom", "url": "http://127.0.0.1:1", "model": "m", name: value})
        assert cfg.vision is None and len(cfg.problems) == 1
    assert custom(timeout_s=1).vision.timeout_s == 5
    assert custom(timeout_s=1000).vision.timeout_s == 300
