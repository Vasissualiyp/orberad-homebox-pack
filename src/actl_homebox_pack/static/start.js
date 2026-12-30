// The list of batches, the picker of a place, and the screen that starts packing into it.

import { alertLine, button, clear, el, errorText, muted } from './dom.js';
import { pastBatches } from './past.js';

const B = '/api/x/homebox-pack';

export function flattenTree(nodes, out = [], depth = 0) {
  for (const node of Array.isArray(nodes) ? nodes : []) {
    if (!node?.id) continue;
    out.push({ node, depth });
    flattenTree(node.children, out, depth + 1);
  }
  return out;
}

const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;

function age(seconds) {
  const hours = Math.floor(seconds / 3600);
  if (hours < 1) return 'changed just now';
  if (hours < 24) return `changed ${plural(hours, 'hour')} ago`;
  return `changed ${plural(Math.floor(hours / 24), 'day')} ago`;
}

function batchRow(app, row) {
  const path = row.target.path?.length ? row.target.path.join(' › ') : row.target.name;
  const facts = [
    row.state,
    plural(row.items, 'item'),
    plural(row.photos, 'photo'),
    `${row.named} named`,
    age(Date.now() / 1000 - row.updated),
  ];
  if (row.quick) facts.push('quick');
  const days = row.expires_in_days;
  return el(
    'li',
    {},
    el(
      'button',
      {
        type: 'button',
        class: 'pk-row',
        testid: `pack-row-${row.id}`,
        onclick: () => app.go(`b/${row.id}`),
      },
      el('strong', {}, path),
      el('span', { class: 'pk-muted' }, facts.join(' · ')),
      days !== null &&
        days !== undefined &&
        el('span', { class: 'pk-muted' }, `deleted in ${plural(days, 'day')}`),
    ),
  );
}

function placeButton(app, type, node, depth, more) {
  const place = el(
    'button',
    {
      type: 'button',
      class: 'pk-row pk-place',
      testid: `pack-loc-${node.id}`,
      onclick: () => app.go(`new/${type}/${node.id}`),
    },
    el('span', {}, node.name),
    more && el('span', { class: 'pk-muted' }, more),
  );
  // set on the element: the page's rules allow no style attribute
  place.style.paddingLeft = `${12 + depth * 20}px`;
  return el('li', {}, place);
}

/** The places of Homebox as a tree, with a search over places and items. */
function picker(app) {
  const list = el('ul', { class: 'pk-list' });
  const search = el('input', {
    type: 'search',
    maxlength: 80,
    placeholder: 'Find a place or an item',
    'aria-label': 'Find a place or an item',
    testid: 'pack-search',
  });
  let asked = 0;
  async function load() {
    const q = search.value.trim();
    const mine = ++asked;
    try {
      const found = await app.get(`${B}/places`, q ? { q } : undefined);
      if (mine !== asked) return;
      if (found.results) {
        const rows = found.results.results;
        clear(
          list,
          rows.map((r) => placeButton(app, r.type, r, 0, r.path?.join(' › '))),
          !rows.length && el('li', {}, muted('Nothing found.')),
        );
        return;
      }
      const { tree } = found;
      clear(
        list,
        tree.error && el('li', {}, alertLine(tree.error)),
        flattenTree(tree.tree).map(({ node, depth }) =>
          placeButton(app, 'location', node, depth, ''),
        ),
      );
    } catch (error) {
      if (mine === asked) clear(list, el('li', {}, alertLine(errorText(error))));
    }
  }
  let timer = null;
  search.addEventListener('input', () => {
    clearTimeout(timer);
    timer = setTimeout(load, 300);
  });
  load();
  return el('div', { class: 'pk-picker', testid: 'pack-picker' }, search, list);
}

/** What stands above the list: whether Homebox and the picture model are set up. */
function setupNotes(state) {
  return [
    !state.homebox.configured && [
      alertLine('Homebox is not set up.', 'pack-setup'),
      muted(state.homebox.text),
    ],
    !state.models.vision.on && [
      el('h3', {}, 'Models'),
      muted('No picture model is set up. Everything works by hand.', { testid: 'pack-models' }),
    ],
  ];
}

