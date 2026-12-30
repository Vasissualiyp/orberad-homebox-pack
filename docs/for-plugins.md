# orberad-homebox-pack for other plugins

Require `homebox-pack` in your manifest and take `services.require("homebox-pack.client", ">=1,<2")`.

| method | returns |
|---|---|
| `state()` | what is set up, where the models are, what is left today, the limits |
| `batches()`, `live()`, `batch(bid)` | summaries; the newest open quick batch or `None`; one batch |
| `new_batch(kind, id, *, ref=None, quick=False, auto_fill=False)` | a batch; `kind` is `location` or `item` |
| `op(bid, op, expect_rev)` | the batch; `PackError` with code `batch_changed` and `extra["batch"]` |
| `add_photo(bid, image, thumb=None, item=None, src="headset")` | `(batch, photo id)` |
| `photo(bid, pid, thumb=False)` | `(bytes, mime type)` |
| `tags(fresh=False)` | `[{"id", "name"}]` |
| `plan(bid)`, `undo_plan(bid, keys=None)` | dry runs; they allow no write |
| `ledger(bid=None)` | what was written |

It has no method that writes, undoes, decides, discards or sends to a model. A confirm always comes
from a signed-in web page: such a page calls the routes below itself, with its own device.

`ref` is a text of at most 80 characters that is kept with a batch and never read by this plugin.
`auto_fill=True` (quick batches only) sends each note to the text model as soon as it is added: show
`state()["models"]["text"]` to your user. If the text model is off, nothing is sent.

Changes are announced as `homebox-pack.changed` on the server's bus and `x.homebox-pack.changed` in
the browser.

## The routes, for another plugin's page

A page of another plugin can do the whole job through these routes, under `/api/x/homebox-pack`. All
need an owner device. Those marked "press" also need a person's press: send `via: "click"`, or use
`sdk.api.post(path, body, {via: "click"})`.

| route | body | answer |
|---|---|---|
| `GET /state` | | what is set up; `models.text` and `models.vision` say where each sends |
| `GET /live`, `GET /batches/BID` | | `{batch}` |
| `GET /tags` | | `{tags}` |
| `POST /batches` | `target: {type, id}`, `quick`, `auto_fill`, `ref` | `{batch}` |
| `POST /batches/BID/op` | `op`, `expect_rev` and the fields of the op | `{batch}` |
| `POST /batches/BID/photos` | `image` and `thumb` (base64), `item` (a key or `"new"`), `src` | `{batch, pid}` |
| `POST /batches/BID/describe` (press) | `key`, `to` | `{batch}`; the answer comes later |
| `POST /batches/BID/fill` (press) | `key`, `how: "model"` or `"words"`, `to` | `{batch}`; with `"model"` the answer comes later |
| `POST /batches/BID/plan` | | `{plan}`: show all of it to the person |
| `POST /batches/BID/write` (press) | `digest` of that plan | `{batch}`; the write goes on in the background |
| `POST /batches/BID/resolve` (press) | `key`, `as` | `{batch}`; decides an item that is `unsure` |
| `POST /batches/BID/undo-plan` | `keys` (optional) | `{plan}` |
| `POST /batches/BID/undo` (press) | `digest` of that plan | `{rows}` |
| `POST /batches/BID/discard` (press) | | `{ok}` |

- The op `ramble` (`key`, `text`, `mode`: `"append"` or `"replace"`) puts spoken words into the note of
  an item. To correct an item that is filled already, add a line such as `Edit: it is a dock, not a hub`
  and call `fill` again. Fields that the person changed by hand stay as they are, and
  so does a quantity that is not 1 any more: set that with the op `item-set`.
- `409 batch_changed` means that something else was quicker. Its `batch` is the newest one: send the op
  again with that `rev`.
- `to` is the `destination` that your page shows for the model. If the server has other settings by
  now it answers `409 destination_changed` and sends nothing.
- With no text model, `fill` with `"model"` is refused. Offer `"words"` then.
- After `describe`, `fill` or `write`, wait for `x.homebox-pack.changed` and read the batch again.
