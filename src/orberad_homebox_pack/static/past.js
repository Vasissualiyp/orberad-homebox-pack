// What was written from a batch that is no longer kept: the list of its items, with undo.

import { alertLine, button, clear, el, errorText, muted } from './dom.js';
import { UNDO_NOTE, undoButton } from './review.js';

/** Undo is offered this long after a write; the server decides again for each item. */
export const UNDO_S = 7 * 86400;

/** The batches of the ledger that are not among `open` and still have something to undo. */
export function pastBatches(ledger, open, now) {
  const found = new Map();
  for (const row of ledger) {
    if (row.undone || now - row.ts > UNDO_S || open.has(row.batch)) continue;
    const names = found.get(row.batch) || [];
    found.set(row.batch, [...names, row.name]);
  }
  return [...found].map(([id, names]) => ({ id, names })).reverse();
}

export function mountPast(host, app, bid, gone) {
  const root = el('div', { class: 'pk-home', testid: 'pack-past' });
  host.append(root);
  let closed = false;
  const ctx = {
    app,
    post: (route, body, via) => app.post(`/api/x/homebox-pack/batches/${bid}/${route}`, body, via),
    refresh: () => load(),
  };

  function paint(rows) {
    const back = button('‹ All batches', 'pack-back', () => app.go(''), { class: 'btn quiet' });
    if (!rows.length) return clear(root, back, alertLine(errorText(gone)));
    const left = rows.filter((row) => !row.undone);
    clear(
      root,
      back,
      el('h2', {}, 'Written to Homebox'),
      muted('The batch and its photos are no longer kept here.'),
      el(
        'ul',
        { class: 'pk-added-list' },
        rows.map((row) =>
          el(
            'li',
            { testid: `pack-added-row-${row.key}` },
            el('span', {}, row.name + (row.undone ? ' · undone' : '')),
            !row.undone && undoButton(ctx, [row.key], 'Undo', `pack-undo-${row.key}`),
          ),
        ),
      ),
      left.length > 1 && undoButton(ctx, null, 'Undo all', 'pack-undo-all'),
      muted(UNDO_NOTE),
    );
  }

  async function load() {
    try {
      const found = await app.get('/api/x/homebox-pack/ledger', { batch: bid });
      if (!closed) paint(found.rows);
    } catch (error) {
      if (!closed) clear(root, alertLine(errorText(error)));
    }
  }

  load();
  return {
    destroy() {
      closed = true;
      root.remove();
    },
  };
}
