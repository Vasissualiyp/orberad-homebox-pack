// The tag chips of one item and what a tap on one changes.

import { LIM, itemsOf, num, tagName, casefold } from './packlogic.js';

function normaliseTags(allTags) {
  const out = [];
  for (const t of Array.isArray(allTags) ? allTags : []) {
    if (!t) continue;
    const id = t.id != null ? String(t.id) : String(t);
    const name = tagName(t.name != null ? t.name : id);
    if (id && name) out.push({ id, name });
  }
  return out;
}

/** The existing tags selected on the batch's items, the most used first. */
function mostUsed(batch, byId) {
  const used = new Map();
  for (const other of itemsOf(batch)) {
    for (const id of Array.isArray(other && other.tags) ? other.tags : []) {
      const tid = String(id);
      if (!byId.has(tid)) continue;
      used.set(tid, (used.get(tid) || 0) + 1);
    }
  }
  const usedSorted = [...used.entries()].sort((a, b) => {
    const d = b[1] - a[1];
    if (d) return d;
    const na = byId.get(a[0]).name.toLowerCase(),
      nb = byId.get(b[0]).name.toLowerCase();
    return na.localeCompare(nb) || a[0].localeCompare(b[0]);
  });
  return usedSorted;
}

/**
 * The tag chips of one item, in this order: its tags, accepted new tags, AI existing suggestions,
 * AI new tag suggestions (+name), the batch's most-used tags, then all tags A-Z. 12 per page, no duplicates.
 */
export function tagChips(item, allTags, batch, page, perPage = LIM.chipsPerPage) {
  const it = item && typeof item === 'object' ? item : {};
  const tags = normaliseTags(allTags);
  const byId = new Map(tags.map((t) => [t.id, t]));
  const out = [];
  const seenId = new Set();
  const seenNew = new Set();
  const add = (chip) => {
    if (!chip || seenId.has(chip.id)) return;
    seenId.add(chip.id);
    out.push(chip);
  };

  for (const id of Array.isArray(it.tags) ? it.tags : []) {
    const tid = String(id);
    const t = byId.get(tid);
    add({ id: tid, name: t ? t.name : tid, on: true, kind: 'tag' });
  }
  for (const raw of Array.isArray(it.new_tags) ? it.new_tags : []) {
    const name = tagName(raw);
    if (!name) continue;
    const k = casefold(name);
    if (seenNew.has(k)) continue;
    seenNew.add(k);
    add({ id: 'new:' + name, name, on: true, kind: 'new' });
  }
  const ai = it.ai && typeof it.ai === 'object' ? it.ai : {};
  for (const id of Array.isArray(ai.suggested_tags) ? ai.suggested_tags : []) {
    const tid = String(id);
    if (seenId.has(tid)) continue;
    const t = byId.get(tid);
    add({ id: tid, name: t ? t.name : tid, on: false, kind: 'ai' });
  }
  for (const raw of Array.isArray(ai.ai_new) ? ai.ai_new : []) {
    const name = tagName(raw);
    if (!name) continue;
    const k = casefold(name);
    if (seenNew.has(k)) continue;
    seenNew.add(k);
    add({ id: 'new:' + name, name, on: false, kind: 'new' });
  }

  for (const [id] of mostUsed(batch, byId)) {
    if (seenId.has(id)) continue;
    const t = byId.get(id);
    add({ id, name: t.name, on: false, kind: 'used' });
  }

  const allSorted = tags.slice().sort((a, b) => {
    const na = a.name.toLowerCase(),
      nb = b.name.toLowerCase();
    return na.localeCompare(nb) || a.id.localeCompare(b.id);
  });
  for (const t of allSorted) {
    if (seenId.has(t.id)) continue;
    add({ id: t.id, name: t.name, on: false, kind: 'all' });
  }

  const per = Math.max(1, Math.floor(num(perPage, LIM.chipsPerPage)));
  const pages = Math.max(1, Math.ceil(out.length / per));
  let p = Math.floor(num(page, 0));
  if (!Number.isFinite(p)) p = 0;
  p = Math.max(0, Math.min(pages - 1, p));
  return { chips: out.slice(p * per, p * per + per), page: p, pages };
}

/** Patch for op item-set after tapping a chip; never exceeds tagsPerItem (existing + new together). */
export function toggleChip(item, chip) {
  const it = item && typeof item === 'object' ? item : {};
  const c = chip && typeof chip === 'object' ? chip : {};
  const isNew = c.kind === 'new' || String(c.id || '').startsWith('new:');
  if (isNew) {
    const id = String(c.id || '');
    const raw = id.startsWith('new:') ? id.slice(4) : String(c.name || '').replace(/^\+/, '');
    const name = tagName(raw);
    const cur = Array.isArray(it.new_tags) ? it.new_tags.slice() : [];
    const curTags = Array.isArray(it.tags) ? it.tags : [];
    if (c.on) {
      const next = cur.filter((x) => casefold(tagName(x)) !== casefold(name));
      return { new_tags: next };
    }
    if (!name || cur.some((x) => casefold(tagName(x)) === casefold(name))) return { new_tags: cur };
    if (curTags.length + cur.length >= LIM.tagsPerItem) return { new_tags: cur };
    return { new_tags: [...cur, name] };
  }
  const id = String(c.id || '');
  const cur = Array.isArray(it.tags) ? it.tags.slice() : [];
  const curNew = Array.isArray(it.new_tags) ? it.new_tags : [];
  if (c.on) return { tags: cur.filter((x) => String(x) !== id) };
  if (!id || cur.some((x) => String(x) === id)) return { tags: cur };
  if (cur.length + curNew.length >= LIM.tagsPerItem) return { tags: cur };
  return { tags: [...cur, id] };
}
