"""The plugin looks nowhere but where the base tells it, and leaves everything else alone."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

from served import CLICK, make_home, served

SOURCE = Path(__file__).resolve().parent.parent / "src" / "orberad_homebox_pack"
FORBIDDEN = ("Path.home", "expanduser", "expandvars", "getpwuid", "os.environ", "getenv")
PROCESSES = ("subprocess", "os.system", "os.popen", "os.exec", "os.spawn")


def test_no_source_file_looks_for_a_home_or_starts_a_program():
    files = sorted(SOURCE.rglob("*.py"))
    assert len(files) > 20
    for path in files:
        text = path.read_text(encoding="utf-8")
        found = [word for word in (*FORBIDDEN, *PROCESSES) if word in text]
        assert not found, (path.name, found)


def snapshot(base: Path, skip: Path) -> dict:
    """Every file under `base` but those under `skip`, with its content's hash."""
    found = {}
    for folder, dirs, files in os.walk(base):
        dirs[:] = [d for d in dirs if Path(folder, d) != skip and d != "__pycache__"]
        for name in files:
            path = Path(folder, name)
            if path.is_file():
                found[str(path)] = hashlib.sha256(path.read_bytes()).hexdigest()
    return found


def test_a_boot_a_write_and_a_gc_leave_the_rest_as_it_was(fake, tmp_path):
    home = make_home(fake)
    real = Path(os.environ["HOME"])
    (real / "keep").write_text("as it was", encoding="utf-8")
    before = snapshot(real, home), snapshot(tmp_path, home)
    with served(fake, home=home) as web:
        bid = web.named("Tin reel")
        assert web.write(bid).status == 200
        web.wait_state(bid, "done")
        undo = web.ok(f"/batches/{bid}/undo-plan", {})["plan"]
        web.ok(f"/batches/{bid}/undo", {"digest": undo["digest"], **CLICK})
    assert (home / "state" / "plugins" / "homebox-pack" / "ledger.jsonl").is_file()
    assert (snapshot(real, home), snapshot(tmp_path, home)) == before
