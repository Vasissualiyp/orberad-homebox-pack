// Elements the screens share. Text from the server only ever becomes text nodes.

/** `on<event>` adds a listener; false, null and undefined leave an attribute or child out. */
export function el(tag, attrs, ...kids) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attrs || {})) {
    if (value === false || value === null || value === undefined) continue;
    if (name.startsWith('on')) node.addEventListener(name.slice(2), value);
    else if (name === 'testid') node.setAttribute('data-testid', value);
    else node.setAttribute(name, value === true ? '' : String(value));
  }
  clearAppend(node, kids);
  return node;
}

export function clearAppend(node, x) {
  if (x === null || x === undefined || x === false || x === '') return;
  if (Array.isArray(x)) x.forEach((y) => clearAppend(node, y));
  else node.append(typeof x === 'object' ? x : String(x));
}

export function clear(node, ...kids) {
  node.replaceChildren();
  clearAppend(node, kids);
}

export const button = (label, testid, onclick, attrs = {}) =>
  el('button', { type: 'button', class: 'btn', ...attrs, testid, onclick }, label);

export const muted = (text, attrs = {}) =>
  el('p', { ...attrs, class: `pk-muted ${attrs.class || ''}`.trim() }, text);

export const alertLine = (text, testid = 'pack-error') =>
  el('p', { class: 'pk-alert', role: 'alert', testid }, text);

/** "Sends ... to **X**." as text nodes, or nothing. */
export const whereLine = (parts, testid = 'pack-where') =>
  parts && el('p', { class: 'pk-where', testid }, parts[0], el('strong', {}, parts[1]), parts[2]);

/** A file input that is only ever opened by a button. */
export function filePicker(testid, attrs, onFiles) {
  const input = el('input', {
    type: 'file',
    accept: 'image/*',
    class: 'pk-file',
    tabindex: '-1',
    'aria-hidden': 'true',
    ...attrs,
    testid,
  });
  input.addEventListener('change', () => {
    // copied first: clearing the input empties its live FileList
    const files = Array.from(input.files || []);
    input.value = '';
    if (files.length) onFiles(files);
  });
  return input;
}

/** Pictures dropped onto the screen or pasted, on a desktop. */
export function acceptFiles(root, add, open) {
  const take = (event, list) => {
    const files = Array.from(list || []).filter((f) => f.type.startsWith('image/'));
    if (!files.length || !open()) return;
    event.preventDefault();
    add(files, 'file');
  };
  root.addEventListener('dragover', (event) => event.preventDefault());
  root.addEventListener('drop', (event) => take(event, event.dataTransfer?.files));
  const paste = (event) => take(event, event.clipboardData?.files);
  document.addEventListener('paste', paste);
  return () => document.removeEventListener('paste', paste);
}

/** The sentence of a failed request. */
export const errorText = (error) => error?.message || 'The request failed.';
