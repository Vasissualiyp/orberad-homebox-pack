"""Stand-ins for the model servers on 127.0.0.1: one speaks the OpenAI shape, one Ollama's.

Each refuses a request of another shape, keeps what it got in memory, and answers with made-up
things from a branch office.
"""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CROSSBAR = {
    "name": "Monitor mounting bar",
    "description": "Metal bar with six screw holes",
    "quantity": 2,
    "tags": ["cables"],
    "new_tags": [],
}
DOORSTOP = {
    "name": "Felt doorstop",
    "description": "A black doorstop of felt",
    "quantity": 9,
    "tags": [],
    "new_tags": ["supplies"],
    "notes": "",
}


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False

    def handle_error(self, request, client_address) -> None:
        """A client that gave up is no news."""


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args) -> None:
        pass

    def _reply(self, status: int, body: bytes, **headers) -> None:
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        fake = self.server.fake
        sent = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        try:
            body = json.loads(sent)
            picture = fake.check(self.path, body)
        except (ValueError, KeyError, TypeError, AssertionError):
            return self._reply(400, b'{"error": "wrong shape"}')
        fake.requests.append(body)
        fake.pictures.append(picture)
        fake.headers.append({k.lower(): v for k, v in self.headers.items()})
        fake.got.set()
        if fake.hold:
            fake.released.wait(20)
        time.sleep(fake.delay_s)
        if fake.redirect_to:
            return self._reply(302, b"", Location=fake.redirect_to)
        if fake.status != 200:
            return self._reply(fake.status, json.dumps({"error": fake.error}).encode())
        content = fake.answer(picture is not None)
        if fake.size:
            content += " " * fake.size
        return self._reply(200, json.dumps(fake.wrap(content)).encode())

    do_GET = do_POST


class FakeModel:
    path = ""

    def __init__(self) -> None:
        self.requests: list[dict] = []
        self.pictures: list[str | None] = []  # base64 of the picture of each request
        self.headers: list[dict] = []
        self.answers: list = []  # str, or dict sent as JSON; then the made-up things
        self.status, self.error = 200, {}
        self.delay_s, self.size = 0.0, 0
        self.redirect_to = ""
        self.hold = False
        self.got, self.released = threading.Event(), threading.Event()
        self._server = _Server(("127.0.0.1", 0), _Handler)
        self._server.fake = self
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        threading.Thread(target=self._server.serve_forever, args=(0.05,), daemon=True).start()

    def answer(self, picture: bool) -> str:
        found = self.answers.pop(0) if self.answers else CROSSBAR if picture else DOORSTOP
        return found if isinstance(found, str) else json.dumps(found)

    def data(self, n: int = -1) -> dict:
        """The DATA object of a request's user message."""
        content = self.requests[n]["messages"][1]["content"]
        return json.loads(content if isinstance(content, str) else content[0]["text"])

    def release(self) -> None:
        self.released.set()

    def close(self) -> None:
        self.released.set()
        self._server.shutdown()
        self._server.server_close()


class FakeOpenAI(FakeModel):
    path = "/v1/chat/completions"

    @property
    def base(self) -> str:
        return self.url + "/v1"

    def check(self, path: str, body: dict) -> str | None:
        assert path == self.path
        keys = set(body) - {"temperature"}
        assert keys - {"max_tokens", "max_completion_tokens"} == {"model", "messages", "stream"}
        assert len(keys) == 4 and body["stream"] is False
        picture = None
        for message in body["messages"]:
            assert set(message) == {"role", "content"}
            if not isinstance(message["content"], str):
                text, image = message["content"]
                assert set(text) == {"type", "text"} and set(image) == {"type", "image_url"}
                head, _, picture = image["image_url"]["url"].partition(";base64,")
                assert head in ("data:image/jpeg", "data:image/png")
        return picture

    def wrap(self, content: str) -> dict:
        return {"choices": [{"message": {"role": "assistant", "content": content}}]}


class FakeOllama(FakeModel):
    path = "/api/chat"

    @property
    def base(self) -> str:
        return self.url

    def check(self, path: str, body: dict) -> str | None:
        assert path == self.path
        keys = {"model", "messages", "stream", "think", "format", "options", "keep_alive"}
        assert set(body) == keys and body["stream"] is False and body["think"] is False
        assert body["format"]["type"] == "object"
        pictures = [p for m in body["messages"] for p in m.get("images", [])]
        assert all(isinstance(m["content"], str) for m in body["messages"])
        return pictures[0] if pictures else None

    def wrap(self, content: str) -> dict:
        return {"message": {"role": "assistant", "content": content}, "done": True}
