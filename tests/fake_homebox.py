"""A small stand-in for Homebox on 127.0.0.1: the store room of a branch office, all made up."""

from __future__ import annotations

import datetime
import json
import os
import re
import secrets
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

NAMESPACE = uuid.UUID("d1a0c3a4-8c1e-4a37-9f3e-6b7a2a0f4c15")
FIRST_MOMENT = datetime.datetime(2030, 3, 4, 9, 0, tzinfo=datetime.UTC)


def uid(name: str) -> str:
    return str(uuid.uuid5(NAMESPACE, name))


# name -> name of the place around it
PLACES = {
    "Branch office": None,
    "Storeroom": "Branch office",
    "Crate Seven": "Storeroom",
    "Crate Eight": "Storeroom",
    "Supply shelf": "Branch office",
    "Meeting room": None,
}
LOC = {name: uid(name) for name in PLACES}
TAG = {name: uid(name) for name in ("cables", "felt", "desk light")}
ITEM = {name: uid(name) for name in ("Paper shredder", "Network switch")}
_ITEMS = [("Paper shredder", "Crate Eight", 4), ("Network switch", "Supply shelf", 1)]


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False

    def handle_error(self, request, client_address) -> None:
        """A client that gave up is no news."""


def _parts(content_type: str, body: bytes) -> dict:
    """name -> (filename or None, value) of a multipart body."""
    boundary = content_type.split("boundary=", 1)[1].encode()
    found = {}
    for chunk in body.split(b"--" + boundary)[1:-1]:
        head, _, value = chunk[2:].partition(b"\r\n\r\n")
        name = re.search(rb' name="([^"]*)"', head).group(1).decode()
        filename = re.search(rb'filename="([^"]*)"', head)
        found[name] = (filename.group(1).decode() if filename else None, value[:-2])
    return found


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args) -> None:
        pass

    def _reply(self, status: int, value: object = None) -> None:
        body = b"" if value is None else json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _handle(self) -> None:
        fake: FakeHomebox = self.server.fake
        parts = urlsplit(self.path)
        sent = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        path = parts.path.removeprefix("/api/v1")
        (fake.gets if self.command == "GET" else fake.writes).append(
            path if self.command == "GET" else (self.command, path)
        )
        auth = (self.headers.get("Authorization") or "").removeprefix("Bearer ")
        if auth != fake.token:
            return self._reply(401, {"error": "no"})
        how = fake._take_failure(self.command, path)
        if how in ("500", "400"):
            return self._reply(int(how), {"error": "made up"})
        if how == "cut_before":
            self.close_connection = True
            return None
        query = parse_qs(parts.query)
        with fake.lock:
            status, value = self._answer(fake, path, query, sent)
        if how == "cut_after":
            self.close_connection = True
            return None
        if how == "hold":
            fake.holding.set()
            fake.released.wait(30)
        return self._reply(status, value)

    do_GET = do_POST = do_DELETE = do_PUT = do_PATCH = _handle

    def _answer(self, fake, path: str, query: dict, sent: bytes) -> tuple:
        steps = path.strip("/").split("/")
        if self.command == "GET":
            return fake._get(path, steps, query)
        if self.command == "POST" and path == "/tags":
            return fake._new_tag(json.loads(sent))
        if self.command == "POST" and path == "/items":
            return fake._new_item(json.loads(sent))
        if self.command == "POST" and steps[0] == "items" and steps[2:] == ["attachments"]:
            return fake._attach(steps[1], _parts(self.headers["Content-Type"], sent))
        if self.command == "DELETE" and steps[0] == "items" and len(steps) == 2:
            return fake._delete(steps[1])
        return 405, {"error": "no such method"}


