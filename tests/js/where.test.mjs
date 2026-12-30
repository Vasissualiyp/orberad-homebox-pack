import test from 'node:test';
import assert from 'node:assert/strict';
import {
  createStateCache,
  sendTo,
  whereParts,
} from '../../src/orberad_homebox_pack/static/where.js';

const here = { on: true, destination: 'the computer that runs Orberad', where: 'here' };
const outside = { on: true, destination: 'OpenAI (api.openai.com)', where: 'outside' };

test('the line says what is sent and where to', () => {
  assert.equal(
    whereParts('describe', outside).join(''),
    'Sends this photo and your tag names to OpenAI (api.openai.com), outside.',
  );
  assert.equal(
    whereParts('describe', here).join(''),
    'Sends this photo and your tag names to the computer that runs Orberad.',
  );
  assert.equal(
    whereParts('fill', here).join(''),
    'Sends this note, the place and your tag names to the computer that runs Orberad.',
  );
  assert.ok(whereParts('auto', outside).join('').startsWith('First photos are sent by themselves'));
  assert.equal(whereParts('describe', { on: false }), null);
  assert.equal(whereParts('fill', undefined), null);
});

test('a press names the place that is shown, and learns of another one', async () => {
  const places = [here, outside];
  const cache = createStateCache(async () => ({ models: { text: places.shift() } }));
  assert.equal(cache.peek(), null);
  await cache.refresh();
  const told = [];
  let painted = 0;
  const app = {
    cache,
    repaint: () => painted++,
    sdk: { ui: { toast: (text) => told.push(text) } },
  };
  const sent = [];
  await sendTo(app, 'text', async (to) => void sent.push(to));
  assert.deepEqual(sent, [here.destination]);
  assert.deepEqual(told, []);
  await sendTo(app, 'text', async () => {
    throw Object.assign(new Error('another place'), { code: 'destination_changed' });
  });
  assert.deepEqual(told, ['another place']);
  assert.equal(painted, 1);
  assert.equal(cache.peek().models.text, outside);
});
