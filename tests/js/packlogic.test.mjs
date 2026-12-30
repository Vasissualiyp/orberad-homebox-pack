import test from 'node:test';
import assert from 'node:assert/strict';
import * as L from '../../src/orberad_homebox_pack/static/packlogic.js';

const uuid = (n) => '9a9a9a9a-0000-4000-8000-' + String(n).padStart(12, '0');
const item = (key, extra = {}) => ({
  key,
  name: '',
  description: '',
  quantity: 1,
  tags: [],
  new_tags: [],
  photos: [],
  primary: null,
  skip: false,
  ai: { status: 'idle', error: null, prev: {}, suggested_tags: [], ai_new: [], model: null },
  status: 'pending',
  error: null,
  hb_id: null,
  written_photos: [],
  ...extra,
});

test('the limits are those of the server', () => {
  assert.deepEqual(L.LIM, {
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
  });
});

test('a picture is made smaller in proportion, never larger', () => {
  assert.deepEqual(L.fitSide(3200, 1600, 1600), { w: 1600, h: 800 });
  assert.deepEqual(L.fitSide(900, 2400, 1600), { w: 600, h: 1600 });
  assert.deepEqual(L.fitSide(640, 480, 1600), { w: 640, h: 480 });
  assert.deepEqual(L.fitSide(512, 300, 256), { w: 256, h: 150 });
  const r = L.fitSide(1999, 1001, 500);
  assert.ok(Number.isInteger(r.w) && Number.isInteger(r.h));
  assert.ok(Math.max(r.w, r.h) <= 500);
});

test('why a batch cannot be reviewed yet', () => {
  const batch = {
    items: [
      item('i1', { name: 'Reel', photos: ['p1', 'p2'], new_tags: ['Metal'] }),
      item('i2', { name: '  ', photos: ['p3'], new_tags: ['metal', 'Loud'] }),
      item('i3', { name: 'Old mask', skip: true, photos: ['p4'], new_tags: ['Ignored'] }),
    ],
  };
  assert.deepEqual(L.canReview(batch), {
    ok: false,
    why: '1 items have no name: name or skip them',
  });
  const named = batch.items.map((x) => (x.key === 'i2' ? { ...x, name: 'Clip' } : x));
  assert.deepEqual(L.canReview({ items: named }), { ok: true, why: '' });
  assert.equal(L.canReview({ items: [item('i1'), item('i2')] }).why.startsWith('2 items'), true);
  const nothing = { ok: false, why: 'nothing to write' };
  assert.deepEqual(L.canReview({ items: [item('i1', { skip: true })] }), nothing);
  assert.deepEqual(L.canReview({ items: [] }), nothing);
});

test('finding items, titles and moves', () => {
  const batch = { items: [item('i1', { name: 'Glue' }), item('i2'), item('i3', { name: 'Tray' })] };
  assert.equal(L.indexOf(batch, 'i2'), 1);
  assert.equal(L.indexOf(batch, 'gone'), -1);
  assert.equal(L.itemAt(batch, 'i3').name, 'Tray');
  assert.equal(L.itemAt(batch, 'gone'), null);
  assert.equal(L.itemTitle({ name: ' Wire ' }, 0), 'Wire');
  assert.equal(L.itemTitle({ name: '' }, 1), 'Item 2');
  assert.equal(L.itemTitle({}, 6), 'Item 7');
  assert.equal(L.moveBefore(batch, 'i2', -1), 'i1');
  assert.equal(L.moveBefore(batch, 'i1', -1), undefined);
  assert.equal(L.moveBefore(batch, 'i1', 1), 'i3');
  assert.equal(L.moveBefore(batch, 'i2', 1), null);
  assert.equal(L.moveBefore(batch, 'i3', 1), undefined);
});

test('the line that says what the picture model is doing', () => {
  assert.equal(L.aiText({ status: 'thinking' }), 'AI: thinking…');
  assert.equal(L.aiText({ status: 'queued' }), 'AI: thinking…');
  assert.equal(L.aiText({ status: 'ok' }), 'AI: suggested, edit freely');
  const failed = { status: 'failed', error: 'too slow' };
  assert.equal(L.aiText(failed), 'AI: failed (too slow), press Describe');
  assert.equal(L.aiText({ status: 'failed', error: null }), 'AI: failed (failed), press Describe');
});

test('which tag chips come first and what each is', () => {
  const allTags = [
    { id: 't1', name: 'Ropes' },
    { id: 't2', name: 'Masks' },
    { id: 't3', name: 'Bells' },
    { id: 't4', name: 'Wigs' },
    { id: 't5', name: 'Capes' },
  ];
  const it = item('i1', {
    tags: ['t1'],
    new_tags: ['Plastic'],
    ai: {
      ...item('x').ai,
      suggested_tags: ['t1', 't2'],
      ai_new: ['Plastic', 'rubber', 'Rubber'],
    },
  });
  const batch = { items: [it, item('i2', { tags: ['t3'] }), item('i3', { tags: ['t3', 't5'] })] };
  const before = JSON.stringify({ allTags, it, batch });
  const res = L.tagChips(it, allTags, batch, 0);
  assert.equal(
    JSON.stringify({ allTags, it, batch }),
    before,
    'the arguments are left as they were',
  );
  assert.deepEqual(
    res.chips.map((c) => [c.id, c.name, c.on, c.kind]),
    [
      ['t1', 'Ropes', true, 'tag'],
      ['new:Plastic', 'Plastic', true, 'new'],
      ['t2', 'Masks', false, 'ai'],
      ['new:rubber', 'rubber', false, 'new'],
      ['t3', 'Bells', false, 'used'],
      ['t5', 'Capes', false, 'used'],
      ['t4', 'Wigs', false, 'all'],
    ],
  );
  assert.deepEqual([res.page, res.pages], [0, 1]);
});

