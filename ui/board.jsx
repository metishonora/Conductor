import React from 'react';
import {
  useApp,
  standing,
  groups,
  reviewOf,
  reviewing,
  repeated,
  featureOf,
  withModel,
  time,
} from './common.jsx';

const marks = ['ask', 'run', 'todo', 'stop', 'done'];
const REVIEW = 6;

/** What each stage column holds for one thread: its own stage, then the review of its result. */
function steps(d, row, mine) {
  const { t, group, note, fault } = row;
  const own = mine.filter((x) => x.t.id === t.id);
  const aboutReview = own.length > 0 && ['finding', 'review'].includes(own[0].kind);
  const waits = note === '차례 기다림';
  const finished = aboutReview || t.state === 'done';
  const list = { [t.stage]: finished ? 'done' : fault ? 'ask bad' : waits ? 'todo' : marks[group] };
  const r = finished && t.role === 'implementation' && t.stage !== REVIEW && reviewOf(d, t);
  if (r)
    list[REVIEW] = reviewing(d, t)
      ? 'run'
      : aboutReview
        ? 'ask' + (fault ? ' bad' : '')
        : r.stale
          ? 'todo'
          : 'done';
  return list;
}
const words = {
  ask: '확인 필요',
  'ask bad': '실패',
  run: '진행 중',
  todo: '시작 전',
  stop: '멈춤',
  done: '끝남',
};

/** The coordinator and every thread hanging from it, with how far each has come. */
export function Threads() {
  const { d, mine, go } = useApp();
  const rows = d.tasks.map((t) => standing(d, t, mine)).sort((a, b) => a.group - b.group);
  return (
    <div className="map">
      <div className="mapHead">
        <button className="link" onClick={() => go('')}>
          코디네이터
        </button>
        {d.stages.map((s) => (
          <span key={s} className="stage">
            {s}
          </span>
        ))}
      </div>
      <ul className="branch">
        {rows.map((row) => {
          const { t, group, note, fault } = row;
          const at = steps(d, row, mine);
          const filled = Object.keys(at).map(Number);
          const run = t.history[0]?.state === 'running' && t.history[0];
          return (
            <li key={t.id} className={group === 1 ? 'live' : ''}>
              <button onClick={() => go(t.id)}>
                <span className="name">
                  <b>{t.module}</b>
                  <small>{repeated(d, t) ? featureOf(d, t) : t.goal}</small>
                </span>
                {d.stages.map((s, i) => (
                  <span
                    key={s}
                    className={
                      'cell' +
                      (i + 1 > Math.min(...filled) && i + 1 <= Math.max(...filled) ? ' joined' : '')
                    }
                  >
                    {at[i + 1] && (
                      <i
                        className={'dot ' + at[i + 1]}
                        role="img"
                        aria-label={s + ' ' + words[at[i + 1]]}
                      />
                    )}
                  </span>
                ))}
                <span className={'note' + (group === 0 ? (fault ? ' bad' : ' lit') : '')}>
                  {note || (run ? time(run.started) + '부터' : groups[group])}
                </span>
              </button>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
export function Board() {
  const { d, mine } = useApp();
  const rows = d.tasks.map((t) => standing(d, t, mine)).sort((a, b) => b.group - a.group);
  const count = (i) => rows.filter((r) => r.group === i).length;
  const working = [...d.tasks.flatMap((t) => t.history), ...d.reviews].filter(
    (r) => r.state === 'running',
  );
  return (
    <div className="scroll">
      <div className="column wideColumn">
        <h1>
          {rows.length
            ? count(0)
              ? '스레드 ' + count(0) + '개가 내 답을 기다려요.'
              : count(4) === rows.length
                ? '모든 스레드가 끝났어요.'
                : count(1)
                  ? '스레드 ' + count(1) + '개가 일하고 있어요.'
                  : '지금 움직이는 스레드가 없어요.'
            : '아직 스레드가 없어요.'}
        </h1>
        {rows.length > 0 && (
          <>
            <div className="gauge" aria-hidden="true">
              {rows.map((r) => (
                <i key={r.t.id} className={marks[r.group] + (r.fault ? ' bad' : '')} />
              ))}
            </div>
            <p className="tally">
              {groups.map(
                (g, i) =>
                  count(i) > 0 && (
                    <span key={g} className={i === 0 ? 'lit' : ''}>
                      {g + ' ' + count(i)}
                    </span>
                  ),
              )}
            </p>
            <Threads />
            <p className="quiet">
              {working.length
                ? '지금 일하는 중: ' +
                  working.map((r) => r.module + ' (' + withModel(r.requested) + ')').join(', ')
                : '지금 일하는 에이전트가 없어요.'}
            </p>
          </>
        )}
      </div>
    </div>
  );
}
