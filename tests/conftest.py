"""Every test, and this process from the moment it starts, lives in a temporary home.

`homeguard` comes first: it leaves the real home at import and refuses every child process that
has no temporary one. The other plugins that some tests need are found beside this clone, or where
the environment says; this is read at import, because core's isolation clears `ORBERAD_*` for each
test.
"""

import os
from pathlib import Path

import homeguard

TOOL_HOMES = {"CLAUDE_CONFIG_DIR": "claude", "CODEX_HOME": "codex"}
_HOME = Path(os.environ["HOME"])  # homeguard's
os.environ.update({name: str(_HOME / part) for name, part in TOOL_HOMES.items()})
HOME_VARIABLES = ("HOME", "ORBERAD_HOME", *homeguard.XDG, *TOOL_HOMES)
AT_IMPORT = {name: os.environ[name] for name in HOME_VARIABLES}

import sys  # noqa: E402

import pytest  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def checkout(variable: str, name: str) -> Path | None:
    """The tree of another plugin: the environment variable, else the directory beside the clone."""
    value = os.environ.get(variable)
    found = Path(value).resolve() if value else (ROOT.parent / name).resolve()
    return found if (found / "plugin.toml").is_file() else None


HOMEBOX = checkout("ORBERAD_HOMEBOX", "orberad-homebox")
VOICE = checkout("ORBERAD_VOICE", "orberad-voice")
NEEDS_HOMEBOX = "clone orberad-homebox beside this clone, or set ORBERAD_HOMEBOX"
NEEDS_VOICE = "clone orberad-voice beside this clone, or set ORBERAD_VOICE"
for tree in (HOMEBOX, VOICE):
    if tree:
        sys.path.append(str(tree / "src"))

pytest_plugins = ["orberad.testing.isolation"]


def need_homebox() -> Path:
    if HOMEBOX is None:
        pytest.skip(NEEDS_HOMEBOX)
    return HOMEBOX


@pytest.fixture
def homebox_tree() -> Path:
    return need_homebox()


@pytest.fixture(autouse=True)
def own_home(isolated, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """Core's isolation gives HOME, ORBERAD_HOME and the XDG roots; the tools' homes beside them."""
    for name, part in TOOL_HOMES.items():
        monkeypatch.setenv(name, str(tmp_path / "env" / part))
    return {name: os.environ[name] for name in HOME_VARIABLES}


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if item.path.is_relative_to(ROOT / "tests" / "e2e"):
            item.add_marker(pytest.mark.e2e)


@pytest.fixture
def ctx(tmp_path: Path):
    from world import make_ctx

    return make_ctx(tmp_path)


@pytest.fixture
def fake():
    from fake_homebox import FakeHomebox

    server = FakeHomebox()
    yield server
    server.close()


@pytest.fixture
def hb(ctx, fake):
    """The fake Homebox, reachable through `ctx.homebox`."""
    from fake_client import FakeClient

    ctx.homebox = FakeClient(fake)
    return fake


@pytest.fixture
def vision():
    from fake_models import FakeOpenAI

    server = FakeOpenAI()
    yield server
    server.close()


@pytest.fixture
def text():
    from fake_models import FakeOllama

    server = FakeOllama()
    yield server
    server.close()


@pytest.fixture
def brains(ctx, hb, vision, text):
    """A context with both fake models, the fake Homebox and queues that the test runs."""
    from orberad_homebox_pack import jobs
    from orberad_homebox_pack.config import Endpoint, ModelConfig

    ctx.models = ModelConfig(
        vision=Endpoint(vision.base, "seer", None, 10, "custom"),
        text=Endpoint(text.base, "scribe", None, 10, "ollama"),
    )
    jobs.make_queues(ctx)

    def run() -> int:
        """Work off both queues."""
        done = 0
        while jobs.run_one(ctx, ctx.vision_queue) or jobs.run_one(ctx, ctx.text_queue):
            done += 1
        return done

    return type("Brains", (), {"vision": vision, "text": text, "run": staticmethod(run), "hb": hb})
