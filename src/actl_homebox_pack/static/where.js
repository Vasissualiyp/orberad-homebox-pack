// The line beside each button that sends something: what is sent, and where to.

import { errorText } from './dom.js';

const WHAT = {
  describe: 'Sends this photo and your tag names to ',
  fill: 'Sends this note, the place and your tag names to ',
  auto: 'First photos are sent by themselves to ',
};

/** [before, destination, after] of a `Dest` of the state; null when that server is off. */
export function whereParts(kind, dest) {
  if (!dest || !dest.on) return null;
  const after = dest.where === 'outside' ? ', outside.' : '.';
  return [WHAT[kind], String(dest.destination), after];
}

/** What the server last said about its settings. */
export function createStateCache(load) {
  let value = null;
  return {
    refresh: async () => (value = await load()),
    peek: () => value,
  };
}

/**
 * Sends something to a model: `send(to)` gets the destination that the page shows. When the server
 * would send it somewhere else it refuses, and the page shows the new place first.
 */
export async function sendTo(app, side, send) {
  try {
    await send(app.cache.peek()?.models[side].destination);
  } catch (error) {
    if (error.code === 'destination_changed') await app.cache.refresh().then(app.repaint, () => {});
    app.sdk.ui.toast(errorText(error), { tone: 'error' });
  }
}
