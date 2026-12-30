"""The server is killed in the middle of a write. Nothing is made twice."""

from __future__ import annotations

import os
import signal

from agentctl_core.testing.web import ServerProcess

from served import Served, make_home


def test_killed_while_homebox_holds_the_second_item(fake):
    home = make_home(fake)
    env = {"ACTL_HOME": str(home), "PATH": os.environ["PATH"]}
    with ServerProcess(env=env) as server:
        web = Served(server, home)
        bid = web.named("Tin reel", "Paper clips", "Red hook")
        fake.fail_next("POST", "/items", "hold")  # the first item is made and held ...
        assert web.write(bid).status == 200
        assert fake.holding.wait(10)
        session, port = web.session, server.port
        os.kill(server.process.pid, signal.SIGKILL)
        server.process.wait(10)
    fake.release()
    assert len(fake.created) == 1
    with ServerProcess(env=env, port=port) as server:
        web = Served(server, home, session)  # the same device, still signed in
        batch = web.batch(bid)
        assert batch["state"] == "partial"
        assert {it["error"] for it in batch["items"]} == {"interrupted: press Retry"}
        assert web.write(bid).status == 200
        done = web.wait_state(bid, "done", "partial")
        assert done["state"] == "done", done
    names = sorted(fake.items[iid]["name"] for iid in fake.created)
    assert names == ["Paper clips", "Red hook", "Tin reel"]
    assert [len(fake.items[iid]["attachments"]) for iid in fake.created] == [1, 1, 1]
