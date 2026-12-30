// Packing by photo: the pure logic of the page. No DOM, no fetch, no storage: everything here is
// deterministic and tested with node.

export const LIM = {
  photoSide: 1600,
  thumbSide: 256,
  ladder: [0.82, 0.72, 0.62, 0.5],
  photoMax: 1500000,
  thumbMax: 64000,
  nameMax: 100,
  descMax: 1000,
  qtyMax: 9999,
  tagsPerItem: 10,
  chipsPerPage: 12,
  inflight: 2,
  retries: 3,
};

export const num = (v, def = 0) => {
  const n = Number(v);
  return Number.isFinite(n) ? n : def;
};
export const tagName = (t) => String(t == null ? '' : t).trim();
export const casefold = (s) => String(s == null ? '' : s).toLowerCase();

/** Fit (w, h) inside a max x max box keeping the aspect ratio, integer sides, never upscaled. */
export function fitSide(w, h, max) {
  const W = Math.max(0, num(w)),
    H = Math.max(0, num(h)),
    M = Math.max(1, num(max, 1));
  if (!W || !H) return { w: Math.round(W), h: Math.round(H) };
  if (W <= M && H <= M) return { w: Math.round(W), h: Math.round(H) };
  const s = M / Math.max(W, H);
  return { w: Math.max(1, Math.round(W * s)), h: Math.max(1, Math.round(H * s)) };
}

export { tagChips, toggleChip } from './chips.js';

export const itemsOf = (batch) =>
  batch && Array.isArray(batch.items) ? batch.items.filter(Boolean) : [];
const photosOf = (item) => (item && Array.isArray(item.photos) ? item.photos : []);
const nameOf = (item) => String((item && item.name) || '').trim();

/** Local mirror of the plan's blocking problems (the notes about missing photos do not block). */
export function canReview(batch) {
  const active = itemsOf(batch).filter((it) => !it.skip);
  if (!active.length) return { ok: false, why: 'nothing to write' };
  const unnamed = active.filter((it) => !nameOf(it)).length;
  if (unnamed) return { ok: false, why: `${unnamed} items have no name: name or skip them` };
  return { ok: true, why: '' };
}

export function indexOf(batch, key) {
  const items = itemsOf(batch);
  for (let i = 0; i < items.length; i++) if (items[i].key === key) return i;
  return -1;
}

export function itemAt(batch, key) {
  const i = indexOf(batch, key);
  return i < 0 ? null : itemsOf(batch)[i];
}

export function itemTitle(item, i) {
  const n = nameOf(item);
  return n || 'Item ' + (num(i) + 1);
}

/** What the picture model is doing with one item. */
export function aiText(ai) {
  const st = ai && typeof ai === 'object' ? ai : {};
  if (st.status === 'failed') return `AI: failed (${st.error || 'failed'}), press Describe`;
  if (st.status === 'ok') return 'AI: suggested, edit freely';
  return 'AI: thinking…';
}

/** Request bodies for the op route of a batch, with its exact field names. */
export const op = {
  newItem: (rev, after) => ({
    op: 'item-new',
    expect_rev: rev,
    ...(after != null ? { after } : {}),
  }),
  set: (rev, key, fields) => ({ op: 'item-set', expect_rev: rev, key, ...(fields || {}) }),
  current: (rev, key) => ({ op: 'current', expect_rev: rev, key }),
  skip: (rev, key, v) => ({ op: 'skip', expect_rev: rev, key, skip: !!v }),
  primary: (rev, key, pid) => ({ op: 'primary', expect_rev: rev, key, pid }),
  move: (rev, pid, to) => ({ op: 'photo-move', expect_rev: rev, pid, to }),
  del: (rev, pid) => ({ op: 'photo-delete', expect_rev: rev, pid }),
  split: (rev, key, pid) => ({ op: 'split', expect_rev: rev, key, pid }),
  merge: (rev, key, into) => ({
    op: 'merge',
    expect_rev: rev,
    key,
    ...(into != null ? { into } : {}),
  }),
  delItem: (rev, key) => ({ op: 'item-delete', expect_rev: rev, key }),
  itemMove: (rev, key, before) => ({
    op: 'item-move',
    expect_rev: rev,
    key,
    before: before ?? null,
  }),
  ramble: (rev, key, text, mode) => ({ op: 'ramble', expect_rev: rev, key, text, mode }),
};

/** Where "Move up" (-1) or "Move down" (1) puts an item: the key it comes before, null for the
 * end, undefined when it cannot move that way. */
export function moveBefore(batch, key, dir) {
  const items = itemsOf(batch);
  const i = indexOf(batch, key);
  if (i < 0) return undefined;
  if (dir < 0) return i === 0 ? undefined : items[i - 1].key;
  if (i >= items.length - 1) return undefined;
  return items[i + 2] ? items[i + 2].key : null;
}

