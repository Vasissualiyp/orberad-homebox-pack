import test from 'node:test';
import assert from 'node:assert/strict';
import { CANNOT_READ, encodeFile } from '../../src/orberad_homebox_pack/static/encode.js';
import { LIM } from '../../src/orberad_homebox_pack/static/packlogic.js';

/** A canvas that makes "JPEGs" whose size depends on its area and the quality. */
function env({ width = 3200, height = 2400, bytesPerPixel = 1, create } = {}) {
  const drawn = [];
  let closed = 0;
  return {
    drawn,
    closed: () => closed,
    createImageBitmap: create || (async () => ({ width, height, close: () => closed++ })),
    document: {
      createElement() {
        const canvas = {
          getContext: () => ({
            drawImage: (_bmp, _x, _y, w, h) => drawn.push([w, h]),
          }),
          toBlob(done, type, q) {
            const size = Math.round(canvas.width * canvas.height * bytesPerPixel * q);
            done({
              type,
              size,
              arrayBuffer: async () => new ArrayBuffer(size),
            });
          },
        };
        return canvas;
      },
    },
  };
}

test('the picture is drawn upright at most 1600 wide, with a small one beside it', async () => {
  const e = env({ bytesPerPixel: 0.5 });
  const { image, thumb } = await encodeFile({}, e);
  assert.deepEqual(e.drawn, [
    [1600, 1200],
    [256, 192],
  ]);
  assert.ok(image.length <= LIM.photoMax && thumb.length <= LIM.thumbMax);
  assert.equal(e.closed(), 1);
});

test('the quality goes down until the picture fits, and a thumbnail that cannot is left', async () => {
  const e = env({ bytesPerPixel: 1.0 });
  const { image } = await encodeFile({}, e);
  assert.equal(image.length, Math.round(1600 * 1200 * 0.72));
  const big = env({ bytesPerPixel: 4 });
  assert.equal((await encodeFile({}, big)).thumb, null);
});

test('a file that cannot be decoded is refused with a sentence', async () => {
  const create = async () => {
    throw new Error('no');
  };
  await assert.rejects(encodeFile({}, env({ create })), { message: CANNOT_READ });
});

test('a browser without the orientation option is asked without it', async () => {
  const create = async (_file, options) => {
    if (options) throw new TypeError('unknown option');
    return { width: 100, height: 80 };
  };
  const e = env({ create });
  await encodeFile({}, e);
  assert.deepEqual(e.drawn[0], [100, 80]);
});
