"""What this plugin asks of Homebox: create items and tags, attach photos, and delete items it
made. Everything goes through the service `homebox.client`, which holds the credential.

Methods used: GET, POST, and DELETE of an item. An existing item is never changed.
"""

from __future__ import annotations

import re
import secrets

from orberad_homebox_pack import pictures
from orberad_homebox_pack.limits import (
    CTRL_RE,
    DESC_MAX,
    NAME_MAX,
    PHOTO_MAX,
    QTY_MAX,
    TAG_NAME_MAX,
    TAGS_PER_ITEM,
    UUID_RE,
    PackError,
    bad,
)

WRITE_TIMEOUT = 20.0
TAGS_TTL = 300.0
MIMES = {"jpg": "image/jpeg", "png": "image/png"}
PAGE_SIZE = 100
PAGES_MAX = 20
GIVE_UP_AFTER = 2
_LOST = ("homebox_unreachable", "homebox_bad_answer", "homebox_redirect")


def upstream_status(error: BaseException) -> int:
    """The status Homebox answered with, or 0."""
    extra = getattr(error, "extra", None)
    status = extra.get("upstream_status") if isinstance(extra, dict) else None
    return status if isinstance(status, int) else 0


def refused(error: BaseException) -> bool:
    """Whether Homebox itself said no, so that nothing was made."""
    return 400 <= upstream_status(error) <= 499


def _lost(error: BaseException) -> bool:
    return getattr(error, "code", "") in _LOST or upstream_status(error) >= 500


def _bad_answer() -> PackError:
    return PackError(502, "homebox_bad_answer", "homebox sent no JSON")


def _check_id(value) -> None:
    if not isinstance(value, str) or not UUID_RE.match(value):
        raise bad("bad id")


def _multipart(fields, file) -> tuple[bytes, str]:
    boundary = "homeboxpack" + secrets.token_hex(12)
    out = bytearray()
    for k, v in fields:
        out += f"--{boundary}\r\n".encode()
        out += f'Content-Disposition: form-data; name="{k}"\r\n\r\n'.encode()
        out += str(v).encode("utf-8") + b"\r\n"
    filename, data, mime = file
    out += f"--{boundary}\r\n".encode()
    out += f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'.encode()
    out += f"Content-Type: {mime}\r\n\r\n".encode()
    out += bytes(data) + b"\r\n"
    out += f"--{boundary}--\r\n".encode()
    return bytes(out), f"multipart/form-data; boundary={boundary}"


def _clean_filename(filename, ext: str) -> str:
    base = filename if isinstance(filename, str) else ""
    base = re.split(r"[\\/]", base)[-1]
    base = re.sub(r"(?i)\.(jpe?g|png|webp|gif)$", "", base)
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", base)[:40]
    if not base:
        base = "photo"
    return base + "." + ext


def _item_body(name, description, quantity, location_id, tag_ids, parent_id) -> dict:
    refusal = bad("bad item")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > NAME_MAX:
        raise refusal
    if not isinstance(description, str) or len(description) > DESC_MAX:
        raise refusal
    if not isinstance(quantity, int) or isinstance(quantity, bool):
        raise refusal
    if not 1 <= quantity <= QTY_MAX:
        raise refusal
    if not isinstance(location_id, str) or not UUID_RE.match(location_id):
        raise refusal
    if parent_id is not None and (not isinstance(parent_id, str) or not UUID_RE.match(parent_id)):
        raise refusal
    if not isinstance(tag_ids, (list, tuple)) or len(tag_ids) > TAGS_PER_ITEM:
        raise refusal
    if not all(isinstance(t, str) and UUID_RE.match(t) for t in tag_ids):
        raise refusal
    body = {
        "name": name.strip(),
        "description": description,
        "quantity": quantity,
        "locationId": location_id,
        "tagIds": list(tag_ids),
    }
    if parent_id is not None:
        body["parentId"] = parent_id
    return body


