#!/usr/bin/env node
'use strict';

/**
 * Builds Railway Maths 2025-26 chapter-wise compilation (`data-rrb-gc-maths.js` +
 * `chunks/rrb-gc-math/img_<chap>.js`) from the source HTML quiz compilation,
 * matching bilingual EN+HI solutions from existing repo Math databases.
 */

const fs = require('fs');
const path = require('path');
const vm = require('vm');

const REPO = path.resolve(__dirname, '..');
const SRC_HTML = process.argv[2] || '/data/user/0/ai.antigem/files/home/.antigem/uploads/a050d79067c94768/Goal_Chasers_RRB_Maths_PYQ_2025-26_Quiz.html';
const OUT_MAIN = path.join(REPO, 'data-rrb-gc-maths.js');
const OUT_IMG_DIR = path.join(REPO, 'chunks', 'rrb-gc-math');

function escHtml(s) {
  return String(s || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function stripExamBracketOnly(s) {
  return String(s || '')
    .replace(/\[(?:RRB|RPF|SSC|IB|DSSSB)[^\]]+\]/gi, '')
    .trim();
}

function cleanMathText(s) {
  return String(s || '')
    .replace(/\[(?:RRB|RPF|SSC|IB|DSSSB)[^\]]+\]/gi, '')
    .replace(/<[^>]+>/g, ' ')
    .replace(/\\text\{([^}]*)\}/g, '$1')
    .replace(/\\frac\{([^}]*)\}\{([^}]*)\}/g, '$1/$2')
    .replace(/\\sqrt\{([^}]*)\}/g, 'sqrt$1')
    .replace(/[²]/g, '2').replace(/[³]/g, '3').replace(/½/g, '1/2').replace(/¼/g, '1/4').replace(/¾/g, '3/4')
    .replace(/[₹]/g, 'rs').replace(/[−–—]/g, '-').replace(/[×]/g, '*').replace(/[÷]/g, '/')
    .replace(/[\\()\{\}$‘’'“”\",:;?!.]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
    .toLowerCase();
}

function normStrict(s) {
  return cleanMathText(s).replace(/[^a-z0-9\u0900-\u097f]/g, '');
}

function normOpt(o) {
  const s = Array.isArray(o) ? o[0] : o;
  return cleanMathText(s).replace(/\s+/g, '');
}

function numsSig(s) {
  const m = String(s || '')
    .replace(/\[(?:RRB|RPF|SSC|IB|DSSSB)[^\]]+\]/gi, '')
    .replace(/<[^>]+>/g, ' ')
    .replace(/,/g, '')
    .match(/\d+(?:\.\d+)?/g) || [];
  return m.join('|');
}

function templateWordSet(s) {
  return new Set(
    cleanMathText(s)
      .replace(/\d+(?:\.\d+)?/g, ' ')
      .split(/\s+/)
      .filter(w => w.length > 2)
  );
}

function adjustOptionNumberInSol(sol, dbIdx, targetIdx) {
  if (!sol || dbIdx == null || targetIdx == null || dbIdx === targetIdx) return sol;
  const oldNum = String(dbIdx + 1);
  const newNum = String(targetIdx + 1);
  return String(sol)
    .replace(new RegExp(`\\b(option\\s*(?:<[^>]+>\\s*)?)${oldNum}\\b`, 'gi'), `$1${newNum}`)
    .replace(new RegExp(`(विकल्प\\s*(?:<[^>]+>\\s*)?)${oldNum}`, 'g'), `$1${newNum}`);
}

