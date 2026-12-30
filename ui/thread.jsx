import React, { useState } from 'react';
import { ChevronRight } from 'lucide-react';
import {
  useApp,
  Button,
  current,
  canRun,
  stamp,
  ids,
  jobOf,
  covers,
  freshReviews,
  reviewing,
  featureOf,
  repeated,
  time,
  day,
  modelName,
  labels,
  ProfilePicker,
} from './common.jsx';
import { ReviewHistory } from './reviewHistory.jsx';
import { useTaskDraft } from './taskDrafts.jsx';
import { Turn } from './turn.jsx';
import { Composer } from './coordinator.jsx';

const word = (r) =>
  r.state === 'done'
    ? { passed: '에이전트가 검증 통과로 보고', failed: '검증 실패', unverified: '검증 전' }[
        r.verification
      ]
    : {
        running: '실행 중',
        stopped: '중지',
        failed: '실패',
        interrupted: '중단',
        blocked: '보류',
        unreadable: '기록 오류',
      }[r.state];
function Run({ r }) {
  const { open, interactive } = useApp();
  const rep = r.report;
  const facts = [
    ['지시', r.instruction],
    ['검증 근거', rep?.evidence],
    ['남은 일', rep?.remaining !== '없음' && rep?.remaining],
    ['시도한 방법', rep?.attempts !== '없음' && rep?.attempts],
    ['오류', r.error],
    ['바뀐 파일', r.changed?.join(', ')],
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
    ['세션', r.manual ? '직접 수정' : r.resumed ? '이전 대화에서 이어짐' : '새 대화'],
    ['실행 번호', r.id],
  ].filter((x) => x[1]);
  return (
    <details className="run">
      <summary>
        <time title={day(r.started)}>{time(r.started)}</time>
        <span>{rep?.summary || r.instruction || r.error || '실행'}</span>
        <em>{word(r)}</em>
        <ChevronRight size={15} aria-hidden="true" />
      </summary>
      <dl>
        {facts.map(([k, v]) => (
          <React.Fragment key={k}>
            <dt>{k}</dt>
            <dd>{v}</dd>
          </React.Fragment>
        ))}
      </dl>
      {interactive && r.draft?.state === 'available' && (
        <Button onClick={() => open('draft', { run: r.id, id: r.task })}>바뀐 부분 보기</Button>
      )}
    </details>
  );
}
export function Thread({ t }) {
  const { d, mine, send, run, busy, online, open, interactive } = useApp();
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
  const review = freshReviews(d).find((r) => covers(r, t));
  const own = mine.filter((x) => x.t.id === t.id);
  const stopping = running && d.stopping?.includes(running.id);
  const start = async () => {
    if (await run([t], { instruction: text, profile, fresh: fresh || mustRenew })) {
      clearText();
      choose({});
      renew(false);
    }
  };
  const status = running
    ? time(running.started) + '부터 실행하고 있어요.'
    : job
      ? '앞 작업이 끝나면 시작해요.'
      : state === 'done'
        ? review?.state === 'running'
          ? '끝났고, 다른 세션이 리뷰하고 있어요.'
          : t.history[0]?.verification === 'passed'
            ? '끝났어요. 에이전트가 검증을 통과했다고 보고했어요.'
            : '끝났어요. 아직 검증하지 않았어요.'
        : state === 'ready'
          ? '아직 시작하지 않았어요.'
          : state === 'stopped'
            ? '멈춰 두었어요.'
            : '';
  return (
    <>
      <div className="scroll" key={t.id}>
        <div className="column thread">
          <h1>{t.module}</h1>
          <p className="goal">{t.goal}</p>
          {repeated(d, t) && <p className="quiet">{featureOf(d, t)}</p>}
          {status && (
            <p className="status">
              {status}
              {interactive && running && (
                <Button
                  disabled={busy || stopping}
                  onClick={() => send({ action: 'stop', run: running.id })}
                >
                  {stopping ? '멈추는 중' : '멈추기'}
                </Button>
              )}
              {interactive && job && (
                <Button disabled={busy} onClick={() => send({ action: 'cancel', job: job.id })}>
                  취소
                </Button>
              )}
            </p>
          )}
          {t.problem && <p className="bad">{t.problem}</p>}
          {interactive
            ? own.map((x) => <Turn key={x.key} turn={x} />)
            : own.map((x) => (
                <p key={x.key} className="held">
                  {x.label}. {x.f?.issue || t.question || t.history[0]?.report?.evidence}
                </p>
              ))}
          <ReviewHistory task={t} />
          {t.history.length > 0 && (
            <section>
              <h2>지금까지 한 일</h2>
              {t.history.map((r) => (
                <Run r={r} key={r.id} />
              ))}
            </section>
          )}
          <section>
            <h2>이 작업에 전달되는 내용</h2>
            <dl className="brief">
              {decisions.map((x) => (
                <React.Fragment key={x.id}>
                  <dt>결정</dt>
                  <dd>
                    {x.answer}
                    <small>{x.source}</small>
                  </dd>
                </React.Fragment>
              ))}
              <dt>완료 조건</dt>
              <dd>{t.accept}</dd>
              <dt>사양</dt>
              <dd>{t.source}</dd>
              <dt>파일</dt>
              <dd>
                {t.files.map((f) => (
                  <code key={f}>{t.module + '/' + f}</code>
                ))}
                {t.context.length > 0 && <small>참고: {t.context.join(', ')}</small>}
              </dd>
            </dl>
            {interactive && (
              <div className="acts">
                <Button onClick={() => open('decide', { ids: [t.id] })}>결정 추가</Button>
                {t.role === 'implementation' && !t.missing?.length && (
                  <Button
                    disabled={busy || reviewing(d, t)}
                    onClick={() => send({ action: 'review', tasks: ids([t]), stamps: stamp([t]) })}
                  >
                    리뷰 받기
                  </Button>
                )}
              </div>
            )}
          </section>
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
