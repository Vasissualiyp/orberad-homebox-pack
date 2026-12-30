// The open item: its photos, fields, tags and note, and the two menus.

import { button, clear, el, muted, whereLine } from './dom.js';
import { mountNote } from './note.js';
import * as L from './packlogic.js';
import { sendTo, whereParts } from './where.js';

const SAVE_AFTER_MS = 800;
const FIELDS = { name: 'pack-name', description: 'pack-desc', quantity: 'pack-qty' };

function fieldNode(name) {
  const attrs = { testid: FIELDS[name], id: `pk-${name}` };
  if (name === 'description') return el('textarea', { ...attrs, rows: 3, maxlength: 1000 });
  if (name === 'name') return el('input', { ...attrs, type: 'text', maxlength: 100 });
  return el('input', { ...attrs, type: 'number', inputmode: 'numeric', min: 1, max: 9999 });
}

const labelled = (name, text, node) =>
  el('div', { class: `pk-field pk-field-${name}` }, el('label', { for: `pk-${name}` }, text), node);

/** The three fields, saved after a pause and on leaving them. */
function fields(host, save) {
  const nodes = {};
  const timers = {};
  const kept = {};
  const unsaved = new Set(); // on their way, or refused: what is typed stays and is sent again
  async function flush(name) {
    clearTimeout(timers[name]);
    const value = L.clean(name, nodes[name].value);
    if (String(value) === String(kept[name]) && !unsaved.has(name)) return;
    kept[name] = value;
    unsaved.add(name);
    if (await save({ [name]: value })) unsaved.delete(name);
  }
  for (const name of Object.keys(FIELDS)) {
    const node = (nodes[name] = fieldNode(name));
    node.addEventListener('input', () => {
      clearTimeout(timers[name]);
      timers[name] = setTimeout(() => flush(name), SAVE_AFTER_MS);
    });
    node.addEventListener('blur', () => flush(name));
  }
  host.append(
    labelled('name', 'Name', nodes.name),
    labelled('description', 'Description', nodes.description),
    labelled('quantity', 'Quantity', nodes.quantity),
  );
  return {
    update(item, editable) {
      for (const [name, node] of Object.entries(nodes)) {
        const value = String(item[name] ?? (name === 'quantity' ? 1 : ''));
        const busy = document.activeElement === node && node.value !== String(kept[name]);
        const typed = busy || unsaved.has(name);
        if (!typed && node.value !== value) node.value = value;
        kept[name] = item[name] ?? (name === 'quantity' ? 1 : '');
        node.disabled = !editable;
      }
    },
    flush: () => Promise.all(Object.keys(nodes).map(flush)),
  };
}

function photoMenu(at, ctx, item, pid) {
  const others = ctx.batch().items.filter((other) => other.key !== item.key);
  const moveTo = () =>
    ctx.app.sdk.ui.menu(
      at,
      others.map((other) => ({
        label: L.itemTitle(other, L.indexOf(ctx.batch(), other.key)),
        run: () => ctx.op((rev) => L.op.move(rev, pid, other.key)),
      })),
      { title: 'Move to' },
    );
  ctx.app.sdk.ui.menu(
    at,
    [
      { label: 'Make primary', run: () => ctx.op((r) => L.op.primary(r, item.key, pid)) },
      { label: 'Move to…', disabled: !others.length, run: () => setTimeout(moveTo) },
      {
        label: 'Split into a new item',
        disabled: item.photos.length < 2,
        run: () => ctx.op((r) => L.op.split(r, item.key, pid)),
      },
      { label: 'Delete', danger: true, run: () => ctx.op((r) => L.op.del(r, pid)) },
    ],
    { title: 'Photo' },
  );
}

function itemMenu(at, ctx, item) {
  const batch = ctx.batch();
  const others = batch.items.filter((other) => other.key !== item.key);
  const skip = {
    label: item.skip ? 'Do not skip' : 'Skip',
    run: () => ctx.op((rev) => L.op.skip(rev, item.key, !item.skip)),
  };
  if (batch.state !== 'open') return ctx.app.sdk.ui.menu(at, [skip], { title: 'Item' });
  const move = (dir) => {
    const before = L.moveBefore(batch, item.key, dir);
    return {
      label: dir < 0 ? 'Move up' : 'Move down',
      disabled: before === undefined,
      run: () => ctx.op((rev) => L.op.itemMove(rev, item.key, before)),
    };
  };
  const mergeInto = () =>
    ctx.app.sdk.ui.menu(
      at,
      others.map((other) => ({
        label: L.itemTitle(other, L.indexOf(batch, other.key)),
        run: () => ctx.op((rev) => L.op.merge(rev, item.key, other.key)),
      })),
      { title: 'Merge into' },
    );
  ctx.app.sdk.ui.menu(
    at,
    [
      move(-1),
      move(1),
      { label: 'Merge into…', disabled: !others.length, run: () => setTimeout(mergeInto) },
      skip,
      {
        label: 'Delete',
        danger: true,
        disabled: !others.length,
        run: () => ctx.op((rev) => L.op.delItem(rev, item.key)),
      },
    ],
    { title: 'Item' },
  );
}

