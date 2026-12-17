import { describe, expect, it } from 'vitest';
import { buildTopics, selectQuestions, signature, withTotal, type Bank } from './gk';

const bank: Bank = {
  quizzes: [
    {
      c: 'Polity',
      parts: [{ qids: ['q1', 'q2', 'q3'] }],
    },
    {
      c: 'Polity',
      parts: [{ qids: ['q2', 'q4'] }],
    },
    {
      c: 'Geography',
      parts: [{ qids: ['q5'] }],
    },
  ],
  qbank: {
    q1: { qid: 'q1', q: 'Who wrote the Constitution of India?' },
    q2: { qid: 'q2', q: 'Capital of India is New Delhi.' },
    q3: { qid: 'q3', q: 'Capital of India is New Delhi!' },
    q4: { qid: 'q4', q: 'Which article deals with equality?' },
    q5: { qid: 'q5', q: 'Longest river in India?' },
  },
};

describe('GK bank grouping', () => {
  it('groups questions by chapter and removes duplicate ids', () => {
    const topics = buildTopics(bank);
    expect(topics.map((t) => t.name)).toEqual(['Geography', 'Polity']);
    const polity = topics.find((t) => t.name === 'Polity')!;
    expect(polity.n).toBe(4);
    expect(polity.all).toEqual(['q1', 'q2', 'q3', 'q4']);
  });

  it('detects repeated question text as a collapsed variant', () => {
    const polity = buildTopics(bank).find((t) => t.name === 'Polity')!;
    expect(polity.u).toBe(3);
    expect(polity.x).toBe(1);
    expect(polity.collapsed).toEqual(['q3']);
  });

  it('builds an all-questions total with unique ids', () => {
    const total = withTotal(buildTopics(bank), 'railway')[0];
    expect(total.name).toBe('All Railway GK');
    expect(total.n).toBe(5);
    expect(total.all).toHaveLength(5);
  });

  it('returns question objects with their ids for practice', () => {
    const polity = buildTopics(bank).find((t) => t.name === 'Polity')!;
    const questions = selectQuestions(polity, 'unique', bank);
    expect(questions).toHaveLength(3);
    expect(questions.every((q) => !!q.qid && !!q.q)).toBe(true);
  });

  it('normalises question text for signatures', () => {
    expect(signature('Capital of India is New Delhi.')).toBe(signature('capital of india is new delhi!'));
  });
});