function loadMathDatabases() {
  const exactEn = new Map();
  const exactHi = new Map();
  const byNums = new Map();
  const byOpts = new Map();
  const dbList = [];

  function addDb(q, srcFile) {
    if (!q || typeof q !== 'object') return;
    const hasS = !!(q.s && String(q.s).trim());
    const hasSh = !!(q.sh && String(q.sh).trim());
    if (!hasS && !hasSh) return;

    const isRrb = !srcFile.includes('ssc');
    const pri = (isRrb ? 10 : 0) + (srcFile.includes('examwise') ? 3 : 2) + (hasS ? 2 : 0) + (hasSh ? 2 : 0);
    const words = new Set(cleanMathText(q.q || q.en).split(' ').filter(w => w.length > 2));
    const tw = templateWordSet(q.q || q.en);
    const ansOpt = (Array.isArray(q.o) && q.a != null && q.o[q.a] != null) ? normOpt(q.o[q.a]) : '';
    const rec = { q, f: srcFile, pri, isRrb, words, tw, ansOpt };
    dbList.push(rec);

    const es = normStrict(q.q || q.en);
    const hs = normStrict(q.qh || q.hi);
    if (es && (!exactEn.has(es) || exactEn.get(es).pri < pri)) exactEn.set(es, rec);
    if (hs && (!exactHi.has(hs) || exactHi.get(hs).pri < pri)) exactHi.set(hs, rec);

    const ns = numsSig(q.q || q.en);
    if (ns) {
      if (!byNums.has(ns)) byNums.set(ns, []);
      byNums.get(ns).push(rec);
    }
    if (Array.isArray(q.o) && q.o.length === 4 && q.a != null) {
      const osig = q.o.map(normOpt).sort().join('|') + '=>' + ansOpt;
      if (!byOpts.has(osig)) byOpts.set(osig, []);
      byOpts.get(osig).push(rec);
    }
  }

  for (const f of ['data-examwise-math.js', 'data-chapter-math.js', 'data-ssc-examwise-math.js', 'data-ssc-chapter-math.js']) {
    const fp = path.join(REPO, f);
    if (!fs.existsSync(fp)) continue;
    const ctx = { window: {} };
    ctx.window = ctx;
    vm.runInNewContext(fs.readFileSync(fp, 'utf8'), ctx, { filename: f });
    for (const [k, v] of Object.entries(ctx)) {
      if (!k.startsWith('MMH_') || !v) continue;
      const qs = Array.isArray(v) ? v.flatMap(m => m.qs || []) : Object.values(v.qbank || {});
      qs.forEach(q => addDb(q, f));
    }
  }

  const mpPath = path.join(REPO, 'data-maths-priority.js');
  if (fs.existsSync(mpPath)) {
    const mp = { window: {} };
    mp.window = mp;
    vm.runInNewContext(fs.readFileSync(mpPath, 'utf8'), mp, { filename: 'data-maths-priority.js' });
    for (const b of Object.values(mp.MMH_MATHS_PRIORITY || {})) {
      for (const tp of (b.topics || [])) {
        (tp.all || []).forEach(q => addDb(q, 'data-maths-priority.js'));
      }
    }
  }

  // Dedupe template candidates by normalized EN keeping highest priority
  const uniqTmpl = new Map();
  for (const r of dbList) {
    const es = normStrict(r.q.q || r.q.en);
    if (!es || r.tw.size < 4) continue;
    if (!uniqTmpl.has(es) || uniqTmpl.get(es).pri < r.pri) uniqTmpl.set(es, r);
  }

  return { exactEn, exactHi, byNums, byOpts, tmplList: Array.from(uniqTmpl.values()) };
}

