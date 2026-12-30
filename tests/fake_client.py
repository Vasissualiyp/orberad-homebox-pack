"""The part of the service `homebox.client` that this plugin calls, over plain HTTP to the
fake Homebox, for tests that run without the plugin homebox."""

from __future__ import annotations

import json as jsonlib
import urllib.error
import urllib.request
from urllib.parse import urlencode

from orberad.kernel.errors import OrberadError


class ClientError(OrberadError):
    def __init__(self, code: str, message: str, **extra) -> None:
        super().__init__(message)
        self.code, self.message, self.extra = code, message, extra


class Reply:
    def __init__(self, status: int, body: bytes) -> None:
        self.status, self.body = status, body

    def json(self):
        try:
            return jsonlib.loads(self.body)
        except ValueError:
            raise ClientError("homebox_bad_answer", "homebox sent no JSON") from None


class FakeClient:
    def __init__(self, fake) -> None:
        self.url, self.token = fake.url, fake.token
        self.forgotten = 0
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def setup(self):
        return None

    def forget(self) -> None:
        self.forgotten += 1

    def place(self, hid: str) -> dict:
        name = self.request("GET", f"/locations/{hid}").json()["name"]
        path = ["Branch office", "Storeroom", name]
        return {"row": {"id": hid, "name": name, "path": path}}

    def request(
        self,
        method,
        path,
        *,
        params=(),
        json=None,
        body=None,
        content_type=None,
        max_bytes=8_000_000,
        timeout=None,
    ) -> Reply:
        url = self.url + "/api/v1" + path
        if params:
            url += "?" + urlencode(list(params))
        headers = {"Authorization": f"Bearer {self.token}"}
        if json is not None:
            body, content_type = jsonlib.dumps(json).encode(), "application/json"
        if content_type:
            headers["Content-Type"] = content_type
        request = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with self._opener.open(request, timeout=timeout or 10) as answer:
                return Reply(answer.status, answer.read(max_bytes))
        except urllib.error.HTTPError as error:
            error.close()
            if error.code in (401, 403):
                raise ClientError("homebox_refused", "homebox refused the credentials") from None
            raise ClientError(
                "homebox_error", f"homebox answered {error.code}", upstream_status=error.code
            ) from None
        except OSError:
            raise ClientError("homebox_unreachable", "homebox unreachable") from None
        except Exception:
            raise ClientError("homebox_unreachable", "homebox unreachable") from None
