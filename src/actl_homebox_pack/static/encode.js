// A picture file to the two JPEGs that are sent: drawn on a canvas and encoded again, so that
// nothing of the original file but its pixels leaves the device.

import { LIM, fitSide } from './packlogic.js';

export const CANNOT_READ = 'This picture cannot be read here, so it was not sent.';

export function canvasBlob(canvas, q) {
  return new Promise((resolve, reject) => {
    try {
      canvas.toBlob((b) => (b ? resolve(b) : reject(new Error(CANNOT_READ))), 'image/jpeg', q);
    } catch (err) {
      reject(err);
    }
  });
}

export async function encodeBitmap(bmp, maxSide, maxBytes, requireCap, doc) {
  const dim = fitSide(bmp.width, bmp.height, maxSide);
  const c = doc.createElement('canvas');
  c.width = Math.max(1, dim.w);
  c.height = Math.max(1, dim.h);
  const g = c.getContext('2d');
  if (!g) throw new Error(CANNOT_READ);
  g.drawImage(bmp, 0, 0, c.width, c.height);
  let blob = null;
  for (const q of LIM.ladder) {
    blob = await canvasBlob(c, q);
    if (blob && blob.size <= maxBytes) break;
  }
  const bytes = new Uint8Array(await blob.arrayBuffer());
  c.width = c.height = 0;
  if (requireCap && blob.size > maxBytes) return null;
  return bytes;
}

async function decode(file, create) {
  try {
    return await create(file, { imageOrientation: 'from-image' });
  } catch {
    try {
      return await create(file);
    } catch {
      throw new Error(CANNOT_READ);
    }
  }
}

/** {image, thumb} as bytes; throws with a sentence when the file cannot be decoded. */
export async function encodeFile(file, env = {}) {
  const create = env.createImageBitmap || globalThis.createImageBitmap.bind(globalThis);
  const doc = env.document || globalThis.document;
  const bmp = await decode(file, create);
  try {
    const image = await encodeBitmap(bmp, LIM.photoSide, LIM.photoMax, false, doc);
    let thumb = null;
    try {
      thumb = await encodeBitmap(bmp, LIM.thumbSide, LIM.thumbMax, true, doc);
    } catch {
      thumb = null;
    }
    return { image, thumb };
  } finally {
    bmp.close?.();
  }
}
