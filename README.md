# orberad-homebox-pack

<img src="docs/orberad.svg" align="right" width="72" alt="The logo of Orberad">

A plugin of [Orberad](https://github.com/Vasissualiyp/orberad) that packs things into
[Homebox](https://homebox.software) by photo.

![A batch: the items of a box, their photos and the fields of one item](docs/screenshots/batch.png)

## What it does

Choose a place, photograph what goes into it, name the items by hand, by voice or with a model, look at exactly what
will be written, and press Write. If it was wrong, undo it.

## What you need

- Orberad 1.13 or newer (below 2).
- The plugin [homebox](https://github.com/Vasissualiyp/orberad-homebox), set up with your Homebox.
- Optional: the plugin [voice](https://github.com/Vasissualiyp/orberad-voice), for a microphone beside the note of an item.
- Optional: a picture model and a text model (see [Models](#models)). Without them everything works by hand.

No third-party Python packages are needed.

## Install

1. Install [Orberad](https://github.com/Vasissualiyp/orberad).
2. Add homebox, then this plugin:

   ```sh
   orberad plugin add https://github.com/Vasissualiyp/orberad-homebox
   orberad plugin add https://github.com/Vasissualiyp/orberad-homebox-pack
   ```

3. Set up homebox in `~/.config/orberad/config.toml`
   ([how](https://github.com/Vasissualiyp/orberad-homebox#install)). This plugin needs no setting of its own:

   ```toml
   [plugins.homebox]
   url = "http://homebox.example.com:7745"
   token_file = "~/.config/orberad-homebox/credentials"
   ```

4. Run `orberad web restart`.
5. Open **Pack** (under More), press **New batch** and choose a place.

**From a checkout** instead of `orberad plugin add`, name the directories in `config.toml`, then restart:

```toml
[plugins]
paths = ["/home/alice/src/orberad-homebox", "/home/alice/src/orberad-homebox-pack"]
```

**Update, switch off, remove:**

```sh
orberad plugin update homebox-pack
orberad plugin disable homebox-pack       # and: orberad plugin enable homebox-pack
orberad plugin remove homebox-pack        # keeps its settings and state; --purge deletes them
orberad web restart                # after any of these
```

A directory named in `paths` cannot be removed with `remove`: take it out of the file. See
[Plugins](https://github.com/Vasissualiyp/orberad/blob/main/docs/plugins.md).

## Use it

![The review: every item with its photos, before anything is written](docs/screenshots/review.png)

<img src="docs/screenshots/phone.png" width="28%" alt="Packing on a phone, with the buttons for the next photo and item">

The pictures show made-up things from the tests, with no real Homebox and no real model.

"Pack" is under More. Press **New batch** and choose a place, or press **Pack here** on a place or an
item of the Homebox page.

1. **Take photo** opens the camera in the page, or your phone's camera. **From files** takes pictures
   you already have; on a desktop you can also drop or paste them.
2. **Next item** starts a new item. The `⋯` of an item moves, merges, skips or deletes it. Press a
   photo to make it the primary one, move it, split it off or delete it.
3. Each item has a name, a description, a quantity, tags and a note.
4. **Review** shows every value that will be written. **Write** needs two presses.
5. Under "In Homebox" each written item has **Undo**, and there is **Undo all**.

If an item fails, the others are still written and **Retry** continues. When Homebox gave no answer
and the plugin cannot tell whether an item was made, it asks you: "It is in Homebox" or "Make it
again".

While the computer cannot be reached, photos wait **on the page, in memory only**. Closing the page
loses them, so it asks first.

### The command

```sh
orberad homebox-pack ls                   # the batches
orberad homebox-pack show BID             # one batch with its items
orberad homebox-pack plan BID             # what a write would do (dry run)
orberad homebox-pack undo-plan BID        # what an undo would delete (--item KEY, more than once)
orberad homebox-pack ledger [--batch BID] # what was written
orberad homebox-pack models               # which model servers are set up; nothing is sent
orberad homebox-pack gc                   # remove expired batches and old ledger rows
```

Add `--json` for data. No command adds, edits, sends or writes: a command line cannot prove that a
person typed it. Writing and undo are on the page only.

### Models

Describing photos and filling in from notes are optional and off until you set up a model. There are two set-ups,
`vision_` and `text_`, in `config.toml` only; each can be a server on your computer or a provider, and there is no
default model. Set-up and rules: [docs/models.md](docs/models.md). Ollama on this computer:

```toml
[plugins.homebox-pack]
vision_provider = "ollama"
vision_url = "http://127.0.0.1:11434"
vision_model = "YOUR-PICTURE-MODEL"
text_provider = "ollama"
text_url = "http://127.0.0.1:11434"
text_model = "YOUR-TEXT-MODEL"
```

### What is sent where

- **Describe** sends one photo of the item and the names of your tags to the picture model.
- **Fill in from note** sends the note, the path of the place, your tag names and the item's current
  fields to the text model.
- **Use my words** fills the fields on your own computer and sends nothing.
- With `auto_describe` on, the first photo of each item is sent without a press.
- A quick batch made by another plugin with `auto_fill` sends its notes to the text model by itself.

Beside each button, and in the camera view, the page says where it goes, and whether that is this
computer, your network or outside. A model's answer only fills fields that you have not changed, and
nothing of it is written to Homebox before you have seen it in the review. No other server is tried
when one fails.

## Settings

All are read from `[plugins.homebox-pack]` in `config.toml` at start: restart to apply.

**config.toml only** (they decide where your photos and notes go; the web cannot change them). Each
exists for `vision_` and `text_`:

| setting | default | meaning |
|---|---|---|
| `*_provider` | empty (off) | one of the providers in [docs/models.md](docs/models.md) |
| `*_url` | empty | the server's address; needed for `ollama` and `custom` |
| `*_model` | empty | the model's name; always needed |
| `*_key_file` | empty | full path of the key file |
| `*_allow_http` | `false` | plain `http` to another machine |
| `*_timeout_s` | 60 | seconds for one request (5 to 300) |

**config.toml or the Settings page:**

| setting | default | meaning |
|---|---|---|
| `vision_per_day` | 200 | photos sent per day (0 to 1000) |
| `text_per_day` | 300 | notes sent per day (0 to 1000) |
| `auto_describe` | `false` | send the first photo of each item by itself |

### What is kept, and for how long

Batches, photos and the list of what was written are under `<state>/plugins/homebox-pack/`, readable
by you only. Every picture is drawn again in the browser, and stripped again by the server, so no
position, camera or time data of the original file is stored or sent. The server also drops the mark
that says how a picture is turned: another program that sends photos must send them upright.

| what | removed |
|---|---|
| an open or half-written batch | 7 days after its last change |
| an open quick batch | 1 day after its last change |
| the photos of a written batch | 1 day after it was written |
| the written batch itself | about a week later, when it cannot be undone any more |
| a damaged batch | 7 days after its last change |
| a row of the list of what was written | after 30 days |

**Discard** removes a batch and its photos at once.

## Privacy and security

- **Owner only.** Every route needs an owner device. Writing, undo, discarding, deciding a doubtful
  item and sending to a model also need a person's press; a write or an undo needs, besides, that
  exactly this plan was shown to that device at most 10 minutes before.
- **Homebox credentials** stay with the plugin `homebox`. This plugin asks it to read, to create
  items, tags and photos, and to delete items on undo. It never changes an item that exists.
- **Agents** get no tool that writes. The command is allowed inside agents and only reads (and tidies
  expired data), so an agent on this computer can see the names in your batches.
- **Other plugins** in the same process are trusted code. The missing write method is a guard against
  mistakes, not a wall.
- **Not protected:** someone with this user's shell can read the photos and could use the Homebox
  credential directly.

## Limits / not verified yet

- Undo deletes the items that this plugin made, for 7 days. It refuses an item that was changed in Homebox since,
  that has things in it, or that was found again after an interruption (it cannot be proved that this plugin made
  it). It waits while a write of the batch runs. Tags that were created stay. Homebox has no conditional delete, so
  a change made in the moment between the last check and the delete is not seen.
- The tests use a made-up Homebox and made-up models. No real Homebox, model or phone camera is part of them.

## For other plugins

The service `homebox-pack.client` 1.0 and the routes another page may use: [docs/for-plugins.md](docs/for-plugins.md).
The service has no method that writes, undoes, discards or sends to a model.

## Development

In a clone, with a Python environment that has Orberad and its development tools
(`pip install -e '../orberad[dev]'`), and a clone of `orberad-homebox` beside this one (or
`ORBERAD_HOMEBOX` naming it). `orberad-voice` beside it (or `ORBERAD_VOICE`) is used by one browser test.

```sh
python -m pytest                        # everything, with a made-up Homebox and made-up models
node --test tests/js/*.test.mjs         # the JavaScript tests
scripts/check lint                      # ruff, eslint, prettier (runs npm ci on first use)
scripts/check fast                      # lint, Python tests, JavaScript tests
scripts/check e2e                       # the browser tests
ORBERAD_SHOTS=/tmp/shots scripts/check e2e # and keep screenshots
orberad plugin check .                     # with the plugin homebox installed
```

The browser tests need Playwright's Chromium (`playwright install chromium`). The tests run in a
temporary home, so `PLAYWRIGHT_BROWSERS_PATH` must name the directory that holds the browsers.
Without them the browser tests are skipped, and without `orberad-homebox` the tests that need it are.
`PYTHON` names another interpreter for `scripts/check`.

## Licence

AGPL-3.0-or-later. See [LICENSE](LICENSE).
