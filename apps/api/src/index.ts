import express from 'express';
import fs from 'node:fs';
import path from 'node:path';

const ROOT = path.resolve(process.env.DATA_DIR || path.join(process.cwd(), '../..'));
const PORT = Number(process.env.PORT || 8787);

type Bank = { quizzes: unknown[]; qbank: Record<string, Question> };
type Question = { q: string; o?: string[]; a?: number; s?: string; tp?: string; sb?: string; qid?: string };

function readBank(file: string, globalKey: string): Bank {
  const source = fs.readFileSync(path.join(ROOT, file), 'utf8');
  const marker = `window.${globalKey}=`;
  const at = source.indexOf(marker);
  if (at < 0) throw new Error(`Missing ${globalKey} in ${file}`);
  const raw = source.slice(at + marker.length).trim().replace(/;$/, '');
  return JSON.parse(raw) as Bank;
}

const RAILWAY = { file: 'data-chapter-gk.js', key: 'MMH_CHAPTER_GK' };
const SSC = { file: 'data-ssc-chapter-gk.js', key: 'MMH_SSC_CHAPTER_GK' };

const cache = new Map<string, Bank>();
function bankFor(scope: string): Bank {
  if (cache.has(scope)) return cache.get(scope)!;
  let bank: Bank;
  if (scope === 'combined') {
    const a = readBank(RAILWAY.file, RAILWAY.key);
    const b = readBank(SSC.file, SSC.key);
    bank = {
      quizzes: [...a.quizzes, ...b.quizzes],
      qbank: { ...a.qbank, ...b.qbank },
    };
  } else if (scope === 'ssc') {
    bank = readBank(SSC.file, SSC.key);
  } else {
    bank = readBank(RAILWAY.file, RAILWAY.key);
  }
  cache.set(scope, bank);
  return bank;
}

const app = express();
app.use(express.json());

app.get('/api/health', (_req, res) => {
  res.json({ status: 'ok', app: 'StudyPlanner API' });
});

app.get('/api/banks/gk', (req, res) => {
  const scope = String(req.query.scope || 'railway');
  if (!['railway', 'ssc', 'combined'].includes(scope)) {
    res.status(400).json({ error: 'scope must be railway, ssc or combined' });
    return;
  }
  try {
    const bank = bankFor(scope);
    res.set('Cache-Control', 'public, max-age=3600');
    res.json(bank);
  } catch (error) {
    res.status(500).json({ error: 'Unable to load the question bank', detail: String(error) });
  }
});

const dist = path.join(ROOT, 'apps/web/dist');
if (fs.existsSync(dist)) {
  app.use(express.static(dist));
  app.get('*', (_req, res) => res.sendFile(path.join(dist, 'index.html')));
}

app.listen(PORT, '127.0.0.1', () => {
  console.log(`StudyPlanner API listening on http://127.0.0.1:${PORT}`);
});
