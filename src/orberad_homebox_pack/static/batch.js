// The batch screen: the strip of items, the open item, review, and the bar at the bottom.

import { canUseCamera, openCamera } from './camera.js';
import { acceptFiles, alertLine, button, clear, el, errorText, filePicker, muted } from './dom.js';
import { mountEditor } from './editor.js';
import * as L from './packlogic.js';
import { mountPast } from './past.js';
import { mountReview } from './review.js';
import { queueText, uploads } from './uploads.js';
import { whereParts } from './where.js';

const POLL_MS = 1500;
const OP_TRIES = 4;

/** The batch as the server last said, and the calls that change it, one after another. */
function store(app, bid, paint) {
  const base = `/api/x/homebox-pack/batches/${bid}`;
  const data = { batch: null, ledger: [], tags: [] };
  let loaded;
  // the first answer counts as a move: a photo taken before it waits until there is an open item
  let moving = new Promise((resolve) => (loaded = resolve));
  let chain = Promise.resolve();

  function set(batch) {
    if (!batch || batch.id !== bid) return;
    if (data.batch && batch.rev < data.batch.rev) return;
    // which item is open is kept by the server only while the batch can be edited
    if (data.batch && batch.state !== 'open') batch.cur = data.batch.cur;
    data.batch = batch;
    loaded();
    paint();
  }
  const post = (route, body, via) => app.post(`${base}/${route}`, body, via);
  const fail = (error) => app.sdk.ui.toast(errorText(error), { tone: 'error' });

  /** One edit; false when it was not kept. Photos and models change the batch meanwhile: then it
   * is said again. */
  async function send(makeBody) {
    for (let tries = 1; ; tries++) {
      try {
        set((await post('op', makeBody(data.batch.rev))).batch);
        return true;
      } catch (error) {
        if (error.code !== 'batch_changed' || tries >= OP_TRIES) {
          fail(error);
          return false;
        }
        set(error.extra?.batch);
      }
    }
  }
  function op(makeBody) {
    chain = chain.then(() => send(makeBody));
    return chain;
  }

  /** Changes which item is open. A photo taken right after waits for it. */
  function move(run) {
    moving = moving.then(run);
    return moving;
  }
  const settled = () => moving;
  /** When every change made so far has reached the server. */
  const idle = () => chain;

  async function ledger() {
    const found = await app.get(`/api/x/homebox-pack/ledger`, { batch: bid });
    data.ledger = found.rows;
    paint();
  }
  async function load() {
    set((await app.get(base)).batch);
    if (data.batch.state !== 'open') await ledger();
  }
  async function tags() {
    try {
      data.tags = (await app.get('/api/x/homebox-pack/tags')).tags;
    } catch {
      data.tags = data.tags?.length ? data.tags : null;
    }
    paint();
  }
  return { data, set, post, op, idle, move, settled, load, ledger, tags, base };
}

function itemCard(s, item, i, select) {
  const { batch } = s.data;
  const n = item.photos.length;
  const marks = [n === 1 ? '1 photo' : `${n} photos`];
  if (item.skip) marks.push('skipped');
  if (item.status === 'written') marks.push('✓');
  if (item.status === 'error') marks.push('✗');
  if (item.status === 'unsure') marks.push('?');
  const first = item.primary || item.photos[0]?.pid;
  return el(
    'li',
    {},
    el(
      'button',
      {
        type: 'button',
        class: `pk-card${item.key === batch.cur ? ' cur' : ''}${item.skip ? ' skip' : ''}`,
        testid: `pack-item-${item.key}`,
        'aria-current': item.key === batch.cur ? 'true' : null,
        onclick: () => select(item.key),
      },
      first
        ? el('img', { src: `${s.base}/photos/${first}?thumb=1`, alt: '' })
        : el('span', { class: 'pk-nophoto', 'aria-hidden': 'true' }, '＋'),
      el('span', { class: 'pk-card-name' }, L.itemTitle(item, i)),
      el('span', { class: 'pk-muted' }, marks.join(' · ')),
    ),
  );
}

function notes(state, batch) {
  return [
    state &&
      !state.homebox.configured && [
        alertLine('Homebox is not set up.', 'pack-setup'),
        muted(state.homebox.text),
      ],
    state &&
      !state.models.vision.on &&
      muted('No picture model is set up. Everything works by hand.', { testid: 'pack-models' }),
    batch.state === 'writing' && muted('Writing to Homebox…', { testid: 'pack-state' }),
    batch.state === 'partial' &&
      muted('Written in part. Nothing is made twice by Retry.', { testid: 'pack-state' }),
    batch.state === 'done' && muted('Written to Homebox.', { testid: 'pack-state' }),
  ];
}

