// The note of an item: typed or dictated, then filled into the fields on request.

import { button, clear, el, muted, whereLine } from './dom.js';
import { sendTo, whereParts } from './where.js';

/** The microphone of the plugin voice beside the note, when it is there. */
function mountVoice(host, sdk, area) {
  const recorder = sdk.services.get('voice.recorder', '>=1,<2');
  if (!recorder?.available?.() || !recorder.mount) return null;
  const line = muted('', { testid: 'pack-note-speech' });
  // below the whole row: beside the field it would squeeze it
  host.parentElement.after(line);
  sdk.api
    .get('/api/x/voice/state')
    .then((state) => {
      if (state.stt && state.stt_destination) {
        line.textContent = `Dictation is sent to ${state.stt_destination}.`;
      }
    })
    .catch(() => {});
  const mic = recorder.mount(host, {
    id: 'homebox-pack-note',
    text: () => ({ value: area.value, start: area.selectionStart, end: area.selectionEnd }),
    insert(piece) {
      area.setRangeText(piece, area.selectionStart, area.selectionEnd, 'end');
      area.dispatchEvent(new Event('change'));
    },
  });
  return mic;
}

const STATUS = { queued: 'Filling in…', thinking: 'Filling in…' };

/** `save(text)` writes the note; `fill(how)` asks for the fields to be filled from it. */
export function mountNote(host, app, { key, save, fill }) {
  const area = el('textarea', {
    rows: 3,
    maxlength: 4000,
    id: `pk-note-${key}`,
    testid: 'pack-note',
    placeholder: 'Say or type what you know about it',
  });
  let kept = '';
  let unsaved = false; // on its way, or refused: what is typed stays and is sent again
  const commit = async () => {
    if (area.value === kept && !unsaved) return;
    kept = area.value;
    unsaved = true;
    if (await save(area.value)) unsaved = false;
  };
  area.addEventListener('blur', commit);
  area.addEventListener('change', commit);

  const mic = el('div', { class: 'pk-mic' });
  const actions = el('div', { class: 'pk-note-actions' });
  host.append(
    el('label', { for: `pk-note-${key}`, class: 'pk-label' }, 'Note'),
    el('div', { class: 'pk-note-row' }, area, mic),
    actions,
  );
  const voice = mountVoice(mic, app.sdk, area);

  async function press(how) {
    await commit();
    await sendTo(app, 'text', (to) => fill(how, to));
  }

  let shown = '';
  return {
    update(item, editable) {
      const note = item.ramble || '';
      if (!unsaved && document.activeElement !== area && note !== area.value) area.value = note;
      kept = note;
      area.disabled = !editable;
      const dest = app.cache.peek()?.models.text;
      const cls = item.cls || {};
      const busy = Boolean(STATUS[cls.status]);
      const view = JSON.stringify([dest, cls.status, cls.error, editable, Boolean(note)]);
      if (view === shown) return;
      shown = view;
      const words = button('Use my words', 'pack-words', () => press('words'));
      const model = button('Fill in from note', 'pack-fill', () => press('model'));
      words.disabled = model.disabled = !editable || busy;
      clear(
        actions,
        dest?.on ? [model, whereLine(whereParts('fill', dest), 'pack-fill-where')] : words,
        STATUS[cls.status] && muted(STATUS[cls.status], { testid: 'pack-cls' }),
        cls.status === 'failed' && [
          muted(`Filling in failed: ${cls.error}`, { testid: 'pack-cls' }),
          dest?.on && words,
        ],
      );
    },
    flush: commit,
    destroy() {
      voice?.destroy?.();
    },
  };
}
