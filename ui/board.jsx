import React from 'react';
import {
  useApp,
  standing,
  groups,
  reviewOf,
  reviewing,
  repeated,
  featureOf,
  areaName,
  areaPage,
  areasOf,
  releaseOf,
  threadsOf,
  specOf,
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

/** One line about the specification, worded by what is left to do. */
export function SpecNote({ area }) {
  const s = specOf(useApp().d, area);
  if (s.state === 'read')
    return s.left
      ? '변경 ' + s.total + '건 중 ' + s.left + '건 남음'
      : '변경 ' + s.total + '건 모두 처리';
  return { unread: '변경점 찾기', alone: '이전 버전 PDF 없음', missing: 'PDF 없음' }[s.state];
}
/** One coordinator and every thread hanging from it, with how far each has come. */
export function Threads({ area, labels = true }) {
  const { d, mine, go, page, interactive } = useApp();
  const all = threadsOf(d, area)
    .map((t) => standing(d, t, mine))
    .sort((a, b) => a.group - b.group);
  const rows = all.filter((r) => !r.past);
  const past = all.filter((r) => r.past);
  const here = page === areaPage(area);
  return (
    <div className="map">
      <div className="mapHead">
        {here ? (
          <b>{areaName(d, area)}</b>
        ) : (
          <button className="link" onClick={() => go(areaPage(area))}>
            {areaName(d, area)}
          </button>
        )}
        {labels &&
          d.stages.map((s) => (
            <span key={s} className="stage">
              {s}
            </span>
          ))}
      </div>
      {interactive && ['read', 'unread'].includes(specOf(d, area)?.state) && (
        <button
          className={'link specLink' + (specOf(d, area).left ? ' lit' : '')}
          onClick={() => go(areaPage(area) + '/changes')}
        >
          {specOf(d, area).from ? specOf(d, area).from + '에서 ' + specOf(d, area).to + ', ' : ''}
          <SpecNote area={area} />
        </button>
      )}
      {!all.length && <p className="quiet none">아직 스레드가 없어요.</p>}
      {rows.length > 0 && <Rows rows={rows} />}
      {past.length > 0 && (
        <details className="more past">
          <summary>이전 버전에서 끝난 스레드 {past.length}개</summary>
          <Rows rows={past} />
        </details>
      )}
    </div>
  );
}
function Rows({ rows }) {
  const { d, mine, go } = useApp();
  return (
    <ul className="branch">
      {rows.map((row) => {
        const { t, group, note, fault } = row;
        const at = steps(d, row, mine);
        const filled = Object.keys(at).map(Number);
        const run = t.history[0]?.state === 'running' && t.history[0];
        const old = d.release && releaseOf(d, t) !== d.release && releaseOf(d, t);
        return (
          <li key={t.id} className={group === 1 ? 'live' : ''}>
            <button onClick={() => go(t.id)}>
              <span className="name">
                <b>{t.module}</b>
                <small>
                  {old && old + ' 버전. '}
                  {repeated(d, t) ? featureOf(d, t) : t.goal}
                </small>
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
  );
}
export function Board() {
  const { d, mine, open, interactive } = useApp();
  const rows = d.tasks
    .map((t) => standing(d, t, mine))
    .filter((r) => !r.past)
    .sort((a, b) => b.group - a.group);
  const count = (i) => rows.filter((r) => r.group === i).length;
  const working = [...d.tasks.flatMap((t) => t.history), ...d.reviews].filter(
    (r) => r.state === 'running',
  );
  return (
    <div className="scroll">
      <div className="column wideColumn">
        {(d.areas.length > 0 || d.release) && (
          <p className="release">
            {d.release ? '사양 ' + d.release : '사양 버전을 아직 정하지 않았어요.'}{' '}
            {interactive && (
              <button className="link" onClick={() => open('release')}>
                {d.release ? '버전 바꾸기' : '버전 적기'}
              </button>
            )}
          </p>
        )}
        <h1>
          {rows.length
            ? count(0)
              ? '스레드 ' + count(0) + '개가 내 답을 기다려요.'
              : count(4) === rows.length
                ? '모든 스레드가 끝났어요.'
                : count(1)
                  ? '스레드 ' + count(1) + '개가 일하고 있어요.'
                  : '지금 움직이는 스레드가 없어요.'
            : '진행 중인 스레드가 없어요.'}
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
          </>
        )}
        {areasOf(d).map((key, i) => (
          <Threads key={key} area={key} labels={i === 0} />
        ))}
        {d.tasks.length > 0 && (
          <p className="quiet">
            {working.length
              ? '지금 일하는 중: ' +
                working.map((r) => r.module + ' (' + withModel(r.requested) + ')').join(', ')
              : '지금 일하는 에이전트가 없어요.'}
          </p>
        )}
      </div>
    </div>
  );
}
