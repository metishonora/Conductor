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
  time,
} from './common.jsx';

const marks = ['ask', 'run', 'todo', 'stop', 'done'];
const REVIEW = 6;

/** Where one thread stands: its own stage, then the review of its result. */
function steps(d, row, mine) {
  const { t, group, note, fault } = row;
  const own = mine.filter((x) => x.t.id === t.id);
  const checking = own[0]?.kind === 'verify';
  const aboutReview = own.length > 0 && ['finding', 'review'].includes(own[0].kind);
  const waits = note === '차례 기다림';
  const finished = aboutReview || checking || t.state === 'done';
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
  const named = Object.keys(list).map((n) => [d.stages[n - 1], list[n]]);
  if (finished || t.state === 'test_failed') named.push(...checkSteps(d, t));
  return named;
}
/** The connected checks after the result. The board test appears only where SIL cannot tell. */
function checkSteps(d, t) {
  const { next, records = [], armed } = t.checks || {};
  if (!armed) return [];
  const auto = t.history[0]?.auto || {};
  const tc = records.findLast((r) => r.kind === 'tc' && r.state === 'done');
  const at = (kinds, done) =>
    next && kinds.includes(next.kind || next.do)
      ? next.busy
        ? 'run'
        : next.do
          ? 'todo'
          : 'ask' + (['failed', 'error'].includes(next.turn) ? ' bad' : '')
      : done
        ? 'done'
        : 'todo';
  const has = (k) => d.connected.includes(k);
  return [
    has('tc') && ['TC', at(['tc'], tc)],
    (has('sil') || has('build')) && [
      has('sil') ? 'SIL' : '빌드',
      at(['build', 'sil'], auto[has('sil') ? 'sil' : 'build'] === 'passed'),
    ],
    has('t32') && tc?.left.length > 0 && ['T32', at(['plan', 't32'], auto.t32 === 'passed')],
  ].filter(Boolean);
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
  if (s.state === 'read') return s.left ? '맡길 것 ' + s.left + '건 남음' : '변경점 모두 처리';
  return { unread: '변경점 찾기', alone: '사양 보기', missing: 'PDF 없음' }[s.state];
}
/** One coordinator and every thread hanging from it, with how far each has come. */
export function Threads({ area }) {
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
              <span className="steps">
                {at.map(([name, mark]) => (
                  <span key={name}>
                    <i className={'dot ' + mark} role="img" aria-label={words[mark]} />
                    {name}
                  </span>
                ))}
              </span>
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
  const unverified = rows.filter((r) => r.unsure).length;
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
                ? '모든 스레드가 끝났어요.' +
                  (unverified ? ' ' + unverified + '개는 검증 전이에요.' : '')
                : count(1)
                  ? '스레드 ' + count(1) + '개가 일하고 있어요.'
                  : '지금 움직이는 스레드가 없어요.'
            : '진행 중인 스레드가 없어요.'}
        </h1>
        {areasOf(d).map((key) => (
          <Threads key={key} area={key} />
        ))}
      </div>
    </div>
  );
}
