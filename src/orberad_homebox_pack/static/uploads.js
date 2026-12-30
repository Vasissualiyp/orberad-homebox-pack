// One upload queue for the whole app: photos still waiting are not lost when the person looks at
// another screen. They are kept in memory only, never in the browser's storage.

import { encodeFile } from './encode.js';
import { bytesToB64 } from './packlogic.js';
import { createQueue } from './queue.js';

let shared = null;

function create(sdk) {
  const listeners = new Set();
  let last = { waiting: 0, offline: false, error: null };

  async function send(job) {
    if (!job.body) {
      let enc;
      try {
        enc = await encodeFile(job.file);
      } catch (error) {
        // not a matter of the connection: this file is refused for good
        throw Object.assign(new Error(error.message), { status: 415 });
      }
      job.body = {
        item: job.item,
        image: bytesToB64(enc.image),
        thumb: enc.thumb ? bytesToB64(enc.thumb) : null,
        src: job.src,
      };
    }
    const found = await sdk.api.post(`/api/x/homebox-pack/batches/${job.bid}/photos`, job.body);
    for (const fn of listeners) fn(last, found.batch);
  }

  const queue = createQueue({
    send,
    onChange(state) {
      last = { ...state, error: null };
      for (const fn of listeners) fn(state, null);
    },
  });
  window.addEventListener('online', () => queue.retryNow());
  window.addEventListener('beforeunload', (event) => {
    if (!queue.waiting()) return;
    event.preventDefault();
    event.returnValue = '';
  });

  return {
    add: (bid, item, files, src) => queue.enqueue(files.map((file) => ({ bid, item, file, src }))),
    state: () => last,
    /** `fn(state, batch)`: after each step, with the batch when one came back. */
    subscribe(fn) {
      listeners.add(fn);
      return () => listeners.delete(fn);
    },
  };
}

export function uploads(sdk) {
  shared ??= create(sdk);
  return shared;
}

export function queueText(state) {
  if (!state.waiting) return '';
  const photos = state.waiting === 1 ? '1 photo' : `${state.waiting} photos`;
  if (state.offline)
    return `Offline. ${photos} wait${state.waiting === 1 ? 's' : ''} on this page.`;
  return `${state.waiting} uploading`;
}