test('many tags come in pages that cannot be left', () => {
  const allTags = Array.from({ length: 17 }, (_, i) => ({
    id: uuid(i + 1),
    name: String.fromCharCode(81 - i) + ' part',
  }));
  const it = item('i1', { tags: [allTags[3].id] });
  const first = L.tagChips(it, allTags, { items: [it] }, 0);
  assert.deepEqual([first.chips.length, first.pages, first.page], [12, 2, 0]);
  assert.deepEqual([first.chips[0].id, first.chips[0].kind], [allTags[3].id, 'tag']);
  const second = L.tagChips(it, allTags, { items: [it] }, 1);
  assert.deepEqual([second.chips.length, second.page], [5, 1]);
  const names = first.chips.slice(1).map((c) => c.name);
  assert.deepEqual(
    names,
    names.slice().sort((a, b) => a.localeCompare(b)),
  );
  assert.equal(L.tagChips(it, allTags, { items: [it] }, 50).page, 1);
  assert.equal(L.tagChips(it, allTags, { items: [it] }, -2).page, 0);
  const small = L.tagChips(it, allTags, { items: [it] }, 0, 6);
  assert.deepEqual([small.chips.length, small.pages], [6, 3]);
});

test('a press on a chip, and no more tags than an item may have', () => {
  const tags = Array.from({ length: 9 }, (_, i) => uuid(i + 1));
  const full = item('i1', { tags, new_tags: ['Tin'] });
  const refused = L.toggleChip(full, { id: uuid(70), name: 'More', on: false, kind: 'all' });
  assert.deepEqual(refused, { tags });
  assert.deepEqual(
    L.toggleChip(full, { id: uuid(1), name: 'x', on: true, kind: 'tag' }).tags,
    tags.slice(1),
  );
  const tin = { id: 'new:Tin', name: '+Tin', on: true, kind: 'new' };
  assert.deepEqual(L.toggleChip(full, tin), { new_tags: [] });
  const wax = { id: 'new:Wax', name: '+Wax', on: false, kind: 'new' };
  assert.deepEqual(L.toggleChip(full, wax), { new_tags: ['Tin'] });
  const room = item('i2', { tags: tags.slice(0, 7), new_tags: ['Tin'] });
  assert.deepEqual(L.toggleChip(room, wax), { new_tags: ['Tin', 'Wax'] });
  assert.deepEqual(L.toggleChip(room, { id: uuid(70), name: 'More', on: false, kind: 'all' }), {
    tags: [...tags.slice(0, 7), uuid(70)],
  });
  assert.deepEqual(L.toggleChip(item('i3'), wax), { new_tags: ['Wax'] });
});

test('each op is sent with the fields the server takes', () => {
  const o = L.op;
  assert.deepEqual(o.newItem(2), { op: 'item-new', expect_rev: 2 });
  assert.deepEqual(o.newItem(2, 'i4'), { op: 'item-new', expect_rev: 2, after: 'i4' });
  const set = { op: 'item-set', expect_rev: 9, key: 'i2', name: 'Hook' };
  assert.deepEqual(o.set(9, 'i2', { name: 'Hook' }), set);
  assert.deepEqual(o.current(1, 'i3'), { op: 'current', expect_rev: 1, key: 'i3' });
  assert.deepEqual(o.skip(1, 'i3', 1), { op: 'skip', expect_rev: 1, key: 'i3', skip: true });
  assert.deepEqual(o.primary(2, 'i1', 'p9'), {
    op: 'primary',
    expect_rev: 2,
    key: 'i1',
    pid: 'p9',
  });
  assert.deepEqual(o.move(2, 'p9', 'new-after'), {
    op: 'photo-move',
    expect_rev: 2,
    pid: 'p9',
    to: 'new-after',
  });
  assert.deepEqual(o.del(3, 'p9'), { op: 'photo-delete', expect_rev: 3, pid: 'p9' });
  assert.deepEqual(o.split(3, 'i1', 'p9'), { op: 'split', expect_rev: 3, key: 'i1', pid: 'p9' });
  assert.deepEqual(o.merge(3, 'i1'), { op: 'merge', expect_rev: 3, key: 'i1' });
  assert.deepEqual(o.merge(3, 'i1', 'i5'), { op: 'merge', expect_rev: 3, key: 'i1', into: 'i5' });
  assert.deepEqual(o.delItem(4, 'i2'), { op: 'item-delete', expect_rev: 4, key: 'i2' });
  assert.deepEqual(o.itemMove(4, 'i2'), {
    op: 'item-move',
    expect_rev: 4,
    key: 'i2',
    before: null,
  });
  assert.deepEqual(o.ramble(5, 'i2', 'ten of them', 'replace'), {
    op: 'ramble',
    expect_rev: 5,
    key: 'i2',
    text: 'ten of them',
    mode: 'replace',
  });
});

