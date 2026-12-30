// The dry run with every value, the two presses that write, and what came of it: progress,
// retry, the items whose outcome is unknown, and undo.

import { button, clear, el, errorText, muted } from './dom.js';
import * as L from './packlogic.js';

export const ARM_MS = 4000;
export const CHANGED = 'The batch changed: review again';
export const UNDO_NOTE = 'Undo deletes items. Tags that were created stay in Homebox.';
const STEPS = { finish: 'will be finished', check: 'will be checked first' };

/** A button that does its thing on the second press within four seconds. */
export function twice(label, armedLabel, testid, run, attrs = {}) {
  let timer = null;
  const node = button(label, testid, async () => {
    if (!timer) {
      node.textContent = armedLabel;
      node.classList.add('armed');
      timer = setTimeout(() => {
        timer = null;
        node.textContent = label;
        node.classList.remove('armed');
      }, ARM_MS);
      return;
    }
    clearTimeout(timer);
    timer = null;
    node.disabled = true;
    await run();
  });
  for (const [name, value] of Object.entries(attrs)) if (value) node.setAttribute(name, value);
  return node;
}

function createdItem(ctx, create, i) {
  const tags = [
    ...create.tags.map((t) => el('span', { class: 'pk-tag' }, t.name)),
    ...create.new_tags.map((name) =>
      el('span', { class: 'pk-tag new' }, name, ' ', el('em', {}, 'new')),
    ),
  ];
  return el(
    'li',
    { class: 'pk-plan-item', testid: `pack-plan-${create.key}` },
    el('strong', {}, create.name || `Item ${i + 1}`),
    el('span', {}, ` × ${create.quantity}`),
    STEPS[create.step] && muted(STEPS[create.step]),
    create.description && el('p', { class: 'pk-plan-desc' }, create.description),
    tags.length > 0 && el('div', { class: 'pk-tags' }, tags),
    el(
      'div',
      { class: 'pk-plan-photos' },
      create.photos.map((p) =>
        el(
          'span',
          { class: `pk-photo small${p.primary ? ' primary' : ''}` },
          el('img', { src: ctx.thumb(p.pid), alt: '' }),
          p.primary &&
            el('span', { class: 'pk-star', role: 'img', 'aria-label': 'primary photo' }, '★'),
        ),
      ),
    ),
  );
}

function planPanel(ctx, plan, { write, close }) {
  const count = plan.creates.length;
  const press = twice(
    'Write to Homebox',
    `Press again to write ${count} ${count === 1 ? 'item' : 'items'}`,
    'pack-write',
    write,
  );
  press.classList.add('primary');
  press.disabled = plan.problems.length > 0 || !count;
  return el(
    'section',
    { class: 'pk-panel', testid: 'pack-plan' },
    el('h3', {}, 'Review'),
    el('p', { class: 'pk-plan-title' }, L.planTitle(plan)),
    plan.problems.map((text) => el('p', { class: 'pk-alert', testid: 'pack-problem' }, text)),
    plan.notes.map((text) => muted(text, { testid: 'pack-plan-note' })),
    el(
      'ol',
      { class: 'pk-plan-list' },
      plan.creates.map((c, i) => createdItem(ctx, c, i)),
    ),
    el('div', { class: 'pk-actions' }, press, button('Close', 'pack-plan-close', close)),
  );
}

async function guard(ctx, run) {
  try {
    await run();
  } catch (error) {
    ctx.app.sdk.ui.toast(errorText(error), { tone: 'error' });
    ctx.refresh();
  }
}

/** Undo: the server says what may be deleted; a second press on the answer deletes it. */
export function undoButton(ctx, keys, label, testid) {
  const slot = el('span', { class: 'pk-undo' });
  const ask = () =>
    guard(ctx, async () => {
      const found = await ctx.post('undo-plan', keys ? { keys } : {});
      const ok = found.plan.rows.filter((row) => row.ok);
      if (!ok.length) {
        const why = found.plan.rows.find((row) => row.why)?.why;
        clear(slot, muted(why || 'Nothing to undo.', { testid: 'pack-undo-note' }));
        return;
      }
      const noun = ok.length === 1 ? 'item' : 'items';
      const sure = twice(
        `Delete ${ok.length} ${noun} from Homebox`,
        `Press again to delete ${ok.length} ${noun}`,
        `${testid}-confirm`,
        () =>
          guard(ctx, async () => {
            const res = await ctx.post('undo', { digest: found.plan.digest }, 'click');
            const kept = res.rows.filter((row) => !row.done && row.why);
            for (const row of kept) {
              ctx.app.sdk.ui.toast(`${row.name}: ${row.why}`, { tone: 'warn' });
            }
            ctx.refresh();
          }),
      );
      sure.classList.add('danger');
      clear(slot, sure);
    });
  slot.append(button(label, testid, ask));
  return slot;
}