const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;

/** What a write would do, in one sentence, from the server's plan. */
export function planTitle(plan) {
  const path = plan.target.path.length ? plan.target.path.join(' › ') : plan.target.name;
  let title = `Add ${plural(plan.creates.length, 'item', 'items')} to ${path}`;
  title += ` · ${plural(plan.photos, 'photo', 'photos')}`;
  if (plan.new_tags.length) {
    title += ` · ${plural(plan.new_tags.length, 'new tag', 'new tags')} (${plan.new_tags.join(', ')})`;
  }
  return title + (plan.skipped ? ` · ${plan.skipped} skipped` : '');
}

/** One row per written, failed or unsure item of the batch, with its ledger undone state. */
export function addedRows(batch, ledger) {
  const b = batch && typeof batch === 'object' ? batch : {};
  const rowsIn = Array.isArray(ledger)
    ? ledger
    : ledger && Array.isArray(ledger.rows)
      ? ledger.rows
      : [];
  const out = [];
  itemsOf(b).forEach((it, i) => {
    const status = it.status || 'pending';
    if (!['written', 'error', 'unsure'].includes(status)) return;
    const key = it.key || 'i' + (i + 1);
    // an item that was undone and made again has two rows: its id tells them apart
    const led = rowsIn.find((r) =>
      it.hb_id && r.hb_id
        ? r.hb_id === it.hb_id
        : String(r.key) === String(key) && (!b.id || !r.batch || r.batch === b.id),
    );
    const undone = !!(led && led.undone);
    const name = nameOf(it) || itemTitle(it, i);
    if (status === 'written') {
      const n = Array.isArray(it.written_photos) ? it.written_photos.length : photosOf(it).length;
      out.push({
        key,
        text: `✓ ${name} · ${plural(n, 'photo', 'photos')}`,
        ok: true,
        undone,
        error: null,
      });
    } else {
      const unsure = status === 'unsure';
      const error = String(it.error || 'failed');
      const text = `${unsure ? '?' : '✗'} ${name}: ${error}`;
      out.push({ key, text, ok: false, unsure, undone, error });
    }
  });
  return out;
}

export function packUrl(origin, bid) {
  const base = String(origin == null ? '' : origin).replace(/\/+$/, '');
  return base + '/app/x/homebox-pack/b/' + bid;
}

export const WAITING = 'Waiting for a quick batch…';

/** Status text of the live page: the active quick batch, an added item, or waiting for one. */
export function liveText(liveView) {
  const raw = liveView && typeof liveView === 'object' ? liveView : null;
  const lv = raw && raw.batch !== undefined && raw.items === undefined ? raw.batch : raw;
  if (!lv) return WAITING;
  const items = Array.isArray(lv.items) ? lv.items.filter(Boolean) : [];
  const curKey = lv.cur != null ? lv.cur : null;
  let item = curKey != null ? items.find((it) => it && it.key === curKey) : null;
  if (!item && items.length) item = items[0];
  const name = item ? nameOf(item) : '';
  const state = String(lv.state || '');
  const done = state === 'done' || state === 'partial' || (item && item.status === 'written');
  if (done) return name ? '✓ added ' + name : WAITING;
  if (state === 'writing') return 'Adding…';
  const target = lv.target && typeof lv.target === 'object' ? lv.target : {};
  const path = Array.isArray(target.path) ? target.path.map((x) => tagName(x)).filter(Boolean) : [];
  const tname = tagName(target.name) || (path.length ? path[path.length - 1] : '') || 'Container';
  let idx = 1;
  if (items.length) {
    const key = curKey != null ? curKey : item && item.key;
    const pos = items.findIndex((it) => it && it.key === key);
    idx = pos >= 0 ? pos + 1 : items.length;
  }
  return `Add to ${tname} · item ${idx}`;
}

export function bytesToB64(u8) {
  const bytes = u8 instanceof Uint8Array ? u8 : new Uint8Array(u8 || []);
  let bin = '';
  for (let i = 0; i < bytes.length; i += 0x8000) {
    const chunk = bytes.subarray(i, Math.min(bytes.length, i + 0x8000));
    bin += String.fromCharCode.apply(null, chunk);
  }
  return btoa(bin);
}

/** Trim and cap a field like the server does (name, description, quantity). */
export function clean(field, v) {
  if (field === 'quantity') {
    let n = typeof v === 'number' ? v : parseInt(String(v == null ? '' : v).trim(), 10);
    if (!Number.isFinite(n)) return 1;
    n = Math.trunc(n);
    return Math.max(1, Math.min(LIM.qtyMax, n));
  }
  const s = String(v == null ? '' : v).trim();
  if (field === 'description') return s.slice(0, LIM.descMax);
  return s.slice(0, LIM.nameMax);
}
