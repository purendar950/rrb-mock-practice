// Groups maths questions that follow the same concept/step: same Topic + same
// question template (numbers masked, exam tags and stopwords removed).
// Usage (from the rrb-mock-practice repo root, data files present):
//   node build_unique_maths_index.js > data-math-unique-index.js
global.window = {};
const fs = require('fs');

// base MockMatrixHub SSC maths bank
eval(fs.readFileSync('chunks/chapterwise/ssc/math/index.js', 'utf8'));
const bank = window.MMH_SSC_CHAPTER_MATH;
const files = [];
for (const ck in bank.chunkFiles) files.push(bank.chunkFiles[ck]);
for (const ck in (bank.chunkShards || {})) for (const f of bank.chunkShards[ck]) files.push(f);
for (const f of [...new Set(files)]) { try { eval(fs.readFileSync(bank.chunkBase + f, 'utf8')); } catch (e) {} }

// Testbook maths bundle
eval(fs.readFileSync('data-ssc-chapter-math-testbook.js', 'utf8'));
const base = window.MMH_SSC_CHAPTER_MATH;
const TB = window.MMH_SSC_CHAPTER_MATH_TESTBOOK;

// exact signature (cross-source duplicates)
const sig = s => String(s || '').toLowerCase()
  .replace(/<[^>]*>/g, ' ').replace(/\[[^\]]*\]/g, ' ')
  .replace(/&[a-z#0-9]+;/g, ' ').replace(/[^a-z0-9]+/g, ' ').trim();
const fullSig = q => sig((q.q || '') + ' || ' + (q.o || []).join(' || '));

// template signature: numbers masked, stopwords removed
const STOP = new Set('find the value of is what which calculate if then in a an to from by for and or equal equals following question given below how many much'.split(' '));
const tmpl = s => String(s || '').toLowerCase()
  .replace(/<[^>]*>/g, ' ')
  .replace(/\[[^\]]*\]/g, ' ')
  .replace(/&[a-z#0-9]+;/g, ' ')
  .replace(/\d+(?:\.\d+)?/g, '#')
  .replace(/[^a-z#]+/g, ' ')
  .split(' ').filter(w => w && !STOP.has(w)).join(' ');

const bySig = new Map();
for (const id in base.qbank) { const s2 = fullSig(base.qbank[id]); if (s2 && !bySig.has(s2)) bySig.set(s2, id); }
const alias = {};
for (const id in TB.qbank) {
  const s2 = fullSig(TB.qbank[id]);
  if (s2 && bySig.has(s2)) { alias[id] = bySig.get(s2); continue; }
  if (s2) bySig.set(s2, id);
}

function meta(id, qz) {
  const q = base.qbank[id] || TB.qbank[id] || {};
  const t = q.tp || '';
  const ch = (qz && qz.c) || (t.split(':')[0] || '').trim() || 'General';
  let tp = 'Miscellaneous', sb = 'All';
  if (t.includes(':')) {
    const rest = t.slice(t.indexOf(':') + 1).trim();
    const i = rest.indexOf(' - ');
    if (i >= 0) { tp = rest.slice(0, i).trim(); sb = rest.slice(i + 3).trim(); }
    else tp = rest || 'Miscellaneous';
  }
  if (!sb) sb = 'All';
  return { ch, tp, sb };
}

// group by chapter + topic + template (subtopic of the representative is kept via the qid)
const groups = new Map();
const counted = new Set();
function add(id, qz) {
  const q = base.qbank[id] || TB.qbank[id];
  if (!q || counted.has(id)) return;
  counted.add(id);
  const m = meta(id, qz);
  const t = tmpl(q.q);
  if (!t.replace(/[#\s]/g, '')) return;
  const key = m.ch + '::' + m.tp + '::' + t;
  if (!groups.has(key)) groups.set(key, { ch: m.ch, tp: m.tp, sb: m.sb, ids: new Set(), best: null, bestScore: -1 });
  const g = groups.get(key);
  g.ids.add(id);
  const score = ((q.s || '').length > 20 ? 10 : 0) + (id.startsWith('TESTBOOK-') ? 1 : 0);
  if (score > g.bestScore) { g.bestScore = score; g.best = id; }
}
for (const qz of (base.quizzes || [])) for (const part of qz.parts || []) for (const id of part.qids || []) add(id, qz);
for (const qz of (TB.quizzes || [])) for (const part of qz.parts || []) for (const id of part.qids || []) add(alias[id] || id, qz);

// canonical chapter labels (merge ALL-CAPS and mixed case)
const labels = {};
function canonCh(name) {
  const k = String(name || '').toUpperCase().trim();
  if (!labels[k]) labels[k] = name;
  else if (labels[k] === labels[k].toUpperCase() && /[A-Z][a-z]/.test(name)) labels[k] = name;
  return k;
}

// tree: chapter -> topic -> subtopic -> [qid, groupSize, ...]
const tree = {};
let variants = 0, templates = 0, merged = 0;
for (const g of groups.values()) {
  variants += g.ids.size;
  templates++;
  if (g.ids.size > 1) merged += g.ids.size - 1;
  const chK = canonCh(g.ch);
  (((tree[chK] = tree[chK] || {})[g.tp] = tree[chK][g.tp] || {})[g.sb] = tree[chK][g.tp][g.sb] || []).push(g.best, g.ids.size);
}
process.stdout.write('window.MMH_MATH_UNIQUE_INDEX = ' + JSON.stringify({ v: 1, total: templates, variants, labels, tree }) + ';\n');
console.error('concept templates :', templates);
console.error('question variants :', variants);
console.error('merged variants   :', merged);
console.error('collapse ratio    :', (variants / templates).toFixed(2));