function build() {
  if (!fs.existsSync(SRC_HTML)) throw new Error('Source HTML not found: ' + SRC_HTML);
  const html = fs.readFileSync(SRC_HTML, 'utf8');
  const lines = html.split('\n');
  const chLine = lines.find(l => l.startsWith('const CH='));
  const qLine = lines.find(l => l.startsWith('const Q='));
  const imgMatch = html.match(/const IMG=(\{[\s\S]*?\});\s*\n/);
  if (!chLine || !qLine || !imgMatch) throw new Error('Could not extract CH / Q / IMG from HTML');

  const src = {};
  vm.runInNewContext(
    'CH=' + chLine.replace(/^const CH=/, '').replace(/;\s*$/, '') + ';' +
    'Q=' + qLine.replace(/^const Q=/, '').replace(/;\s*$/, '') + ';' +
    'IMG=' + imgMatch[1] + ';',
    src
  );

  console.log(`Parsed source: ${src.CH.length} chapters, ${src.Q.length} Qs, ${Object.keys(src.IMG).length} PNG stems`);
  const db = loadMathDatabases();
  const customSolsPath = path.join(__dirname, 'rrb_gc_custom_sols.json');
  const customSols = fs.existsSync(customSolsPath) ? JSON.parse(fs.readFileSync(customSolsPath, 'utf8')) : {};

  // Map each question index -> chapter index + name
  const chIdxOfQ = new Array(src.Q.length).fill(0);
  const chapters = src.CH.map((ch, ci) => {
    const sets = (ch.sets || []).map(([a, b], si) => {
      const qids = [];
      for (let i = a; i < b; i++) {
        chIdxOfQ[i] = ci;
        qids.push(`RRBGC_${i}`);
      }
      return {
        id: `gc_c${ci}_s${si}`,
        sIdx: si,
        label: `Set ${si + 1}`,
        start: a - ch.sets[0][0] + 1,
        end: b - ch.sets[0][0],
        qids,
      };
    });
    const hasImg = sets.some(st => st.qids.some(id => !!src.IMG[id.slice(6)]));
    return {
      ci,
      id: `gc_ch_${ci}`,
      n: ch.n,
      h: ch.h || '',
      w: ch.w || '',
      c: ch.c || sets.reduce((acc, s) => acc + s.qids.length, 0),
      hasImg,
      imgChunk: hasImg ? `chunks/rrb-gc-math/img_${ci}.js` : '',
      sets,
    };
  });

  const stats = { exact: 0, paraphrase: 0, img_opt: 0, custom: 0, template: 0, none: 0 };
  const qbank = {};
  const imgByChap = {};

  for (let i = 0; i < src.Q.length; i++) {
    const it = src.Q[i];
    const ci = chIdxOfQ[i];
    const ch = chapters[ci];
    const ask = Number(it[0] || 1);
    const examsStr = String(it[1] || '').trim();
    const exams = examsStr ? examsStr.split('|').map(x => x.trim()).filter(Boolean) : [];
    const im = src.IMG[String(i)] || null;
    const optsRaw = Array.isArray(it[4]) ? it[4] : [];
    const hasPair = optsRaw.some(o => Array.isArray(o));
    const o = optsRaw.map(opt => Array.isArray(opt) ? String(opt[0] || '') : String(opt || ''));
    const oh = hasPair ? optsRaw.map(opt => Array.isArray(opt) ? String(opt[1] || opt[0] || '') : String(opt || '')) : null;
    const ansIdx = Number(it[5] || 0);
    const qid = `RRBGC_${i}`;

    let qEn = String(it[2] || '').trim();
    let qHi = String(it[3] || '').trim();

    let hit = db.exactEn.get(normStrict(qEn)) || db.exactHi.get(normStrict(qHi)) || null;
    let matchKind = hit ? 'exact' : 'none';

    if (!hit && !im) {
      const ns = numsSig(qEn);
      const cands = ns ? (db.byNums.get(ns) || []) : [];
      const upAns = normOpt(o[ansIdx]);
      const upWords = new Set(cleanMathText(qEn).split(' ').filter(w => w.length > 2));
      let best = null, bestScore = 0;
      for (const c of cands) {
        if (upAns && c.ansOpt && upAns !== c.ansOpt) continue;
        let inter = 0;
        for (const w of upWords) if (c.words.has(w)) inter++;
        const jac = inter / (upWords.size + c.words.size - inter);
        if (jac >= 0.5 && jac > bestScore) { bestScore = jac; best = c; }
      }
      if (best) { hit = best; matchKind = 'paraphrase'; }
    } else if (!hit && im) {
      const osig = o.map(normOpt).sort().join('|') + '=>' + normOpt(o[ansIdx]);
      const cands = db.byOpts.get(osig) || [];
      if (cands.length) {
        cands.sort((a, b) => b.pri - a.pri);
        hit = cands[0];
        matchKind = 'img_opt';
      }
    }

    if (!hit && !im) {
      const utw = templateWordSet(qEn);
      if (utw.size >= 4) {
        let best = null, bestScore = 0;
        for (const c of db.tmplList) {
          if (Math.abs(c.tw.size - utw.size) > 10) continue;
          let inter = 0;
          for (const w of utw) if (c.tw.has(w)) inter++;
          const jac = inter / (utw.size + c.tw.size - inter);
          const adj = jac + (c.isRrb ? 0.01 : 0);
          if (jac >= 0.70 && adj > bestScore) { bestScore = adj; best = c; }
        }
        if (best) { hit = best; matchKind = 'template'; }
      }
    }

    let s = '', sh = '';
    const customSol = customSols[qid];
    if ((!hit || matchKind === 'template') && customSol && customSol.s) {
      s = customSol.s;
      sh = customSol.sh || customSol.s;
      matchKind = 'custom';
    } else if (hit) {
      const dbS = String(hit.q.s || '').trim();
      const dbSh = String(hit.q.sh || '').trim();
      if (matchKind === 'template') {
        const refEn = escHtml(stripExamBracketOnly(hit.q.q || hit.q.en || '').replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim());
        const refHi = escHtml(stripExamBracketOnly(hit.q.qh || hit.q.hi || hit.q.q || '').replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim());
        const headEn = `<div style="padding:7px 10px;border-radius:8px;background:rgba(99,102,241,.08);border:1px solid rgba(99,102,241,.28);margin-bottom:8px;font-size:12px"><b>📘 Similar-Number PYQ Method (from DB · different values):</b><br><span style="opacity:.88">Ref Q: ${refEn}</span></div>`;
        const headHi = `<div style="padding:7px 10px;border-radius:8px;background:rgba(99,102,241,.08);border:1px solid rgba(99,102,241,.28);margin-bottom:8px;font-size:12px"><b>📘 समान पैटर्न PYQ हल (डेटाबेस से · संख्याएँ भिन्न हो सकती हैं):</b><br><span style="opacity:.88">Ref Q: ${refHi}</span></div>`;
        s = dbS ? (headEn + dbS) : '';
        sh = dbSh ? (headHi + dbSh) : (dbS ? headHi + dbS : '');
      } else {
        s = adjustOptionNumberInSol(dbS, hit.q.a, ansIdx);
        sh = adjustOptionNumberInSol(dbSh, hit.q.a, ansIdx);
        if (matchKind === 'img_opt') {
          if (!qEn && hit.q.q) qEn = stripExamBracketOnly(hit.q.q);
          if (!qHi && hit.q.qh) qHi = stripExamBracketOnly(hit.q.qh);
        }
      }
    }
    stats[matchKind]++;

    const tagParts = [];
    if (ask > 1) tagParts.push(`Asked ${ask}×`);
    if (exams.length) tagParts.push(exams.slice(0, 5).join(', ') + (exams.length > 5 ? ` +${exams.length - 5}` : ''));

    const qObj = {
      qid,
      sb: 'Math',
      tp: ch.n,
      c: ch.n,
      q: qEn,
      qh: qHi,
      o,
      a: ansIdx,
      s,
      sh,
      ask,
      exams,
      solKind: matchKind,
      __tag: tagParts.join(' · '),
    };
    if (oh) qObj.oh = oh;
    if (im) {
      qObj.imgChap = ci;
      qObj.imgKey = String(i);
      if (!imgByChap[ci]) imgByChap[ci] = {};
      imgByChap[ci][String(i)] = im;
    }
    qbank[qid] = qObj;
  }

  fs.mkdirSync(OUT_IMG_DIR, { recursive: true });
  for (const old of fs.readdirSync(OUT_IMG_DIR)) {
    if (old.endsWith('.js')) fs.unlinkSync(path.join(OUT_IMG_DIR, old));
  }
  let imgChunkCount = 0;
  for (const [ci, mapObj] of Object.entries(imgByChap)) {
    const outPath = path.join(OUT_IMG_DIR, `img_${ci}.js`);
    fs.writeFileSync(
      outPath,
      `(function(){window.MMH_RRB_GC_MATH_IMG=window.MMH_RRB_GC_MATH_IMG||{};Object.assign(window.MMH_RRB_GC_MATH_IMG,${JSON.stringify(mapObj)});})();\n`
    );
    imgChunkCount++;
  }

  const payload = {
    title: 'RRB Maths PYQ (2025–26)',
    subtitle: '21 Chapters · 53 Sets · 1,082 Exam-Weighted PYQs',
    meta: { totalQ: src.Q.length, totalChapters: chapters.length, totalSets: chapters.reduce((a, c) => a + c.sets.length, 0), stats },
    chapters,
    qbank,
  };
  fs.writeFileSync(OUT_MAIN, `window.MMH_RRB_GC_MATH=${JSON.stringify(payload)};\n`);

  const mainMb = (fs.statSync(OUT_MAIN).size / 1024).toFixed(1);
  console.log('Built:', OUT_MAIN, `${mainMb} KB`);
  console.log('Image chunks:', imgChunkCount, 'files under chunks/rrb-gc-math/');
  console.log('Solution match stats:', stats);
}

build();