/** The head of the screen: where the batch goes, and the two things done to it as a whole. */
function head(app, bid, batch) {
  const copy = button('Copy link', 'pack-copy-link', async () => {
    const ok = await app.sdk.ui.copy(L.packUrl(location.origin, bid));
    app.sdk.ui.toast(ok ? 'Link copied' : 'The link could not be copied');
  });
  const drop = button('Discard', 'pack-discard', async () => {
    const sure = await app.sdk.ui.confirm({
      title: 'Discard this batch?',
      body: 'Its photos are deleted. What is already in Homebox stays there.',
      confirmLabel: 'Discard',
      danger: true,
    });
    if (!sure) return;
    try {
      await app.post(`/api/x/homebox-pack/batches/${bid}/discard`, {}, 'click');
      app.go('');
    } catch (error) {
      app.sdk.ui.toast(errorText(error), { tone: 'error' });
    }
  });
  drop.disabled = batch.state === 'writing';
  const path = batch.target.path.length ? batch.target.path.join(' › ') : batch.target.name;
  const back = button('‹ All batches', 'pack-back', () => app.go(''), { class: 'btn quiet' });
  return [
    el('div', { class: 'pk-toolbar' }, back, el('div', { class: 'pk-actions' }, copy, drop)),
    el('h2', { testid: 'pack-path' }, path),
  ];
}

/** Take photo, From files, Next item and Review, with the inputs and the camera behind them. */
function captureBar(app, s, { bid, root, nextItem, review }) {
  const queue = uploads(app.sdk);
  const add = (files, src) => s.settled().then(() => queue.add(bid, s.data.batch.cur, files, src));
  const capture = filePicker('pack-shoot', { capture: 'environment' }, (f) => add(f, 'phone'));
  const gallery = filePicker('pack-gallery', { multiple: true }, (f) => add(f, 'file'));
  let camera = null;
  let refused = false;

  async function take() {
    if (refused || !canUseCamera()) return capture.click();
    try {
      // the view says where first photos go: ask, the server may have other settings by now
      const state = await app.cache.refresh().catch(app.cache.peek);
      camera = await openCamera(root, {
        onShot: (blob) => add([blob], 'phone'),
        onNext: nextItem,
        onClose: () => (camera = null),
        label: () => {
          const { batch } = s.data;
          return L.itemTitle(L.itemAt(batch, batch.cur), L.indexOf(batch, batch.cur));
        },
        where: state?.auto_describe ? whereParts('auto', state.models.vision) : null,
      });
    } catch {
      refused = true;
      app.sdk.ui.toast('The camera is not available. Press Take photo again to use your phone’s.');
      capture.click();
    }
  }

  const shoot = button('Take photo', 'pack-shoot-btn', take, { class: 'btn primary pk-main' });
  const files = button('From files', 'pack-gallery-btn', () => gallery.click());
  const next = button('Next item', 'pack-next', nextItem);
  const look = button('Review', 'pack-review', review);
  // until the batch is there; `update` turns them on
  shoot.disabled = files.disabled = next.disabled = look.disabled = true;
  const bar = el('div', { class: 'pk-bar' }, shoot, next, look, files, capture, gallery);
  return {
    bar,
    add,
    update(batch, blocked) {
      const open = batch.state === 'open';
      shoot.disabled = files.disabled = next.disabled = !open;
      const n = batch.items.filter((it) => !it.skip).length;
      look.textContent = `Review (${n})`;
      look.disabled = Boolean(blocked) || batch.state === 'writing' || batch.state === 'done';
    },
    close: () => camera?.close(),
    refresh: () => camera?.refresh(),
  };
}

function blockedReason(state, batch) {
  if (state && !state.homebox.configured) return 'Homebox is not set up.';
  if (batch.state !== 'open') return '';
  return L.canReview(batch).why;
}

function skeleton() {
  const parts = {
    head: el('header', { class: 'pk-head' }),
    notes: el('div', { class: 'pk-notes' }),
    queue: el('p', { class: 'pk-queue', role: 'status' }),
    items: el('ul', { class: 'pk-items', testid: 'pack-items' }),
    why: el('div', {}),
    review: el('div', { class: 'pk-review' }),
    editor: el('div', {}),
  };
  const columns = el(
    'div',
    { class: 'pk-cols' },
    el('div', { class: 'pk-left' }, parts.items),
    el('div', { class: 'pk-right' }, parts.why, parts.review, parts.editor),
  );
  parts.root = el('div', { class: 'pk-batch' }, parts.head, parts.notes, parts.queue, columns);
  return parts;
}

