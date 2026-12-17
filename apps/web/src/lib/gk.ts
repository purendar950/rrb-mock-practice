export type Question = {
  qid: string;
  q: string;
  o?: string[];
  a?: number;
  s?: string;
  tp?: string;
  sb?: string;
};

export type Bank = {
  quizzes: Array<{ c?: string; parts?: Array<{ qids?: string[] }> }>;
  qbank: Record<string, Question>;
};

export type Topic = {
  name: string;
  n: number;
  u: number;
  x: number;
  all: string[];
  unique: string[];
  collapsed: string[];
};

export type PracticeMode = 'all' | 'unique' | 'collapsed';

/** Normalises a question stem so repeated variants can be detected. */
export function signature(text: string): string {
  return String(text || '')
    .toLowerCase()
    .replace(/<[^>]*>/g, ' ')
    .replace(/[^a-z0-9]+/g, ' ')
    .replace(/\b\d+\b/g, '#')
    .replace(/\s+/g, ' ')
    .trim();
}

export function buildTopics(bank: Bank): Topic[] {
  const byChapter = new Map<string, Set<string>>();
  for (const quiz of bank.quizzes || []) {
    const chapter = String(quiz.c || 'General Knowledge').trim();
    if (!byChapter.has(chapter)) byChapter.set(chapter, new Set<string>());
    for (const part of quiz.parts || []) {
      for (const id of part.qids || []) {
        if (bank.qbank[id]) byChapter.get(chapter)!.add(id);
      }
    }
  }
  return [...byChapter.entries()]
    .map(([name, ids]) => {
      const all = [...ids];
      const seen = new Set<string>();
      const unique: string[] = [];
      const collapsed: string[] = [];
      for (const id of all) {
        const sig = signature(bank.qbank[id].q);
        if (seen.has(sig)) collapsed.push(id);
        else {
          seen.add(sig);
          unique.push(id);
        }
      }
      return { name, n: all.length, u: unique.length, x: collapsed.length, all, unique, collapsed };
    })
    .sort((a, b) => a.name.localeCompare(b.name));
}

export function withTotal(topics: Topic[], scope: string): Topic[] {
  const total: Topic = {
    name: scope === 'combined' ? 'All GK — Railway and SSC' : scope === 'ssc' ? 'All SSC GK' : 'All Railway GK',
    n: new Set(topics.flatMap((t) => t.all)).size,
    u: new Set(topics.flatMap((t) => t.unique)).size,
    x: new Set(topics.flatMap((t) => t.collapsed)).size,
    all: [...new Set(topics.flatMap((t) => t.all))],
    unique: [...new Set(topics.flatMap((t) => t.unique))],
    collapsed: [...new Set(topics.flatMap((t) => t.collapsed))],
  };
  return [total, ...topics];
}

export function selectQuestions(topic: Topic, mode: PracticeMode, bank: Bank): Question[] {
  return (topic[mode] || [])
    .map((id) => bank.qbank[id] ? { ...bank.qbank[id], qid: id } : null)
    .filter((q): q is Question => !!q);
}
