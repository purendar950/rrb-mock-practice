import { useEffect, useMemo, useState } from 'react';
import { buildTopics, selectQuestions, withTotal, type Bank, type PracticeMode, type Question } from '../lib/gk';
import { QuestionRunner } from '../components/QuestionRunner';

type Scope = 'railway' | 'ssc' | 'combined';

const SCOPES: Array<{ id: Scope; label: string }> = [
  { id: 'railway', label: 'Railway GK' },
  { id: 'ssc', label: 'SSC GK' },
  { id: 'combined', label: 'Combined GK' },
];

const MODES: Array<{ id: PracticeMode; label: string; key: 'n' | 'u' | 'x' }> = [
  { id: 'all', label: 'Practice all', key: 'n' },
  { id: 'unique', label: 'Practice unique', key: 'u' },
  { id: 'collapsed', label: 'Practice repeated variants', key: 'x' },
];

export function GkPracticePage({ scope }: { scope: Scope }) {
  const [bank, setBank] = useState<Bank | null>(null);
  const [error, setError] = useState('');
  const [active, setActive] = useState<{ title: string; questions: Question[] } | null>(null);

  useEffect(() => {
    let live = true;
    setBank(null);
    setError('');
    setActive(null);
    fetch(`/api/banks/gk?scope=${scope}`)
      .then((response) => {
        if (!response.ok) throw new Error(`Request failed with status ${response.status}`);
        return response.json() as Promise<Bank>;
      })
      .then((data) => { if (live) setBank(data); })
      .catch((cause) => { if (live) setError(`Unable to load the question bank. ${String(cause)}`); });
    return () => { live = false; };
  }, [scope]);

  const topics = useMemo(() => (bank ? withTotal(buildTopics(bank), scope) : []), [bank, scope]);

  function start(topicName: string, mode: PracticeMode) {
    if (!bank) return;
    const topic = topics.find((t) => t.name === topicName);
    if (!topic) return;
    const questions = selectQuestions(topic, mode, bank);
    if (!questions.length) return;
    setActive({ title: `${topicName} · ${mode}`, questions });
  }

  if (active) return <QuestionRunner title={active.title} questions={active.questions} onExit={() => setActive(null)} />;

  return (
    <>
      <div className="topbar">
        <div>
          <h1>GK practice</h1>
          <p>Chapter-wise previous-year questions from the Railway and SSC banks.</p>
        </div>
        <span className="badge">Chapter sets</span>
      </div>

      <div className="scopes">
        {SCOPES.map((item) => (
          <button key={item.id} className={scope === item.id ? 'on' : ''} onClick={() => window.location.hash = `#/gk/${item.id}`}>
            {item.label}
          </button>
        ))}
      </div>

      {error && <div className="error">{error}</div>}
      {!bank && !error && <div className="panel"><p className="muted">Loading the question bank…</p></div>}

      {topics.length > 0 && (
        <div className="cards">
          {topics.map((topic) => (
            <div className="card" key={topic.name}>
              <h3>{topic.name}</h3>
              <div className="count">{topic.n} questions · {topic.u} unique · {topic.x} repeated variants</div>
              <div className="actions">
                {MODES.map((mode) => (
                  <button key={mode.id} disabled={!topic[mode.key]} onClick={() => start(topic.name, mode.id)}>
                    {mode.label} ({topic[mode.key]})
                  </button>
                ))}
              </div>
            </div>
          ))}
        </div>
      )}
    </>
  );
}