test('the review says in one sentence what would be made', () => {
  const plan = {
    target: { name: 'Crate Seven', path: ['Branch office', 'Storeroom', 'Crate Seven'] },
    creates: [{ key: 'i1' }, { key: 'i2' }],
    new_tags: ['supplies'],
    skipped: 2,
    photos: 1,
  };
  assert.equal(
    L.planTitle(plan),
    'Add 2 items to Branch office › Storeroom › Crate Seven · 1 photo · 1 new tag (supplies) · 2 skipped',
  );
  const bare = { target: { name: 'Bin', path: [] }, creates: [{}], new_tags: [], photos: 0 };
  assert.equal(L.planTitle(bare), 'Add 1 item to Bin · 0 photos');
});

test('after a write each item says what became of it', () => {
  const batch = {
    id: 'pk-0000000b',
    items: [
      item('i1', { name: 'Reel', status: 'written', hb_id: uuid(1), written_photos: ['a', 'b'] }),
      item('i2', { name: 'Clip', status: 'error', error: 'homebox said no' }),
      item('i3', { name: 'Dock' }),
      item('i4', { name: 'Wire', status: 'written', hb_id: uuid(2), written_photos: ['c'] }),
      item('i5', { name: 'Glue', status: 'unsure', error: 'not sure' }),
    ],
  };
  const ledger = [
    { batch: 'pk-0000000b', key: 'i1', hb_id: uuid(1), undone: true },
    { batch: 'pk-0000000b', key: 'i4', hb_id: uuid(2), undone: false },
  ];
  const rows = L.addedRows(batch, ledger);
  assert.deepEqual(
    rows.map((r) => r.text),
    ['✓ Reel · 2 photos', '✗ Clip: homebox said no', '✓ Wire · 1 photo', '? Glue: not sure'],
  );
  assert.deepEqual(
    rows.map((r) => r.undone),
    [true, false, false, false],
  );
  assert.equal(rows[3].unsure, true);
  const again = { batch: 'pk-0000000b', key: 'i1', hb_id: uuid(3), undone: false };
  const remade = { ...batch.items[0], hb_id: uuid(3) };
  const second = L.addedRows({ ...batch, items: [remade] }, [...ledger, again]);
  assert.equal(second[0].undone, false); // undone once, then made again
  assert.equal(L.addedRows(batch, [])[0].undone, false);
});

test('the link of a batch, bytes as text and the caps of fields', () => {
  const want = 'https://box1.example.com/app/x/homebox-pack/b/pk-0000000c';
  assert.equal(L.packUrl('https://box1.example.com', 'pk-0000000c'), want);
  assert.equal(L.packUrl('https://box1.example.com/', 'pk-0000000c'), want);
  const bytes = Uint8Array.from({ length: 70000 }, (_, i) => (i * 7) % 256);
  const b64 = L.bytesToB64(bytes);
  assert.equal(b64, Buffer.from(bytes).toString('base64'));
  assert.equal(L.clean('name', '  Reel  '), 'Reel');
  assert.equal(L.clean('name', 'n'.repeat(130)).length, L.LIM.nameMax);
  assert.equal(L.clean('description', 'd'.repeat(1500)).length, L.LIM.descMax);
  assert.equal(L.clean('quantity', ' 12 '), 12);
  assert.equal(L.clean('quantity', 0), 1);
  assert.equal(L.clean('quantity', -8), 1);
  assert.equal(L.clean('quantity', 55555), L.LIM.qtyMax);
  assert.equal(L.clean('quantity', 'many'), 1);
  assert.equal(L.clean('quantity', 4.7), 4);
});

test('what the live page says at each moment', () => {
  const live = (extra = {}) => ({
    state: 'open',
    cur: 'i1',
    target: { name: 'Crate Eight', path: ['Storeroom', 'Crate Eight'] },
    items: [item('i1'), item('i2', { name: 'Paper clips' })],
    ...extra,
  });
  assert.equal(L.liveText(null), L.WAITING);
  assert.equal(L.liveText(undefined), L.WAITING);
  assert.equal(L.liveText({ batch: null }), L.WAITING);
  assert.equal(L.liveText(live()), 'Add to Crate Eight · item 1');
  assert.equal(L.liveText({ batch: live({ cur: 'i2' }) }), 'Add to Crate Eight · item 2');
  assert.equal(L.liveText(live({ state: 'writing' })), 'Adding…');
  assert.equal(L.liveText(live({ state: 'done', cur: 'i2' })), '✓ added Paper clips');
  assert.equal(L.liveText(live({ state: 'partial', cur: 'i2' })), '✓ added Paper clips');
  assert.equal(L.liveText(live({ state: 'done' })), L.WAITING);
});
