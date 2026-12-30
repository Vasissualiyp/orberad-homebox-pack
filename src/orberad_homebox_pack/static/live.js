// The live screen: it follows the newest quick batch and takes photos for its open item.

import { button, clear, el, errorText, filePicker, muted } from './dom.js';
import { liveText, packUrl, WAITING } from './packlogic.js';
import { queueText, uploads } from './uploads.js';
import { whereParts } from './where.js';

const POLL_MS = 3000;

/** Asks for the newest quick batch every few seconds; `now()` asks at once. */
function follow(app, onBatch, onError) {
  let timer = null;
  let gone = false;
  let asked = 0;
  async function now() {
    clearTimeout(timer);
    const mine = ++asked;
    // a notice may start the next question before this one is answered: only the last one counts
    const late = () => gone || mine !== asked;
    try {
      const found = await app.get('/api/x/homebox-pack/live');
      if (late()) return;
      onBatch(found.batch);
    } catch (error) {
      if (late()) return;
      onError(error);
    }
    timer = setTimeout(now, POLL_MS);
  }
  now();
  return {
    now,
    stop() {
      gone = true;
      clearTimeout(timer);
    },
  };
}

export function mountLive(host, app) {
  const queue = uploads(app.sdk);
  const title = el('h2', { testid: 'pack-live-title' }, WAITING);
  const status = muted('', { testid: 'pack-live-status' });
  const waiting = el('p', { class: 'pk-queue', testid: 'pack-live-queue', role: 'status' });
  const where = el('div', {});
  let batch = null;

  function add(files, src) {
    if (batch) queue.add(batch.id, batch.cur, files, src);
    else app.sdk.ui.toast('No quick batch is open. The photo was not kept.', { tone: 'error' });
  }
  const capture = filePicker('pack-live-shoot', { capture: 'environment' }, (f) => add(f, 'phone'));
  const gallery = filePicker('pack-live-gallery', {}, (f) => add(f, 'file'));
  const shoot = button('Take photo', 'pack-live-shoot-btn', () => capture.click(), {
    class: 'btn primary pk-main lg',
  });
  const files = button('From files', 'pack-live-gallery-btn', () => gallery.click());
  const open = button('Open this batch', 'pack-live-open', () => app.go(`b/${batch.id}`));
  const copy = button('Copy link', 'pack-copy-link', async () => {
    const link = packUrl(location.origin, '').replace(/b\/$/, 'live');
    app.sdk.ui.toast((await app.sdk.ui.copy(link)) ? 'Link copied' : 'The link was not copied');
  });
  const root = el(
    'div',
    { class: 'pk-home pk-live', testid: 'pack-live' },
    button('‹ All batches', 'pack-back', () => app.go(''), { class: 'btn quiet' }),
    title,
    status,
    el('div', { class: 'pk-actions' }, shoot, files, open, copy),
    where,
    waiting,
    capture,
    gallery,
  );
  host.append(root);

  function paint() {
    title.textContent = liveText(batch);
    status.textContent = batch
      ? 'Take a photo of the item'
      : 'Nothing is being packed quickly now.';
    shoot.disabled = files.disabled = !batch || batch.state !== 'open';
    open.hidden = !batch;
    waiting.textContent = queueText(queue.state());
    const state = app.cache.peek();
    const parts = state?.auto_describe ? whereParts('auto', state.models.vision) : null;
    clear(where, parts && el('p', { class: 'pk-where' }, parts.join('')));
  }

  const stop = queue.subscribe((state) => {
    if (state.error) app.sdk.ui.toast(errorText(state.error), { tone: 'error' });
    paint();
  });
  paint();
  app.cache.refresh().then(paint, () => {});
  const following = follow(
    app,
    (found) => ((batch = found), paint()),
    (error) => (status.textContent = errorText(error)),
  );
  return {
    changed: following.now,
    destroy() {
      following.stop();
      stop();
      root.remove();
    },
  };
}
