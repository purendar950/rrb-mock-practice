import { useEffect, useState } from 'react';
import { GkPracticePage } from './pages/GkPracticePage';

type Scope = 'railway' | 'ssc' | 'combined';

const GROUPS = [
  { label: 'Workspace', items: [{ key: 'home', icon: '⌂', label: 'Home' }, { key: 'exams', icon: '▤', label: 'Exam-wise Mocks' }, { key: 'chapters', icon: '▦', label: 'Chapter-wise PYQ' }] },
  { label: 'Maths Practice', items: [{ key: 'maths', icon: '∑', label: 'Maths Practice' }] },
  { label: 'Reasoning Practice', items: [{ key: 'reasoning', icon: '◇', label: 'Reasoning Practice' }] },
  { label: 'English Practice', items: [{ key: 'english', icon: 'Aa', label: 'English Practice' }] },
  { label: 'GK Practice', items: [
    { key: 'gk/railway', icon: '🚂', label: 'Railway GK' },
    { key: 'gk/ssc', icon: '🏛', label: 'SSC GK' },
    { key: 'gk/combined', icon: '🌐', label: 'Combined GK' },
  ] },
  { label: 'Personal', items: [{ key: 'attempted', icon: '✅', label: 'Attempted Tests' }, { key: 'saved', icon: '🔖', label: 'Saved Questions' }, { key: 'revision', icon: '◎', label: 'Revision & Insights' }] },
];

function routeFromHash(): string {
  const value = window.location.hash.replace(/^#\/?/, '');
  return value || 'home';
}

export function App() {
  const [route, setRoute] = useState(routeFromHash());

  useEffect(() => {
    const onChange = () => setRoute(routeFromHash());
    window.addEventListener('hashchange', onChange);
    return () => window.removeEventListener('hashchange', onChange);
  }, []);

  const gkMatch = route.match(/^gk\/(railway|ssc|combined)$/);
  const scope = (gkMatch?.[1] || 'railway') as Scope;
  const isGk = !!gkMatch;

  return (
    <div className="app">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark">SP</div>
          <div><b>STUDYPLANNER</b><small>Structured exam practice</small></div>
        </div>
        {GROUPS.map((group) => (
          <div className="side-group" key={group.label}>
            <div className="side-label">{group.label}</div>
            <div className="items">
              {group.items.map((item) => (
                <button
                  key={item.key}
                  className={route === item.key ? 'on' : ''}
                  onClick={() => { window.location.hash = `#/${item.key}`; }}
                >
                  <span className="ico">{item.icon}</span><span>{item.label}</span>
                </button>
              ))}
            </div>
          </div>
        ))}
      </aside>

      <main className="main">
        {isGk ? (
          <GkPracticePage scope={scope} />
        ) : (
          <>
            <div className="topbar">
              <div><h1>StudyPlanner</h1><p>Structured practice for RRB and SSC examinations.</p></div>
              <span className="badge">React preview</span>
            </div>
            <div className="panel">
              <h2>This area is being migrated</h2>
              <p className="muted">The GK practice section is available in this preview. The other sections remain available on the current site while they are ported.</p>
            </div>
          </>
        )}
      </main>
    </div>
  );
}