/** Written batches that are gone from the list but can still be undone. */
function pastList(app, ledger, listed) {
  const rows = pastBatches(ledger, listed, Date.now() / 1000);
  if (!rows.length) return null;
  return [
    el('h3', {}, 'Written earlier'),
    el(
      'ul',
      { class: 'pk-list' },
      rows.map(({ id, names }) =>
        el(
          'li',
          {},
          el(
            'button',
            {
              type: 'button',
              class: 'pk-row',
              testid: `pack-past-${id}`,
              onclick: () => app.go(`b/${id}`),
            },
            el('strong', {}, names.join(', ')),
            el('span', { class: 'pk-muted' }, `${plural(names.length, 'item')} · undo possible`),
          ),
        ),
      ),
    ),
  ];
}

export function mountList(host, app) {
  const root = el('div', { class: 'pk-home' }, muted('Loading…'));
  host.append(root);
  let gone = false;
  let asked = 0;
  // made once: a change of some batch must not close the places while a person looks through them
  const place = el('div', {});
  const fresh = button('New batch', 'pack-new', () => {
    const open = !place.firstChild;
    clear(place, open && picker(app));
    fresh.textContent = open ? 'Close the places' : 'New batch';
  });
  fresh.classList.add('primary', 'pk-wide');

  async function load() {
    const mine = ++asked;
    const late = () => gone || mine !== asked;
    try {
      const [state, found, ledger] = await Promise.all([
        app.cache.refresh(),
        app.get(`${B}/batches`),
        app.get(`${B}/ledger`),
      ]);
      if (!late()) paint(state, found.batches, ledger.rows);
    } catch (error) {
      if (!late()) clear(root, alertLine(errorText(error)), button('Retry', 'pack-reload', load));
    }
  }

  function paint(state, batches, ledger) {
    // open work first, newest first; what is written goes below it
    const order = [...batches].sort((a, b) => (a.state === 'done') - (b.state === 'done'));
    clear(
      root,
      setupNotes(state),
      state.homebox.configured && [fresh, place],
      order.length
        ? el(
            'ul',
            { class: 'pk-list', testid: 'pack-list' },
            order.map((row) => batchRow(app, row)),
          )
        : muted('No batches.', { testid: 'pack-list' }),
      pastList(app, ledger, new Set(batches.map((b) => b.id))),
      button('Live: follow a quick batch', 'pack-live-link', () => app.go('live'), {
        class: 'btn pk-wide',
      }),
    );
  }

  load();
  return {
    changed: () => load(),
    destroy() {
      gone = true;
      root.remove();
    },
  };
}

/** The place named by the address. Opening it makes nothing: the button does. */
export function mountStart(host, app, type, id) {
  const root = el('div', { class: 'pk-home' }, muted('Loading…'));
  host.append(root);
  let gone = false;

  async function load() {
    try {
      const found = await app.get(`${B}/places`, { type, id });
      if (!gone) paint(found.target);
    } catch (error) {
      if (!gone) {
        clear(
          root,
          alertLine(errorText(error)),
          button('All batches', null, () => app.go('')),
        );
      }
    }
  }

  function paint(row) {
    const start = button('Start packing', 'pack-start', async () => {
      start.disabled = true;
      try {
        const made = await app.post(`${B}/batches`, { target: { type, id } });
        app.go(`b/${made.batch.id}`, { replace: true });
      } catch (error) {
        start.disabled = false;
        app.sdk.ui.toast(errorText(error), { tone: 'error' });
      }
    });
    start.classList.add('primary', 'pk-wide', 'lg');
    const path = row.path || [];
    const where = path.at(-1) === row.name ? path : [...path, row.name];
    clear(
      root,
      button('‹ All batches', 'pack-back', () => app.go(''), { class: 'btn quiet' }),
      el('h2', {}, row.name),
      muted(where.join(' › '), { testid: 'pack-start-path' }),
      muted('What you pack is put into this place, after you checked it.'),
      start,
    );
  }

  load();
  return {
    destroy() {
      gone = true;
      root.remove();
    },
  };
}
