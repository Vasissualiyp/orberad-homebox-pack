import test from 'node:test';
import assert from 'node:assert/strict';
import { pastBatches, UNDO_S } from '../../src/orberad_homebox_pack/static/past.js';
import { shownFacts } from '../../src/orberad_homebox_pack/static/review.js';

test('batches of the ledger that are gone but can still be undone, newest first', () => {
  const now = 2_000_000_000;
  const row = (batch, name, extra = {}) => ({ batch, name, ts: now - 60, undone: false, ...extra });
  const ledger = [
    row('pk-00000001', 'Stale', { ts: now - UNDO_S - 1 }),
    row('pk-00000002', 'Listed'),
    row('pk-00000003', 'Reel'),
    row('pk-00000003', 'Clip', { undone: true }),
    row('pk-00000004', 'Glue'),
    row('pk-00000004', 'Tray'),
  ];
  assert.deepEqual(pastBatches(ledger, new Set(['pk-00000002']), now), [
    { id: 'pk-00000004', names: ['Glue', 'Tray'] },
    { id: 'pk-00000003', names: ['Reel'] },
  ]);
  assert.deepEqual(pastBatches([], new Set(), now), []);
});

test('the panel of written items is drawn again only when what it shows differs', () => {
  const item = { key: 'i1', name: 'Reel', status: 'written', written_photos: ['a'] };
  const batch = { state: 'done', progress: null, items: [item] };
  const ledger = [{ key: 'i1', undone: false, updated_at: '2030-03-04T09:00:00Z' }];
  const first = shownFacts(batch, ledger);
  const later = [{ ...ledger[0], updated_at: '2030-03-04T09:00:05Z' }];
  assert.equal(shownFacts({ ...batch, rev: 9 }, later), first);
  assert.notEqual(shownFacts(batch, [{ ...ledger[0], undone: true }]), first);
});
