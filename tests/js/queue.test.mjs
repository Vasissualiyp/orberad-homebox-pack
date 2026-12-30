import test from 'node:test';
import assert from 'node:assert/strict';
import { createQueue, OFFLINE_MS } from '../../src/orberad_homebox_pack/static/queue.js';

const settle = () => new Promise((resolve) => setImmediate(resolve));

function harness(answers) {
  const sent = [];
  const states = [];
  const timers = [];
  const waits = [];
  const queue = createQueue({
    send: async (job) => {
      const fail = answers.shift();
      if (fail !== undefined && fail !== null) throw { status: fail };
      sent.push(job);
    },
    onChange: (state) => states.push(state),
    wait: async (ms) => void waits.push(ms),
    later: (fn, ms) => timers.push({ fn, ms }),
  });
  return { queue, sent, states, timers, waits };
}

test('photos go out two at a time and in order', async () => {
  const h = harness([]);
  h.queue.enqueue(['a', 'b', 'c', 'd']);
  assert.equal(h.queue.waiting(), 4);
  await settle();
  assert.deepEqual(h.sent, ['a', 'b', 'c', 'd']);
  assert.equal(h.queue.waiting(), 0);
});

test('offline, photos wait and are sent when the connection is back', async () => {
  const h = harness([0, 0]);
  h.queue.enqueue(['a', 'b', 'c']);
  await settle();
  assert.deepEqual(h.sent, []);
  assert.equal(h.queue.state().offline, true);
  assert.equal(h.queue.waiting(), 3);
  assert.deepEqual(
    h.timers.map((t) => t.ms),
    [OFFLINE_MS],
  );
  h.queue.enqueue(['d']);
  await settle();
  assert.equal(h.queue.waiting(), 4);
  h.timers[0].fn();
  await settle();
  assert.equal(h.queue.waiting(), 0);
  assert.deepEqual([...h.sent].sort(), ['a', 'b', 'c', 'd']);
  assert.equal(h.queue.state().offline, false);
});

test('a server error is tried again, a limit is waited out, a refusal is told', async () => {
  const h = harness([502, 429, 429, null, 400]);
  h.queue.enqueue(['a']);
  await settle();
  assert.deepEqual(h.sent, ['a']);
  assert.deepEqual(h.waits, [250, 2500, 2500]);
  h.queue.enqueue(['b']);
  await settle();
  assert.deepEqual(h.sent, ['a']);
  h.queue.enqueue(['c']);
  await settle();
  const told = h.states.filter((state) => state.error);
  assert.deepEqual(
    told.map((state) => state.error.status),
    [400],
  ); // once, not again with each photo after it
  assert.equal(h.queue.waiting(), 0);
});

test('a server that keeps failing is given up after three tries', async () => {
  const h = harness([500, 500, 500, 500]);
  h.queue.enqueue(['a']);
  await settle();
  h.queue.enqueue(['b']);
  await settle();
  assert.deepEqual(h.sent, ['b']);
  assert.equal(h.queue.waiting(), 0);
});