function photoRow(ctx, item, editable) {
  return item.photos.map((photo, i) => {
    const primary = item.primary === photo.pid;
    const node = el(
      'button',
      {
        type: 'button',
        class: `pk-photo${primary ? ' primary' : ''}`,
        testid: `pack-thumb-${photo.pid}`,
        disabled: !editable,
        'aria-label': `Photo ${i + 1}${primary ? ', primary' : ''}: actions`,
      },
      el('img', { src: ctx.thumb(photo.pid), alt: '' }),
      primary && el('span', { class: 'pk-primary-mark' }, 'primary'),
    );
    node.addEventListener('click', () => photoMenu(node, ctx, item, photo.pid));
    return node;
  });
}

function chipRow(ctx, item, editable, page, turn) {
  const tags = ctx.tags();
  if (tags === null) return muted('Tags cannot be loaded.', { testid: 'pack-tags-error' });
  const found = L.tagChips(item, tags, ctx.batch(), page);
  const chips = found.chips.map((chip) =>
    button(
      (chip.kind === 'new' ? '+ ' : '') + chip.name,
      `pack-chip-${chip.id}`,
      // the item as it is when this is sent: another tap may still be on its way
      () => {
        const now = () => L.itemAt(ctx.batch(), item.key);
        return ctx.op((rev) => L.op.set(rev, item.key, L.toggleChip(now(), chip)));
      },
      {
        class: `btn pk-chip kind-${chip.kind}${chip.on ? ' on' : ''}`,
        'aria-pressed': String(chip.on),
        disabled: !editable,
      },
    ),
  );
  if (found.pages < 2) return chips;
  const arrow = (label, testid, to) =>
    button(label, testid, () => turn(to), {
      disabled: to < 0 || to >= found.pages,
      'aria-label': to < found.page ? 'Previous tags' : 'More tags',
    });
  return [
    chips,
    el(
      'span',
      { class: 'pk-pages' },
      arrow('‹', 'pack-chips-prev', found.page - 1),
      `${found.page + 1}/${found.pages}`,
      arrow('›', 'pack-chips-next', found.page + 1),
    ),
  ];
}

/** The Describe button, what the model is doing, and where a photo goes. */
function describeRow(ctx, item, editable) {
  const state = ctx.app.cache.peek();
  const dest = state?.models.vision;
  if (!dest?.on) return null;
  const busy = ['queued', 'thinking'].includes(item.ai?.status);
  const ask = () => sendTo(ctx.app, 'vision', (to) => ctx.act('describe', { key: item.key, to }));
  return [
    button('Describe', 'pack-ai', ask, { disabled: !editable || busy || !item.photos.length }),
    whereLine(whereParts('describe', dest), 'pack-describe-where'),
    item.ai?.status !== 'idle' && muted(L.aiText(item.ai), { testid: 'pack-ai-status' }),
    state.auto_describe && whereLine(whereParts('auto', dest), 'pack-auto-where'),
  ];
}

/**
 * `ctx`: {app, batch(), tags(), thumb(pid), op(makeBody), act(route, body)}. One editor lives as
 * long as its item is open, so that typing and dictation are not cut off by a repaint.
 */
export function mountEditor(host, ctx, key) {
  const title = el('h3', { class: 'pk-title' });
  const menu = button('⋯', 'pack-item-menu', () => itemMenu(menu, ctx, current()), {
    'aria-label': 'Item actions',
  });
  const photos = el('div', { class: 'pk-photos' });
  const describe = el('div', { class: 'pk-describe' });
  const form = el('div', { class: 'pk-fields' });
  const chips = el('div', { class: 'pk-chips', role: 'group', 'aria-label': 'Tags' });
  const note = el('div', { class: 'pk-note' });
  const root = el(
    'section',
    { class: 'pk-edit', testid: 'pack-edit' },
    el('div', { class: 'pk-edit-head' }, title, menu),
    photos,
    describe,
    form,
    chips,
    note,
  );
  host.append(root);
  const current = () => L.itemAt(ctx.batch(), key);
  const set = (patch) => ctx.op((rev) => L.op.set(rev, key, patch));
  const inputs = fields(form, set);
  const noted = mountNote(note, ctx.app, {
    key,
    save: (text) => ctx.op((rev) => L.op.ramble(rev, key, text, 'replace')),
    fill: (how, to) => ctx.act('fill', { key, how, to }),
  });
  let page = 0;
  const flush = () => Promise.all([inputs.flush(), noted.flush()]);
  window.addEventListener('online', flush);

  function update() {
    const item = current();
    if (!item) return;
    const editable = ctx.batch().state === 'open';
    title.textContent = L.itemTitle(item, L.indexOf(ctx.batch(), key));
    // in a half-written batch an item that never reached Homebox can still be skipped
    const waits = ctx.batch().state === 'partial' && item.status !== 'written' && !item.hb_id;
    menu.disabled = !editable && !waits;
    clear(photos, item.photos.length ? photoRow(ctx, item, editable) : muted('No photo yet.'));
    clear(describe, describeRow(ctx, item, editable));
    clear(
      chips,
      chipRow(ctx, item, editable, page, (to) => ((page = to), update())),
    );
    inputs.update(item, editable);
    noted.update(item, editable);
  }

  return {
    key,
    update,
    flush,
    destroy() {
      window.removeEventListener('online', flush);
      noted.destroy();
      root.remove();
    },
  };
}
