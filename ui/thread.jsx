import React, { useEffect, useRef, useState } from 'react';
import {
  useApp,
  Button,
  current,
  canRun,
  stamp,
  ids,
  jobOf,
  filesOf,
  freshReviews,
  covers,
  reviewing,
  featureOf,
  areaOf,
  areaName,
  areaPage,
  releaseOf,
  repeated,
  time,
  day,
  modelName,
  withModel,
  labels,
  roles,
  ProfilePicker,
  FileLink,
  origin,
  checkedWords,
} from './common.jsx';
import { Checks, checkTalk } from './verify.jsx';
import { useTaskDraft } from './taskDrafts.jsx';
import { Turn } from './turn.jsx';
import { Requirement } from './answers.jsx';
import { Composer } from './coordinator.jsx';

export const word = (r) =>
  r.state === 'done'
    ? {
        passed: r.auto || r.checked ? '검증 통과' : '검증 통과 보고',
        failed: '검증 실패',
        unverified: '끝남, 검증 전',
      }[r.verification]
    : {
        running: '실행 중',
        stopped: '멈춤',
        failed: '실패',
        interrupted: '중단',
        blocked: '보류',
        unreadable: '기록 오류',
      }[r.state];
const said = (v) => v && v !== '없음' && v;

function Details({ r }) {
  const { d } = useApp();
  const rep = r.report;
  const owner = d.features.find((f) => f.id === r.feature)?.area;
  const now = d.guides?.[(owner ? owner + '/' : '') + r.role];
  const facts = [
    ['검증 근거', rep?.evidence],
    ['시도한 방법', said(rep?.attempts)],
    ['바뀐 파일', r.changed?.length > 0 && r.changed.map((f) => <FileLink key={f} file={f} />)],
    ['제외한 파일', r.extras?.join(', ')],
    ['백업', r.backup && 'results/' + r.id + '/before/'],
    [
      '남은 임시 폴더',
      r.stage_retained && r.stage_id && '.staging/' + r.stage_id + '/work/' + r.module + '/',
    ],
    [
      '모델',
      !r.manual && modelName(r.requested) + ', ' + (labels[r.requested.effort] || r.requested.effort),
    ],
    ['CLI가 보고한 모델', r.observed?.model],
    ['CLI가 보고한 강도', r.observed?.effort],
    ['시작', r.role === 'review' && (r.automatic ? '구현이 끝나 자동으로' : '직접 요청')],
    ['이어받은 보고', r.handoff_from],
    ['소요 시간', r.duration_ms != null && (r.duration_ms / 1000).toFixed(1) + '초'],
    ['지침', r.guide && now && (r.guide === now ? '지금 지침과 같음' : '이 실행 뒤에 지침이 바뀜')],
    ['세션', r.role !== 'review' && !r.manual && (r.resumed ? '이전 대화에서 이어짐' : '새 대화')],
    ['실행 번호', r.id],
  ].filter((x) => x[1]);
  return (
    <details className="more">
      <summary>자세히</summary>
      <dl>
        {facts.map(([k, v]) => (
          <React.Fragment key={k}>
            <dt>{k}</dt>
            <dd>{v}</dd>
          </React.Fragment>
        ))}
      </dl>
    </details>
  );
}
/** What a review found in this thread. Skipped findings can be taken back while they still apply. */
function Findings({ r, t }) {
  const { d, mine, interactive, skipped, restore } = useApp();
  const files = filesOf(t);
  const list = (r.report?.findings || [])
    .map((f, i) => ({ ...f, key: r.id + '#' + i }))
    .filter((f) => files.includes(f.file))
    // While a finding waits for an answer it is shown in full below, so not here as well.
    .filter((f) => !interactive || !mine.some((x) => x.key === f.key));
  if (!list.length) return null;
  const latest = freshReviews(d).includes(r);
  const passed = latest ? list.filter((f) => skipped.includes(f.key)).length : 0;
  return (
    <details className="more">
      <summary>{passed ? '넘어간 지적 ' + passed + '건' : '지적 보기'}</summary>
      <ul className="findings">
        {list.map((f) => (
          <li key={f.key}>
            <b>{f.issue}</b>
            <p>
              <FileLink file={f.file} line={f.line} /> {f.severity}
            </p>
            <p>{f.impact}</p>
            <p>{f.recommendation}</p>
            {interactive && latest && t.state === 'done' && skipped.includes(f.key) && (
              <Button onClick={() => restore(f.key)}>내 차례로 복원</Button>
            )}
          </li>
        ))}
      </ul>
    </details>
  );
}
const doing = {
  command: '명령을 실행하고 있어요.',
  file_change: '파일을 고치고 있어요.',
  tool: '도구를 쓰고 있어요.',
  search: '검색하고 있어요.',
};
const lasted = (ms) => {
  const s = Math.max(0, Math.floor(ms / 1000));
  return s < 60 ? s + '초' : s < 3600 ? Math.floor(s / 60) + '분' : Math.floor(s / 3600) + '시간';
};
const STILL = 180000; // Long enough that a person starts to wonder whether it hangs.
/** Whether a run is moving. Events are hints from the CLI, and some CLIs send none. */
export function Working({ r, text }) {
  const [now, tick] = useState(Date.now());
  useEffect(() => {
    const timer = setInterval(() => tick(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  const last = r.events?.at(-1);
  const step = last?.kind.match(/^(\w+)_started$/)?.[1];
  const still = last && now - new Date(last.time);
  return (
    <p className="quiet working">
      <span className="turning" aria-hidden="true" /> {doing[step] || text}{' '}
      {lasted(now - new Date(r.started))}째
      {still > STILL && <b>, {lasted(still)} 동안 새 움직임이 없어요.</b>}
    </p>
  );
}
/** One round trip: what the thread was told, and what it reported back. */
function Exchange({ r, t, first }) {
  const { d, open, interactive } = useApp();
  const rep = r.report;
  const bad = ['failed', 'interrupted', 'unreadable'].includes(r.state) || r.verification === 'failed';
  const found = r.role === 'review' && rep?.findings.filter((f) => filesOf(t).includes(f.file)).length;
  if (r.role === 'review')
    return (
      <div className="report">
        <p className="who">
          {r.review_scope === 'integration' ? r.modules.join(', ') + ' 통합 리뷰' : '코드 리뷰'},{' '}
          {withModel(r.requested)}
          {r.stale && ', 이전 버전'} <time title={day(r.started)}>{time(r.started)}</time>
        </p>
        {r.state === 'running' ? (
          <Working r={r} text="새 세션에서 코드를 읽고 있어요." />
        ) : (
          <p className={r.error ? 'bad' : ''}>
            {r.error ||
              (!rep
                ? '리뷰 결과를 확인할 수 없어요.'
                : (found ? '이 스레드의 지적 ' + found + '건. ' : '이 스레드의 지적 없음. ') +
                  rep.summary)}
          </p>
        )}
        {rep?.uncertain?.length > 0 && <p>확인 필요: {rep.uncertain.join(', ')}</p>}
        {rep?.unverified?.length > 0 && (
          <p className="quiet">검증하지 않음: {rep.unverified.join(', ')}</p>
        )}
        <Findings r={r} t={t} />
        <Details r={r} />
      </div>
    );
  const order = d.messages?.find((m) => m.briefs?.[t.id] && m.briefs[t.id] === r.instruction);
  const fix = /^R\d+의 지적/.test(r.instruction || '');
  return (
    <>
      <div className="mine">
        <span className="to">{order || (first && !r.instruction) ? '코디네이터' : '나'}</span>
        <p>
          {r.manual
            ? '직접 고친 내용을 확정했어요.'
            : fix
              ? r.instruction.split('\n').slice(1).join('\n')
              : r.instruction || (first ? t.goal : '다시 실행')}
        </p>
      </div>
      {!r.manual && (
        <div className="report">
          <p className="who">
            {roles[r.role]}, {withModel(r.requested)}{' '}
            <time title={day(r.started)}>{time(r.started)}</time>
          </p>
          {r.state === 'running' ? (
            <Working r={r} text="실행하고 있어요." />
          ) : (
            <>
              <p className={bad ? 'bad' : ''}>
                {rep?.summary || r.error || word(r)}
                {rep && !(t.checks?.armed && r.verification === 'unverified') && (
                  <span className="quiet"> ({word(r)})</span>
                )}
              </p>
              {said(rep?.remaining) && <p>남은 일: {rep.remaining}</p>}
              {interactive && r.draft?.state === 'available' && (
                <Button onClick={() => open('draft', { run: r.id, id: r.task })}>바뀐 부분 보기</Button>
              )}
              {interactive && r.changed?.length > 0 && r.role === 'implementation' && (
                <Button onClick={() => open('changed', { run: r.id })}>바뀐 코드 보기</Button>
              )}
              <Details r={r} />
            </>
          )}
        </div>
      )}
      {r.checked && (
        <div className="mine">
          <span className="to">직접 확인</span>
          <p>{[checkedWords(r), r.checked.note].filter(Boolean).join('\n')}</p>
        </div>
      )}
    </>
  );
}
export function Thread({ t }) {
  const { d, mine, send, run, busy, online, open, interactive, go } = useApp();
  const [text, setText, clearText] = useTaskDraft(t, 'instruction', '');
  const [profile, choose] = useState({});
  const state = current(d, t);
  const driver = d.profiles?.models?.find(
    (m) => m.alias === (profile.model || t.profile?.alias),
  )?.driver;
  const link = t.sessions?.[driver];
  const [fresh, renew] = useState(false);
  const mustRenew = link === 'broken';
  const running = t.history[0]?.state === 'running' && t.history[0];
  const job = jobOf(d, t);
  const decisions = d.decisions.filter((x) => t.decisions.includes(x.id));
  const checks = t.checks || {};
  const talk = [
    ...t.history,
    ...d.reviews.filter((r) => covers(r, t)),
    ...checkTalk(checks.records),
  ].sort((a, b) => (a.started < b.started ? -1 : 1));
  // The first order repeats the goal word for word.
  const begun = t.history.at(-1);
  const told = begun && !begun.manual && !begun.instruction;
  const scroll = useRef(null);
  const tail = talk.at(-1);
  const settled = useRef(false);
  const own = mine.filter((x) => x.t.id === t.id);
  const stopping = running && d.stopping?.includes(running.id);
  const start = async () => {
    if (await run([t], { instruction: text, profile, fresh: fresh || mustRenew })) {
      clearText();
      choose({});
      renew(false);
    }
  };
  useEffect(() => {
    // Open at the latest exchange; afterwards follow only when something new is said.
    if (settled.current || talk.length > 1) scroll.current.scrollTop = scroll.current.scrollHeight;
    settled.current = true;
  }, [
    tail?.id,
    tail?.state,
    own[0]?.key,
    tail?.list?.length,
    tail?.list?.at(-1).state,
    t.history[0]?.checked?.time,
  ]);
  return (
    <>
      <div className="scroll" ref={scroll}>
        <div className="column thread">
          <p className="crumb">
            <button className="link" onClick={() => go(areaPage(areaOf(d, t)))}>
              {areaName(d, areaOf(d, t))}
            </button>
            {areaOf(d, t) ? ' 코디네이터가 맡긴 스레드' : '가 맡긴 스레드'}
            {releaseOf(d, t) && ', 사양 ' + releaseOf(d, t)}
          </p>
          <h1>{t.module}</h1>
          {!told && <p className="goal">{t.goal}</p>}
          <details className="more">
            <summary>
              전달되는 내용: 파일 {t.files.length + t.context.length}개, 결정 {decisions.length}건
              {interactive && ', ' + roles[t.role] + ' 지침'}
            </summary>
            <dl>
              {repeated(d, t) && (
                <>
                  <dt>기능</dt>
                  <dd>{featureOf(d, t)}</dd>
                </>
              )}
              {decisions.map((x) => (
                <React.Fragment key={x.id}>
                  <dt>결정</dt>
                  <dd>
                    {x.answer}
                    {origin(x.source) && <small>{x.source}</small>}
                  </dd>
                </React.Fragment>
              ))}
              <dt>완료 조건</dt>
              <dd>{t.accept}</dd>
              {origin(t.source) && (
                <>
                  <dt>사양</dt>
                  <dd>
                    {t.source}
                    {t.basis && (
                      <span className="reqs">
                        {t.basis.requirements.map((id) => (
                          <Requirement key={id} study={t.basis.study} id={id} />
                        ))}
                      </span>
                    )}
                  </dd>
                </>
              )}
              <dt>파일</dt>
              <dd>
                {t.files.map((f) => (
                  <FileLink key={f} file={t.module + '/' + f} />
                ))}
                {t.context.length > 0 && <small>참고</small>}
                {t.context.map((f) => (
                  <FileLink key={f} file={t.module + '/' + f} />
                ))}
              </dd>
            </dl>
          </details>
          {interactive && (
            <div className="acts">
              <Button onClick={() => open('decide', { ids: [t.id] })}>결정 전달</Button>
              {t.role === 'implementation' && !t.missing?.length && t.history.length > 0 && (
                <Button
                  disabled={busy || reviewing(d, t)}
                  onClick={() => send({ action: 'review', tasks: ids([t]), stamps: stamp([t]) })}
                >
                  리뷰 받기
                </Button>
              )}
            </div>
          )}
          {t.problem && <p className="bad">{t.problem}</p>}
          {talk.map((r) =>
            r.list ? (
              <Checks key={r.id} list={r.list} t={t} />
            ) : (
              <Exchange key={r.id} r={r} t={t} first={r === t.history.at(-1)} />
            ),
          )}
          {interactive && t.role === 'implementation' && ['done', 'test_failed'].includes(state) && (
            <div className="acts">
              {d.connected.length > 0 && !checks.armed && (
                <Button
                  disabled={busy}
                  onClick={() =>
                    send({ action: 'verify', op: 'start', tasks: [t.id], stamps: stamp([t]) })
                  }
                >
                  {d.connected.includes('tc') ? 'TC 작성과 검증 시작' : '검증 시작'}
                </Button>
              )}
              {!['build', 'sil'].every((k) => d.connected.includes(k)) && (
                <Button onClick={() => open('check', { id: t.id })}>
                  {t.history[0]?.checked ? '빌드, SIL 결과 고치기' : '빌드, SIL 결과 적기'}
                </Button>
              )}
            </div>
          )}
          {interactive && !running && checks.next?.busy && (
            <div className="acts">
              <Button
                disabled={busy || d.stopping?.includes(checks.next.busy)}
                onClick={() => send({ action: 'stop', run: checks.next.busy })}
              >
                {d.stopping?.includes(checks.next.busy) ? '멈추는 중' : '멈추기'}
              </Button>
            </div>
          )}
          {interactive && (running || job) && (
            <div className="acts">
              {running ? (
                <Button
                  disabled={busy || stopping}
                  onClick={() => send({ action: 'stop', run: running.id })}
                >
                  {stopping ? '멈추는 중' : '멈추기'}
                </Button>
              ) : (
                <>
                  <span className="quiet">다른 스레드가 끝나면 시작해요.</span>
                  <Button disabled={busy} onClick={() => send({ action: 'cancel', job: job.id })}>
                    취소
                  </Button>
                </>
              )}
            </div>
          )}
          {!talk.length && state === 'ready' && <p className="quiet notYet">아직 시작하지 않았어요.</p>}
          {interactive
            ? own.map((x) => <Turn key={x.key} turn={x} />)
            : own.map((x) => (
                <p key={x.key} className="held">
                  {x.label}. {x.f?.issue || (!x.next && t.question) || t.history[0]?.report?.evidence}
                </p>
              ))}
        </div>
      </div>
      {interactive && canRun(d, t) && (
        <div className="dock">
          <div className="column">
            <Composer
              value={text}
              onChange={setText}
              onSend={start}
              focusKey={t.id}
              label={t.module + '에 보낼 지시'}
              placeholder={t.module + '에 직접 지시하기'}
              disabled={busy || !online}
              action={
                <Button kind="primary" disabled={busy || !online} onClick={start}>
                  {text.trim() ? '지시하고 실행' : t.history.length ? '다시 실행' : '실행'}
                </Button>
              }
            >
              <details className="once">
                <summary>
                  {profile.model || profile.effort || fresh
                    ? '이번만 다르게 실행'
                    : '모델과 대화 이어가기'}
                </summary>
                <ProfilePicker
                  role={t.role}
                  value={profile}
                  onChange={choose}
                  base={t.profile}
                  optional
                />
                <label>
                  <input
                    type="checkbox"
                    checked={fresh || mustRenew}
                    disabled={mustRenew}
                    onChange={(e) => renew(e.target.checked)}
                  />
                  이전 대화를 잇지 않고 새로 시작
                </label>
              </details>
            </Composer>
          </div>
        </div>
      )}
    </>
  );
}
