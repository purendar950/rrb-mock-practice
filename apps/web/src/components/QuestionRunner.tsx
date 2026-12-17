import { useEffect, useMemo, useState } from 'react';
import type { Question } from '../lib/gk';

type Props = {
  title: string;
  questions: Question[];
  onExit: () => void;
};

function plain(text: string): string {
  return String(text || '').replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim();
}

export function QuestionRunner({ title, questions, onExit }: Props) {
  const [index, setIndex] = useState(0);
  const [selected, setSelected] = useState<number | null>(null);
  const [revealed, setRevealed] = useState(false);
  const [correct, setCorrect] = useState(0);
  const [elapsed, setElapsed] = useState(0);

  useEffect(() => {
    const id = window.setInterval(() => setElapsed((v) => v + 1), 1000);
    return () => window.clearInterval(id);
  }, []);

  const question = questions[index];
  const options = useMemo(() => question?.o || [], [question]);
  const finished = index >= questions.length;
  const clock = `${String(Math.floor(elapsed / 60)).padStart(2, '0')}:${String(elapsed % 60).padStart(2, '0')}`;

  function check() {
    if (selected == null) return;
    setRevealed(true);
    if (selected === question.a) setCorrect((v) => v + 1);
  }

  function next() {
    setIndex((v) => v + 1);
    setSelected(null);
    setRevealed(false);
  }

  if (finished) {
    return (
      <div className="panel question">
        <h2>Practice complete</h2>
        <p className="muted">{title}</p>
        <div className="notice">You answered {correct} of {questions.length} questions correctly in {clock}.</div>
        <div className="runner-actions">
          <button className="btn primary" onClick={() => { setIndex(0); setCorrect(0); setElapsed(0); }}>Practice again</button>
          <button className="btn" onClick={onExit}>Back to topics</button>
        </div>
      </div>
    );
  }

  return (
    <div className="panel question">
      <div className="question-meta">
        <span>{title}</span>
        <span>Question {index + 1} of {questions.length} · Time used {clock}</span>
      </div>
      <div className="qtext">{plain(question.q)}</div>
      <div className="options">
        {options.map((option, i) => {
          const isCorrect = revealed && i === question.a;
          const isWrong = revealed && selected === i && i !== question.a;
          return (
            <button
              key={i}
              className={`option${selected === i ? ' selected' : ''}${isCorrect ? ' correct' : ''}${isWrong ? ' incorrect' : ''}`}
              onClick={() => !revealed && setSelected(i)}
              disabled={revealed}
            >
              <strong>{String.fromCharCode(65 + i)}.</strong>
              <span>{plain(option)}</span>
            </button>
          );
        })}
      </div>
      <div className="runner-actions">
        {!revealed ? (
          <button className="btn primary" onClick={check} disabled={selected == null}>Check answer</button>
        ) : (
          <button className="btn primary" onClick={next}>{index + 1 === questions.length ? 'Finish practice' : 'Next question'}</button>
        )}
        <button className="btn" onClick={onExit}>Exit practice</button>
      </div>
    </div>
  );
}