function unsureButtons(ctx, key) {
  const decide = (as) => () =>
    guard(ctx, async () => {
      ctx.setBatch((await ctx.post('resolve', { key, as }, 'click')).batch);
    });
  return el(
    'span',
    { class: 'pk-actions' },
    button('It is in Homebox', `pack-unsure-there-${key}`, decide('there')),
    button('Make it again', `pack-unsure-new-${key}`, decide('new')),
  );
}

function addedPanel(ctx, batch, ledger, retry) {
  const rows = L.addedRows(batch, ledger);
  if (!rows.length && batch.state === 'open') return null;
  const undoable = rows.filter((r) => ledger.some((l) => l.key === r.key && !l.undone));
  const there = batch.items.filter((it) => it.status === 'written' && !it.hb_id);
  const progress = batch.state === 'writing' && batch.progress;
  return el(
    'section',
    { class: 'pk-panel', testid: 'pack-added' },
    el('h3', {}, 'In Homebox'),
    progress &&
      el(
        'p',
        { role: 'status', testid: 'pack-progress' },
        `Writing: ${progress.done} of ${progress.total} done…`,
      ),
    el(
      'ul',
      { class: 'pk-added-list' },
      rows.map((row) =>
        el(
          'li',
          { class: row.ok ? 'ok' : 'bad', testid: `pack-added-row-${row.key}` },
          el('span', {}, row.text + (row.undone ? ' · undone' : '')),
          row.unsure && batch.state === 'partial' && unsureButtons(ctx, row.key),
          undoable.some((r) => r.key === row.key) &&
            batch.state !== 'writing' &&
            undoButton(ctx, [row.key], 'Undo', `pack-undo-${row.key}`),
        ),
      ),
    ),
    there.length > 0 && muted('Items you marked as there: finish it in Homebox.'),
    batch.state === 'partial' && button('Retry', 'pack-retry', retry, { class: 'btn primary' }),
    undoable.length > 1 &&
      batch.state !== 'writing' &&
      undoButton(ctx, null, 'Undo all', 'pack-undo-all'),
    ledger.length > 0 && muted(UNDO_NOTE),
  );
}

/** All that the panel under "In Homebox" is made from. */
export function shownFacts(batch, ledger) {
  const items = batch.items.map((it) => {
    const photos = it.written_photos?.length;
    return [it.key, it.name, it.status, it.error, it.hb_id, photos];
  });
  const rows = ledger.map((row) => [row.key, row.undone]);
  return JSON.stringify([batch.state, batch.progress, items, rows]);
}

/**
 * `ctx`: {app, batch(), setBatch(batch), ledger(), thumb(pid), post(route, body, via),
 * refresh()}. A change of the batch closes an open review.
 */
export function mountReview(host, ctx) {
  const said = el('div', {});
  const planned = el('div', {});
  const added = el('div', {});
  host.append(said, planned, added);
  let rev = null;
  let shown = '';

  function close(message) {
    rev = null;
    clear(planned);
    clear(said, message && muted(message, { testid: 'pack-review-note', role: 'status' }));
  }

  async function write(plan) {
    try {
      const found = await ctx.post('write', { digest: plan.digest }, 'click');
      close();
      ctx.setBatch(found.batch);
    } catch (error) {
      close(error.code === 'plan_changed' ? CHANGED : errorText(error));
      ctx.refresh();
    }
  }

  async function open() {
    close();
    try {
      const found = await ctx.post('plan', {});
      rev = ctx.batch().rev;
      const run = () => write(found.plan);
      clear(planned, planPanel(ctx, found.plan, { write: run, close: () => close() }));
      planned.scrollIntoView({ block: 'start' });
    } catch (error) {
      close(`Review failed: ${errorText(error)}`);
      said.scrollIntoView({ block: 'nearest' });
    }
  }

  return {
    open,
    update() {
      const batch = ctx.batch();
      if (rev !== null && batch.rev !== rev) close(CHANGED);
      // drawn again only when what it shows differs: a redraw would lose an armed button
      const view = shownFacts(batch, ctx.ledger());
      if (view === shown) return;
      shown = view;
      clear(added, addedPanel(ctx, batch, ctx.ledger(), open));
    },
    say: (message) => close(message),
  };
}