class FakeHomebox:
    """Homebox's REST API on 127.0.0.1:0 in a thread."""

    def __init__(self) -> None:
        self.token = f"fake-hb-{secrets.token_hex(8)}"
        self.lock = threading.RLock()
        self._ticks = 0
        self.gets: list[str] = []
        self.writes: list[tuple[str, str]] = []
        self.created: list[str] = []  # ids of items made over the API, in order
        self.bodies: list[dict] = []  # what each of them was sent as
        self.attachments: list[tuple] = []  # (item id, name, bytes, primary, type)
        self.files: list[bytes] = []
        self.deleted: list[str] = []
        self.tags_created: list[dict] = []
        self.failures: list[list] = []  # [method, path part, how]
        self.holding = threading.Event()
        self.released = threading.Event()
        self.tags = [{"id": i, "name": name} for name, i in TAG.items()]
        self.names = {ident: name for name, ident in LOC.items()}  # of the places, as they are now
        self.items: dict[str, dict] = {}
        for name, place, quantity in _ITEMS:
            self._store(ITEM[name], name, f"Made-up entry: {name}", quantity, LOC[place], None, [])
        self._server = _Server(("127.0.0.1", 0), _Handler)
        self._server.fake = self
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        threading.Thread(target=self._server.serve_forever, args=(0.05,), daemon=True).start()

    # -- for tests

    def fail_next(self, method: str, path_part: str, how: str, times: int = 1) -> None:
        self.failures.extend([method, path_part, how] for _ in range(times))

    def release(self) -> None:
        self.released.set()

    def add(self, name, place="Crate Seven", quantity=1, description="", parent=None) -> str:
        """An item that somebody else puts into Homebox."""
        iid = str(uuid.uuid4())
        with self.lock:
            self._store(iid, name, description, quantity, LOC[place], parent, [])
        return iid

    def touch(self, iid: str, **fields) -> None:
        with self.lock:
            self.items[iid].update(fields, updatedAt=self._now())

    def named(self, name: str) -> list[dict]:
        return [i for i in self.items.values() if i["name"] == name]

    def write_token(self, path: Path) -> Path:
        path.touch(mode=0o600)
        os.chmod(path, 0o600)
        path.write_text(f"{self.token}\n", encoding="utf-8")
        return path

    def close(self) -> None:
        self.released.set()
        self._server.shutdown()
        self._server.server_close()

    # -- the API

    def _take_failure(self, method: str, path: str) -> str:
        with self.lock:
            for rule in self.failures:
                part = rule[1]
                inside = part.endswith("/") and part in path
                if rule[0] == method and (path.endswith(part) or inside):
                    self.failures.remove(rule)
                    return rule[2]
        return ""

    def _now(self) -> str:
        self._ticks += 1
        moment = FIRST_MOMENT + datetime.timedelta(seconds=self._ticks)
        return moment.strftime("%Y-%m-%dT%H:%M:%SZ")

    def _place(self, ident: str) -> dict:
        return {"id": ident, "name": self.names[ident]}

    def _store(self, iid, name, description, quantity, place, parent, tag_ids) -> None:
        holder = self.items.get(parent)
        self.items[iid] = {
            "id": iid,
            "name": name,
            "description": description,
            "quantity": quantity,
            "location": self._place(place),
            "parent": {"id": parent, "name": holder["name"]} if holder else None,
            "tags": [t for t in self.tags if t["id"] in tag_ids],
            "attachments": [],
            "updatedAt": self._now(),
        }

    def _tree(self, around: str | None) -> list:
        return [
            {"id": LOC[n], "name": self.names[LOC[n]], "children": self._tree(n)}
            for n, parent in PLACES.items()
            if parent == around
        ]

    def _locations(self) -> list:
        return [
            {
                "id": ident,
                "name": self.names[ident],
                "itemCount": sum(
                    i["quantity"] for i in self.items.values() if i["location"]["id"] == ident
                ),
            }
            for ident in LOC.values()
        ]

    def _search(self, query: dict) -> dict:
        wanted = query.get("q", [""])[0].casefold()
        found = [i for i in self.items.values() if wanted in i["name"].casefold()]
        if places := query.get("locations"):
            found = [i for i in found if i["location"]["id"] in places]
        if holders := query.get("parentIds"):
            found = [i for i in found if i["parent"] and i["parent"]["id"] in holders]
        page = int(query.get("page", ["1"])[0])
        size = int(query.get("pageSize", ["100"])[0])
        rows = [
            {k: v for k, v in i.items() if k not in ("parent", "attachments")}
            for i in found[(page - 1) * size : page * size]
        ]
        return {"page": page, "pageSize": size, "total": len(found), "items": rows}

    def _get(self, path: str, steps: list, query: dict) -> tuple:
        if path == "/tags":
            return 200, self.tags
        if path == "/locations/tree":
            return 200, self._tree(None)
        if path == "/locations":
            return 200, self._locations()
        if path == "/items":
            return 200, self._search(query)
        if steps[0] == "locations" and len(steps) == 2 and steps[1] in LOC.values():
            return 200, self._place(steps[1])
        if steps[0] == "items" and len(steps) == 2 and steps[1] in self.items:
            return 200, self.items[steps[1]]
        return 404, {"error": "not found"}

    def _new_tag(self, data: dict) -> tuple:
        tag = {"id": str(uuid.uuid4()), "name": data["name"]}
        self.tags.append(tag)
        self.tags_created.append(tag)
        return 201, tag

    def _new_item(self, data: dict) -> tuple:
        if data["locationId"] not in LOC.values():
            return 400, {"error": "no such location"}
        iid = str(uuid.uuid4())
        self._store(
            iid,
            data["name"],
            data["description"],
            data["quantity"],
            data["locationId"],
            data.get("parentId"),
            data["tagIds"],
        )
        self.created.append(iid)
        self.bodies.append(data)
        return 201, {"id": iid}

    def _attach(self, iid: str, parts: dict) -> tuple:
        if iid not in self.items:
            return 404, {"error": "not found"}
        data = parts["file"][1]
        name = parts["name"][1].decode()
        primary = parts.get("primary", (None, b""))[1] == b"true"
        item = self.items[iid]
        item["attachments"].append({"id": str(uuid.uuid4()), "type": "photo", "primary": primary})
        item["updatedAt"] = self._now()
        self.attachments.append((iid, name, len(data), primary, parts["type"][1].decode()))
        self.files.append(data)
        return 201, {"id": iid}

    def _delete(self, iid: str) -> tuple:
        if self.items.pop(iid, None) is None:
            return 404, {"error": "not found"}
        self.deleted.append(iid)
        if iid in self.created:
            self.created.remove(iid)
        return 204, None