/** What the editor and the review may do with the batch. */
function context(app, s) {
  const ctx = {
    app,
    batch: () => s.data.batch,
    setBatch: (b) => s.set(b),
    ledger: () => s.data.ledger,
    tags: () => s.data.tags,
    thumb: (pid) => `${s.base}/photos/${pid}?thumb=1`,
    op: (make) => s.op(make),
    // what reads or uses the fields waits for the edits made before it
    post: (route, body, via) => s.idle().then(() => s.post(route, body, via)),
    act: async (route, body) => s.set((await ctx.post(route, body, 'click')).batch),
    refresh: () =>
      s
        .load()
        .then(s.ledger)
        .catch(() => {}),
  };
  return ctx;
}

/** Draws the screen from what the store holds; the open item keeps its editor. */
function painter({ app, s, bid, parts, ctx, camera, review }) {
  const queue = uploads(app.sdk);
  let editor = null;
  let timer = null;

  function paintEditor(batch) {
    const key = L.itemAt(batch, batch.cur) ? batch.cur : batch.items[0].key;
    if (editor?.key !== key) {
      editor?.destroy();
      editor = mountEditor(parts.editor, ctx, key);
    }
    editor.update();
  }

  const select = (key) =>
    s.move(async () => {
      if (key === s.data.batch.cur) return;
      await editor?.flush();
      if (s.data.batch.state === 'open') return s.op((rev) => L.op.current(rev, key));
      s.data.batch.cur = key;
      paint();
    });

  function paint() {
    const { batch } = s.data;
    if (!batch) return;
    const state = app.cache.peek();
    clear(parts.head, head(app, bid, batch));
    clear(parts.notes, notes(state, batch));
    const sending = queue.state();
    parts.queue.textContent = queueText(sending);
    parts.queue.dataset.testid = sending.offline ? 'pack-offline' : 'pack-queue';
    clear(
      parts.items,
      batch.items.map((item, i) => itemCard(s, item, i, select)),
    );
    paintEditor(batch);
    const unset = Boolean(state && !state.homebox.configured);
    camera().update(batch, unset);
    clear(parts.why, unset && muted('Review is not possible: Homebox is not set up.'));
    review.update();
    poll(batch);
  }

  const working = (status) => status === 'queued' || status === 'thinking';
  function poll(batch) {
    clearTimeout(timer);
    const busy =
      batch.state === 'writing' ||
      batch.items.some((it) => working(it.ai?.status) || working(it.cls?.status));
    // events tell of changes; this catches one that was missed while work runs
    if (busy) timer = setTimeout(() => ctx.refresh(), POLL_MS);
  }

  return {
    paint,
    flush: () => editor?.flush(),
    destroy() {
      clearTimeout(timer);
      editor?.flush();
      editor?.destroy();
      editor = null;
    },
  };
}

export function mountBatch(host, app, bid) {
  const parts = skeleton();
  const queue = uploads(app.sdk);
  let view = null;
  let camera = null;
  let gone = false;
  const s = store(app, bid, () => !gone && view.paint());
  const ctx = context(app, s);
  const review = mountReview(parts.review, ctx);
  const nextItem = () =>
    s.move(async () => {
      await view.flush();
      await s.op((rev) => L.op.newItem(rev));
      camera.refresh();
    });
  const openReview = async () => {
    await view.flush();
    const why = blockedReason(app.cache.peek(), s.data.batch);
    if (why) return review.say(why);
    await review.open();
  };
  camera = captureBar(app, s, { bid, root: parts.root, nextItem, review: openReview });
  view = painter({ app, s, bid, parts, ctx, camera: () => camera, review });
  parts.root.append(camera.bar);
  host.append(parts.root);
  const stopPaste = acceptFiles(parts.root, camera.add, () => s.data.batch?.state === 'open');

  const stopQueue = queue.subscribe((state, batch) => {
    if (batch) s.set(batch);
    if (state.error) app.sdk.ui.toast(errorText(state.error), { tone: 'error' });
    if (!gone) view.paint();
  });

  let past = null;
  s.load().then(
    () => s.tags(),
    (error) => {
      if (gone) return;
      parts.root.remove();
      // removed after a while, but what it wrote can still be undone
      if (error.status === 404) past = mountPast(host, app, bid, error);
      else clear(host, alertLine(errorText(error)));
    },
  );

  return {
    changed(data) {
      if (data?.id !== bid) return;
      if (data.rev === null || data.rev !== s.data.batch?.rev) ctx.refresh();
    },
    repaint: () => view.paint(),
    destroy() {
      view.destroy();
      past?.destroy();
      gone = true;
      camera.close();
      stopQueue();
      stopPaste();
      parts.root.remove();
    },
  };
}
