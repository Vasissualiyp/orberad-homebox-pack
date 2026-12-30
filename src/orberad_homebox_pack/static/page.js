// The page "Pack": which screen the address names, and the notices of changes.

import { mountBatch } from './batch.js';
import { clear, el } from './dom.js';
import { mountLive } from './live.js';
import { mountList, mountStart } from './start.js';
import { createStateCache } from './where.js';

const BID = /^pk-[0-9a-f]{8}$/;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

export function screenOf(rest) {
  const [first = '', second = '', third = ''] = String(rest || '')
    .split('/')
    .filter(Boolean);
  if (first === 'b' && BID.test(second)) return ['batch', second];
  if (first === 'new' && ['location', 'item'].includes(second) && UUID.test(third)) {
    return ['start', second, third];
  }
  return first === 'live' ? ['live'] : ['list'];
}

const MOUNT = {
  list: mountList,
  start: mountStart,
  batch: mountBatch,
  live: mountLive,
};

export function createPackPage(host, state, api) {
  const { sdk } = api;
  let route = state.route;
  let view = null;
  let shown = '';
  const content = el('div', { class: 'pk-content' });
  const root = el('div', { class: 'pk-page', testid: 'pack-page' }, content);
  host.append(root);

  const app = {
    sdk,
    get: (path, query) => sdk.api.get(path, query),
    post: (path, body, via) => sdk.api.post(path, body, via ? { via } : undefined),
    cache: createStateCache(() => sdk.api.get('/api/x/homebox-pack/state')),
    repaint: () => view?.repaint?.(),
    go(rest, opts) {
      sdk.nav.go(`/app/x/homebox-pack${rest ? '/' + rest : ''}`, opts);
      route = sdk.nav.current();
      render();
    },
  };

  function render() {
    const screen = screenOf(route.rest);
    const key = screen.join('/');
    if (key === shown) return;
    shown = key;
    view?.destroy();
    clear(content);
    host.scrollTop = 0;
    const [name, ...args] = screen;
    view = MOUNT[name](content, app, ...args);
    // the screens that show what is set up draw again once it is known
    if (name === 'batch') app.cache.refresh().then(app.repaint, () => {});
  }

  const stop = sdk.events.on('x.homebox-pack.changed', (data) => view?.changed?.(data));
  render();
  return {
    update(next) {
      if (next?.route) route = next.route;
      render();
    },
    focus: () => root.querySelector('button, input')?.focus({ preventScroll: true }),
    destroy() {
      stop();
      view?.destroy();
      root.remove();
    },
  };
}
