// The upload queue: photos wait here, in memory only, until the server has them.

import { LIM } from './packlogic.js';

const RETRY_MS = 250;
const BUSY_MS = 2500;
const BUSY_WAITS = 60;
export const OFFLINE_MS = 5000;

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

/** A network failure: the server was not reached at all. */
export const isOffline = (error) => !error || !error.status;

/**
 * `send(job)` uploads one photo and throws `{status}` on failure. `onChange(state)` hears
 * `{waiting, offline, error}` after every step. A photo stays until the server took it or refused
 * it for good; while the server cannot be reached, the queue waits and tries again.
 */
export function createQueue({ send, onChange, wait = sleep, later = setTimeout }) {
  const jobs = [];
  let inflight = 0;
  let offline = false;
  let error = null;
  const state = () => ({ waiting: jobs.length + inflight, offline, error });
  /** An error is told once. */
  const tell = () => {
    const now = state();
    error = null;
    onChange(now);
  };

  /** Send one job; true when done with it, false when it has to wait for the connection. */
  async function process(job) {
    let tries = 0;
    let waits = 0;
    for (;;) {
      try {
        await send(job);
        offline = false;
        return true;
      } catch (err) {
        // the server's photo limit: a bulk shoot waits for it instead of dropping photos
        if (err?.status === 429 && waits < BUSY_WAITS) {
          waits++;
          await wait(BUSY_MS);
          continue;
        }
        if (isOffline(err)) return false;
        if (err.status < 500 || tries >= LIM.retries) {
          error = err;
          return true;
        }
        tries++;
        await wait(RETRY_MS * tries);
      }
    }
  }

  async function run(job) {
    const done = await process(job);
    inflight--;
    if (!done) {
      jobs.unshift(job);
      if (!offline) later(retryNow, OFFLINE_MS);
      offline = true;
    }
    tell();
    if (done) pump();
  }

  function pump() {
    while (!offline && inflight < LIM.inflight && jobs.length) {
      inflight++;
      run(jobs.shift());
    }
    tell();
  }

  function retryNow() {
    offline = false;
    pump();
  }

  return {
    enqueue(more) {
      jobs.push(...more);
      pump();
    },
    retryNow,
    waiting: () => state().waiting,
    state,
  };
}
