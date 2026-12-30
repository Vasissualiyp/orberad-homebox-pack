// The camera view in the page: a shutter, Next item and Done, over the whole window.

import { button, el, whereLine } from './dom.js';

export const canUseCamera = () =>
  Boolean(window.isSecureContext && navigator.mediaDevices?.getUserMedia);

const VIDEO = {
  video: { facingMode: { ideal: 'environment' }, width: { ideal: 1920 } },
  audio: false,
};

function shoot(video, done) {
  const canvas = document.createElement('canvas');
  canvas.width = video.videoWidth;
  canvas.height = video.videoHeight;
  if (!canvas.width) return;
  canvas.getContext('2d').drawImage(video, 0, 0);
  canvas.toBlob((blob) => blob && done(blob), 'image/jpeg', 0.92);
}

/**
 * Opens the camera; throws when the browser refuses. `onShot(blob)`, `onNext()`, `onClose()`;
 * `label()` says which item the shots go to.
 */
export async function openCamera(host, { onShot, onNext, onClose, label, where }) {
  const stream = await navigator.mediaDevices.getUserMedia(VIDEO);
  const video = el('video', { playsinline: true, muted: true, autoplay: true });
  video.muted = true;
  video.srcObject = stream;
  let count = 0;
  const told = el('p', { class: 'pk-camera-label', role: 'status' });
  const tell = () => {
    told.textContent = `${label()} · ${count} taken`;
  };

  let open = true;
  function close() {
    if (!open) return;
    open = false;
    for (const track of stream.getTracks()) track.stop();
    document.removeEventListener('visibilitychange', onHidden);
    view.remove();
    onClose();
  }
  const onHidden = () => document.hidden && close();
  document.addEventListener('visibilitychange', onHidden);

  const shutter = button('Take photo', 'pack-camera-shutter', () =>
    shoot(video, (blob) => {
      count++;
      onShot(blob);
      tell();
    }),
  );
  shutter.classList.add('primary', 'pk-shutter');
  const next = button('Next item', 'pack-camera-next', async () => {
    await onNext();
    count = 0;
    tell();
  });
  const view = el(
    'div',
    { class: 'pk-camera', testid: 'pack-camera', role: 'dialog', 'aria-label': 'Camera' },
    told,
    video,
    whereLine(where, 'pack-camera-where'),
    el('div', { class: 'pk-camera-bar' }, next, shutter, button('Done', 'pack-camera-done', close)),
  );
  host.append(view);
  video.play?.()?.catch(() => {});
  tell();
  return { close, refresh: tell };
}