class Writer:
    """One run of reads and writes. Two lost connections with no write that worked between them
    let a run give up."""

    def __init__(self, ctx):
        self.ctx = ctx
        self.client = ctx.homebox
        self.failures = 0

    @property
    def gave_up(self) -> bool:
        return self.failures >= GIVE_UP_AFTER

    def forget(self) -> None:
        """Drop the client's memory of a failure and its cached pages."""
        if self.client is not None:
            self.client.forget()

    def _call(self, method: str, path: str, **kwargs):
        if self.client is None:
            raise PackError(503, "not_configured", "Homebox is not set up.")
        try:
            reply = self.client.request(method, path, timeout=WRITE_TIMEOUT, **kwargs)
        except Exception as error:
            if _lost(error):
                self.failures += 1
                self.forget()
            raise
        if method != "GET":  # a read in between says nothing about the next write
            self.failures = 0
        return reply

    def _get(self, path: str, params=()):
        return self._call("GET", path, params=list(params)).json()

    def list_tags(self, force: bool = False) -> list:
        cache = self.ctx.tag_cache
        now = self.ctx.clock.monotonic()
        rows = cache.get("rows")
        if not force and rows is not None and now - cache["at"] < TAGS_TTL:
            return [dict(t) for t in rows]
        raw = self._get("/tags")
        if not isinstance(raw, list):
            raise _bad_answer()
        rows = []
        for t in raw:
            if not isinstance(t, dict):
                continue
            tid = t.get("id")
            name = t.get("name")
            if isinstance(tid, str) and tid and isinstance(name, str):
                rows.append({"id": tid, "name": CTRL_RE.sub("", name)[:TAG_NAME_MAX]})
        cache.update(at=self.ctx.clock.monotonic(), rows=rows)
        return [dict(t) for t in rows]

    def _details(self, iid: str) -> dict | None:
        """The item as Homebox has it now, or None when there is no such item."""
        _check_id(iid)
        try:
            data = self._get("/items/" + iid)
        except Exception as error:
            if upstream_status(error) == 404:
                return None
            raise
        if not isinstance(data, dict):
            raise _bad_answer()
        return data

    def container(self, kind: str, hid: str) -> dict:
        if kind not in ("location", "item") or not isinstance(hid, str) or not UUID_RE.match(hid):
            raise bad("bad id")
        try:
            data = self._get(("/locations/" if kind == "location" else "/items/") + hid)
        except Exception as error:
            if upstream_status(error) == 404:
                raise PackError(404, "not_found", "container not found") from None
            raise
        if not isinstance(data, dict):
            raise _bad_answer()
        name = data.get("name") if isinstance(data.get("name"), str) else ""
        if kind == "location":
            return {"location_id": hid, "parent_id": None, "name": name}
        loc = data.get("location")
        loc_id = loc.get("id") if isinstance(loc, dict) else None
        if not isinstance(loc_id, str) or not loc_id:
            raise _bad_answer()
        return {"location_id": loc_id, "parent_id": hid, "name": name}

    def item_state(self, iid: str) -> dict | None:
        data = self._details(iid)
        if data is None:
            return None
        name = data.get("name")
        upd = data.get("updatedAt")
        return {
            "id": iid,
            "name": name if isinstance(name, str) else "",
            "updatedAt": upd if isinstance(upd, str) else None,
        }

    def item_text(self, iid: str) -> tuple | None:
        """(description, quantity) of an item, or None."""
        data = self._details(iid)
        if data is None:
            return None
        return (data.get("description") or "", data.get("quantity"))

    def attachments(self, iid: str) -> tuple[list, str | None]:
        """(ids of its attachments, `updatedAt`) of an item."""
        data = self._details(iid)
        if data is None:
            raise PackError(404, "not_found", "the item is gone from Homebox")
        rows = data.get("attachments")
        rows = rows if isinstance(rows, list) else []
        ids = [a["id"] for a in rows if isinstance(a, dict) and isinstance(a.get("id"), str)]
        return ids, data.get("updatedAt")

    def _page(self, params: list) -> tuple[list, int]:
        answer = self._get("/items", params)
        if not isinstance(answer, dict):
            raise _bad_answer()
        rows = answer.get("items")
        if rows is None:
            rows = []
        total = answer.get("total")
        if not isinstance(rows, list) or not isinstance(total, int):
            raise _bad_answer()
        return [r for r in rows if isinstance(r, dict)], total

    def same_name(self, cont: dict, name: str) -> list | None:
        """Ids of the items in the container with exactly this name; None when there are too many
        items to look at all of them. No search word is sent: it may have its own meaning."""
        if cont.get("parent_id"):
            where = ("parentIds", cont["parent_id"])
        else:
            where = ("locations", cont["location_id"])
        found = []
        for page in range(1, PAGES_MAX + 1):
            rows, total = self._page([where, ("page", str(page)), ("pageSize", str(PAGE_SIZE))])
            found += [r["id"] for r in rows if r.get("name") == name and r.get("id")]
            if not rows or page * PAGE_SIZE >= total:
                return found
        return None

    def has_content(self, iid: str) -> bool:
        _check_id(iid)
        rows, _total = self._page([("parentIds", iid), ("page", "1"), ("pageSize", "1")])
        return bool(rows)

    def create_tag(self, name: str) -> dict:
        if not isinstance(name, str) or CTRL_RE.search(name):
            raise bad("bad tag")
        clean = name.strip()
        if not clean or len(clean) > TAG_NAME_MAX:
            raise bad("bad tag")
        for t in self.list_tags(force=True):
            if t["name"].casefold() == clean.casefold():
                return t
        res = self._call("POST", "/tags", json={"name": clean}).json()
        if (
            not isinstance(res, dict)
            or not isinstance(res.get("id"), str)
            or not res["id"]
            or not isinstance(res.get("name"), str)
        ):
            raise _bad_answer()
        self.ctx.tag_cache.clear()
        return {"id": res["id"], "name": res["name"][:TAG_NAME_MAX]}

    def create_item(self, name, description, quantity, location_id, tag_ids, parent_id=None) -> str:
        body = _item_body(name, description, quantity, location_id, tag_ids, parent_id)
        res = self._call("POST", "/items", json=body).json()
        if (
            not isinstance(res, dict)
            or not isinstance(res.get("id"), str)
            or not UUID_RE.match(res["id"])
        ):
            raise _bad_answer()
        return res["id"]

    def upload_photo(self, iid: str, data: bytes, filename: str, primary: bool) -> None:
        _check_id(iid)
        if not isinstance(data, (bytes, bytearray, memoryview)):
            raise bad("bad image")
        raw = bytes(data)
        info = pictures.image_info(raw)
        if info is None:
            raise bad("bad image")
        if len(raw) > PHOTO_MAX:
            raise PackError(413, "too_large", "photo too large")
        fname = _clean_filename(filename, info[2])
        fields = [("type", "photo"), ("name", fname)]
        if primary:
            fields.append(("primary", "true"))
        body, content_type = _multipart(fields, (fname, raw, MIMES[info[2]]))
        self._call("POST", f"/items/{iid}/attachments", body=body, content_type=content_type)

    def delete_item(self, iid: str) -> None:
        _check_id(iid)
        self._call("DELETE", "/items/" + iid)
