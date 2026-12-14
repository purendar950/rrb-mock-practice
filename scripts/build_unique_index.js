// Builds the unique topic index for the GK practice page.
// Usage (from the rrb-mock-practice repo root, with the MockMatrixHub chunks
// and data-ssc-chapter-gk-testbook.js present):
//   node build_unique_index.js > data-gk-unique-index.js
global.window = {};
const fs = require('fs');

// 1. Load the full MockMatrixHub SSC GK bank (index + all chunks/shards)
eval(fs.readFileSync('chunks/chapterwise/ssc/gk/index.js', 'utf8'));
const bank = window.MMH_SSC_CHAPTER_GK;
const files = [];
for (const ck in bank.chunkFiles) files.push(bank.chunkFiles[ck]);
for (const ck in (bank.chunkShards || {})) for (const f of bank.chunkShards[ck]) files.push(f);
for (const f of [...new Set(files)]) { try { eval(fs.readFileSync(bank.chunkBase + f, 'utf8')); } catch (e) {} }

// 2. Load the Testbook PYQ bundle
eval(fs.readFileSync('data-ssc-chapter-gk-testbook.js', 'utf8'));
const base = window.MMH_SSC_CHAPTER_GK;
const TB = window.MMH_SSC_CHAPTER_GK_TESTBOOK;

const sig = s => String(s || '').toLowerCase()
  .replace(/<[^>]*>/g, ' ').replace(/\[[^\]]*\]/g, ' ')
  .replace(/&[a-z#0-9]+;/g, ' ').replace(/[^a-z0-9]+/g, ' ').trim();
const fullSig = q => sig((q.q || '') + ' || ' + (q.o || []).join(' || '));

// 3. Alias Testbook ids that duplicate a MockMatrixHub question
const bySig = new Map();
for (const id in base.qbank) { const s2 = fullSig(base.qbank[id]); if (s2 && !bySig.has(s2)) bySig.set(s2, id); }
const alias = {};
for (const id in TB.qbank) {
  const s2 = fullSig(TB.qbank[id]);
  if (s2 && bySig.has(s2)) { alias[id] = bySig.get(s2); continue; }
  if (s2) bySig.set(s2, id);
}

// 4. Count every reference (each appearance in a paper) per unique question
const entries = new Map();
function meta(id, qz) {
  const q = base.qbank[id] || TB.qbank[id] || {};
  const tp = q.tp || '';
  const ch = (qz && qz.c) ? qz.c : (tp.split(':')[0].trim() || 'General GK');
  let topic = 'Miscellaneous', sub = 'All';
  if (tp.includes(':')) {
    const rest = tp.slice(tp.indexOf(':') + 1).trim();
    const i = rest.indexOf(' - ');
    if (i >= 0) { topic = rest.slice(0, i).trim(); sub = rest.slice(i + 3).trim(); }
    else topic = rest || 'Miscellaneous';
  }
  if (!sub) sub = 'All';
  return { ch, topic, sub };
}
function addRef(id, qz) {
  const q = base.qbank[id] || TB.qbank[id];
  if (!q) return;
  const s2 = fullSig(q);
  if (!s2) return;
  if (!entries.has(s2)) entries.set(s2, Object.assign({ id, count: 0 }, meta(id, qz)));
  entries.get(s2).count++;
}
for (const qz of (base.quizzes || [])) for (const part of qz.parts || []) for (const id of part.qids || []) addRef(id, qz);
for (const qz of (TB.quizzes || [])) for (const part of qz.parts || []) for (const id of part.qids || []) addRef(alias[id] || id, qz);

// 5. Emit tree: chapter -> topic -> subtopic -> [qid, count, qid, count, ...]
const tree = {};
for (const e of entries.values()) {
  const ch = e.ch, tp = e.topic, sb = e.sub;
  (((tree[ch] = tree[ch] || {})[tp] = tree[ch][tp] || {})[sb] = tree[ch][tp][sb] || []).push(e.id, e.count);
}
process.stdout.write('window.MMH_GK_UNIQUE_INDEX = ' + JSON.stringify({ v: 1, total: entries.size, tree }) + ';\n');
