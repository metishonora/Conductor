import React, { useEffect, useRef, useState } from 'react';
import { ArrowUp } from 'lucide-react';
import { useApp, Button, names, featureOf, allRuns, waiting, ids, canRun } from './common.jsx';
import { Turn } from './turn.jsx';

const outcome = (r) => {
  if (r.role === 'review')
    return r.state === 'done'
      ? r.report?.findings.length
        ? '리뷰에서 지적 ' + r.report.findings.length + '건이 나왔어요.'
        : '리뷰를 통과했어요.'
      : '리뷰를 끝내지 못했어요.';
  if (r.state === 'done')
    return r.verification === 'failed' ? '작업을 마쳤지만 검증이 실패했어요.' : '작업을 마쳤어요.';
  return (
    { stopped: '작업을 멈췄어요.', blocked: '진행하지 못하고 멈췄어요.', running: '실행하고 있어요.' }[
      r.state
    ] || '실행하지 못했어요.'
  );
};
function Proposal({ m }) {
  const { d, go, open, send, run, busy } = useApp();
  const p = m.proposal;
  const asked = d.messages.find((u) => u.id === m.parent)?.text;
  if (p.action === 'plan') {
    const done =
      m.resolution?.state === 'registered'
        ? d.tasks.filter((t) => m.resolution.tasks.includes(t.id))
        : null;
    const startable = done?.filter((t) => t.state === 'ready' && canRun(d, t)) || [];
    if (m.resolution && !done) return <p className="quiet">버린 제안이에요.</p>;
    return (
      <div className="proposal">
        {done?.length > 0 && <b>{featureOf(d, done[0])}</b>}
        <ul>
          {(done ?? p.plan.tasks).map((t, i) => (
            <li key={t.id ?? i}>
              {done ? (
                <button className="link" onClick={() => go(t.id)}>
                  {t.module}
                </button>
              ) : (
                <b>{t.module}</b>
              )}{' '}
              {t.goal}
              {t.question && (!done || t.state === 'question') && (
                <span className="quiet"> 확인할 것: {t.question}</span>
              )}
              {done && startable.length > 0 && !startable.includes(t) && (
                <span className="quiet"> · 이번 실행 제외</span>
              )}
            </li>
          ))}
        </ul>
        {done ? (
          startable.length > 0 ? (
            <div className="acts">
              <Button kind="primary" disabled={busy} onClick={() => run(startable)}>
                {startable.length}개 실행
              </Button>
            </div>
          ) : (
            <p className="quiet">왼쪽 목록에 추가했어요.</p>
          )
        ) : (
          <div className="acts">
            <Button
              kind="primary"
              disabled={busy}
              onClick={() =>
                send({
                  action: 'plan',
                  proposal: m.id,
                  confirmed: true,
                  plan: { title: p.plan.title, tasks: p.plan.tasks },
                })
              }
            >
              {p.plan.tasks.length}개 작업 추가
            </Button>
            <Button onClick={() => open('plan', { message: m })}>고치기</Button>
            <Button
              kind="text"
              onClick={() =>
                send({ action: 'discardPlan', proposal: m.id, confirmed: true }, { silent: true })
              }
            >
              버리기
            </Button>
          </div>
        )}
      </div>
    );
  }
  const targets = d.tasks.filter((t) => p.tasks.includes(t.id));
  const used = d.messages.some(
    (x) => x.time > m.time && x.command && ids(targets).every((k) => x.tasks.includes(k)),
  );
  if (used) return null;
  return (
    <div className="acts">
      <Button
        kind="primary"
        disabled={busy || (p.action === 'run' && !targets.every((t) => canRun(d, t)))}
        onClick={() =>
          p.action === 'review'
            ? send({
                action: 'review',
                tasks: p.tasks,
                stamps: Object.fromEntries(targets.map((t) => [t.id, t.stamp])),
              })
            : run(targets, { instruction: asked })
        }
      >
        {names(d, p.tasks)} {p.action === 'review' ? '리뷰' : '실행'}
      </Button>
    </div>
  );
}
function Message({ m, previous }) {
  const { d, go, send } = useApp();
  if (m.role === 'system') {
    if (previous?.command) return null; // The command itself already says what was started.
    const r = m.run && allRuns(d).find((x) => x.id === m.run);
    if (!r) {
      // Registration already shows inside the proposal; record numbers mean nothing to the reader.
      if (/등록했어요/.test(m.text)) return null;
      return <p className="event">{m.text.replace(/^[DFTRW]\d+ (· )?/, '')}</p>;
    }
    const t = r.task || d.tasks.find((x) => r.files?.some((f) => f.startsWith(x.module + '/')))?.id;
    return (
      <p className="event">
        <button className="link" onClick={() => t && go(t)}>
          {r.module}
        </button>{' '}
        {outcome(r)}
      </p>
    );
  }
  if (m.role === 'user' && m.command && (m.text === '선택한 작업 실행' || /^R\d+의 지적/.test(m.text)))
    return (
      <p className="event">
        {names(d, m.tasks)}{' '}
        {m.text === '선택한 작업 실행' ? '실행을 시작했어요.' : '리뷰 지적을 고치도록 맡겼어요.'}
      </p>
    );
  if (m.role === 'user')
    return (
      <div className="mine">
        {m.command && <span className="to">{names(d, m.tasks)}에 지시</span>}
        <p>{m.text}</p>
      </div>
    );
  return (
    <div className="theirs">
      {m.state === 'queued' || m.state === 'running' ? (
        <p className="quiet">
          답변을 쓰고 있어요.{' '}
          <button className="link" onClick={() => send({ action: 'stop', run: m.id }, { silent: true })}>
            멈추기
          </button>
        </p>
      ) : (
        <p className={m.state === 'failed' ? 'bad' : ''}>
          {m.resolution?.state === 'registered' ? '등록한 작업' : m.text}
        </p>
      )}
      {m.proposal && <Proposal m={m} />}
    </div>
  );
}
function NextTurn() {
  const { mine } = useApp();
  const [at, move] = useState(0);
  if (!mine.length) return null;
  const turn = mine[at % mine.length];
  return (
    <Turn
      key={turn.key}
      turn={turn}
      showName
      more={
        mine.length > 1 && (
          <button className="link later" onClick={() => move((at + 1) % mine.length)}>
            다음 것 보기 (남은 {mine.length - 1}건)
          </button>
        )
      }
    />
  );
}
export function Composer({
  value,
  onChange,
  onSend,
  placeholder,
  label,
  action,
  disabled,
  focusKey,
  children,
}) {
  const ref = useRef(null);
  useEffect(() => {
    const el = ref.current;
    el.style.height = 'auto';
    el.style.height = Math.min(180, el.scrollHeight) + 'px';
  }, [value]);
  useEffect(() => {
    if (matchMedia('(hover: hover)').matches) ref.current.focus({ preventScroll: true });
  }, [focusKey]);
  return (
    <div className="composer">
      <textarea
        ref={ref}
        rows={1}
        aria-label={label}
        placeholder={placeholder}
        maxLength={3000}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing && e.keyCode !== 229) {
            e.preventDefault();
            if (!disabled) onSend();
          }
        }}
      />
      {action || (
        <button className="send" aria-label="보내기" disabled={disabled} onClick={onSend}>
          <ArrowUp size={18} />
        </button>
      )}
      {children}
    </div>
  );
}
export function Coordinator() {
  const { d, draft, setDraft, send, busy, online, interactive, mine, go } = useApp();
  const scroll = useRef(null);
  const messages = d.messages || [];
  const last = messages.at(-1);
  useEffect(() => {
    scroll.current.scrollTop = scroll.current.scrollHeight;
  }, [last?.id, last?.state, last?.text]);
  const say = async () => {
    const text = draft.trim();
    if (!text || busy) return;
    if (await send({ action: 'chat', text, tasks: [] }, { silent: true }))
      setDraft((v) => (v.trim() === text ? '' : v));
  };
  return (
    <>
      <div className="scroll" ref={scroll}>
        <div className="column">
          {!messages.length && (
            <div className="opening">
              <h1>
                {d.tasks.length
                  ? mine.length
                    ? '확인할 일이 ' + mine.length + '건 있어요.'
                    : '지금 확인할 일이 없어요.'
                  : '무엇을 만들까요?'}
              </h1>
              {!interactive &&
                mine.map((x) => (
                  <p className="event" key={x.key}>
                    <button className="link" onClick={() => go(x.t.id)}>
                      {x.t.module}
                    </button>{' '}
                    {x.label}. {x.f?.issue || (x.kind === 'question' && x.t.question)}
                  </p>
                ))}
              {interactive && (
                <p>
                  예를 들어 “SignalRx와 LightCtrl 타임아웃 점검해줘”라고 말하면 모듈별 작업으로 나눠요.
                </p>
              )}
            </div>
          )}
          {messages.map((m, i) => (
            <Message key={m.id} m={m} previous={messages[i - 1]} />
          ))}
        </div>
      </div>
      <div className="dock">
        <div className="column">
          {d.paused && interactive && waiting(d).length > 0 && (
            <p className="held">
              지난번에 남은 작업 {waiting(d).length}개가 기다리고 있어요.
              <Button onClick={() => send({ action: 'resumeQueue' })}>이어서 진행</Button>
            </p>
          )}
          {interactive && <NextTurn />}
          {interactive && (
            <Composer
              value={draft}
              onChange={setDraft}
              onSend={say}
              label="코디네이터에게 보낼 메시지"
              placeholder="코디네이터에게 말하기"
              disabled={!online || busy || !draft.trim()}
            />
          )}
        </div>
      </div>
    </>
  );
}
