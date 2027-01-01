import React, { useEffect, useRef, useState } from 'react';
import { ArrowUp } from 'lucide-react';
import {
  useApp,
  Button,
  names,
  featureOf,
  areaOf,
  areaName,
  threadsOf,
  areaPage,
  specOf,
  heard,
  allRuns,
  waiting,
  ids,
  stamp,
  canRun,
  current,
  covers,
} from './common.jsx';
import { Turn } from './turn.jsx';
import { SpecNote } from './board.jsx';
import { word } from './thread.jsx';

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
              {/변경 \d/.test(t.source) && <span className="quiet"> {t.source}</span>}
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
  return <Assign m={m} asked={asked} />;
}
/** The coordinator hands each thread its own words, shown before anything runs. */
function Assign({ m, asked }) {
  const { d, send, run, busy } = useApp();
  const p = m.proposal;
  const [briefs, edit] = useState(p.briefs || {});
  const [editing, setEditing] = useState(false);
  const targets = d.tasks.filter((t) => p.tasks.includes(t.id));
  const used = d.messages.some(
    (x) => x.time > m.time && x.command && ids(targets).every((k) => x.tasks.includes(k)),
  );
  if (used) return null;
  const told = Object.keys(briefs).length > 0;
  const missing = Object.values(briefs).some((v) => !v.trim());
  return (
    <div className="proposal">
      {told && (
        <ul className="branch">
          {targets.map((t) => (
            <li key={t.id}>
              <b>{t.module}</b>
              {editing ? (
                <textarea
                  rows={2}
                  aria-label={t.module + '에 전달할 지시'}
                  maxLength={3000}
                  value={briefs[t.id] || ''}
                  onChange={(e) => edit({ ...briefs, [t.id]: e.target.value })}
                />
              ) : (
                <span>{briefs[t.id] || asked}</span>
              )}
            </li>
          ))}
        </ul>
      )}
      <div className="acts">
        <Button
          kind="primary"
          disabled={busy || missing || (p.action === 'run' && !targets.every((t) => canRun(d, t)))}
          onClick={() =>
            p.action === 'review'
              ? send({ action: 'review', tasks: p.tasks, stamps: stamp(targets) })
              : run(targets, told ? { briefs: fill(targets, briefs, asked) } : { instruction: asked })
          }
        >
          {p.action === 'review'
            ? names(d, p.tasks) +
              (new Set(targets.map((t) => t.module)).size > 1 ? ' 통합 리뷰' : ' 리뷰')
            : targets.length > 1
              ? targets.length + '개 스레드에 맡기기'
              : names(d, p.tasks) + ' 실행'}
        </Button>
        {told && !editing && <Button onClick={() => setEditing(true)}>지시 고치기</Button>}
      </div>
    </div>
  );
}
const fill = (targets, briefs, asked) =>
  Object.fromEntries(targets.map((t) => [t.id, briefs[t.id] || asked]));
/** One order and how each thread is getting on with it. */
function Handed({ m }) {
  const { d, go } = useApp();
  const told = Object.keys(m.briefs || {}).length > 0;
  const fix = /^R\d+의 지적/.test(m.text);
  const plain = m.text === '선택한 작업 실행';
  return (
    <div className="handed">
      <p>
        {told
          ? '코디네이터가 스레드에 맡겼어요.'
          : fix
            ? '리뷰 지적을 고치도록 맡겼어요.'
            : '스레드에 직접 맡겼어요.'}
      </p>
      <ul className="branch">
        {m.tasks.map((id) => {
          const t = d.tasks.find((x) => x.id === id);
          if (!t) return null;
          const r = t.history.filter((x) => x.started >= m.time).at(-1);
          const text = m.briefs?.[id] || (fix ? m.text.split('\n')[1] : plain ? t.goal : m.text);
          return (
            <li key={id} className={!r || r.state === 'running' ? 'live' : ''}>
              <button className="link" onClick={() => go(id)}>
                {t.module}
              </button>
              <span>{text}</span>
              <em>{r ? word(r) : current(d, t) === 'queued' ? '차례 기다림' : '시작 안 함'}</em>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
/** Why there was no answer, and the same request once more. */
function Unanswered({ m, asked }) {
  const { send, busy, online, interactive } = useApp();
  const code = m.text.match(/^코디네이터 요청 실패 · ([A-Z0-9-]+)$/)?.[1];
  const again = () =>
    send(
      {
        action: 'chat',
        text: asked.text,
        tasks: asked.tasks || [],
        ...(asked.area ? { area: asked.area } : {}),
      },
      { silent: true },
    );
  return (
    <>
      <p className="bad">
        {code ? (
          <>
            답을 받지 못했어요. 오류 코드 <code>{code}</code>
          </>
        ) : (
          m.text
        )}
      </p>
      {asked && interactive && (
        <Button disabled={busy || !online} onClick={again}>
          다시 보내기
        </Button>
      )}
    </>
  );
}
function Message({ m, previous, latest }) {
  const { d, go, send } = useApp();
  if (m.role === 'system') {
    if (previous?.command) return null; // The command itself already says what was started.
    const r = m.run && allRuns(d).find((x) => x.id === m.run);
    if (!r) {
      // Registration already shows inside the proposal; record numbers mean nothing to the reader.
      if (/등록했어요/.test(m.text)) return null;
      if (/결정을 기록했어요/.test(m.text))
        return <p className="event">결정을 {names(d, m.tasks)}에 전달했어요.</p>;
      return <p className="event">{m.text.replace(/^[DFTRW]\d+ (· )?/, '')}</p>;
    }
    const id = r.task || d.tasks.find((x) => covers(r, x))?.id;
    const said = r.role !== 'review' && (r.report?.summary || r.error);
    return (
      <div className="report">
        <p>
          <button className="link" onClick={() => id && go(id)}>
            {r.module}
          </button>{' '}
          {outcome(r)}
        </p>
        {said && <p>{said}</p>}
      </div>
    );
  }
  if (m.command) return <Handed m={m} />;
  if (m.role === 'user')
    return (
      <div className="mine">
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
      ) : m.state === 'failed' ? (
        <Unanswered
          m={m}
          asked={latest && previous?.role === 'user' && !previous.command ? previous : null}
        />
      ) : (
        <p>{m.resolution?.state === 'registered' ? '등록한 작업' : m.text}</p>
      )}
      {m.proposal && <Proposal m={m} />}
    </div>
  );
}
function NextTurn({ mine }) {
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
export function Coordinator({ area }) {
  const { d, said, setSaid, send, open, go, busy, online, interactive, inbox: everyone } = useApp();
  const scroll = useRef(null);
  const mine = everyone.filter((x) => areaOf(d, x.t) === area);
  const threads = threadsOf(d, area);
  const name = area ? areaName(d, area) + ' 코디네이터' : '코디네이터';
  const draft = said[area] || '';
  const setDraft = (v) =>
    setSaid((all) => ({ ...all, [area]: typeof v === 'function' ? v(all[area] || '') : v }));
  const messages = (d.messages || []).filter((m) => heard(d, m, area));
  const last = messages.at(-1);
  useEffect(() => {
    scroll.current.scrollTop = scroll.current.scrollHeight;
  }, [last?.id, last?.state, last?.text]);
  const say = async () => {
    const text = draft.trim();
    if (!text || busy) return;
    if (await send({ action: 'chat', text, tasks: [], ...(area ? { area } : {}) }, { silent: true }))
      setDraft((v) => (v.trim() === text ? '' : v));
  };
  return (
    <>
      <div className="scroll" ref={scroll}>
        <div className="column">
          {area && (
            <p className="crumb">
              {(areaName(d, area) + ' ' + d.release).trim()} 사양을 맡고 있어요.{' '}
              {interactive && (
                <button className="link" onClick={() => open('area', { area })}>
                  고치기
                </button>
              )}{' '}
              {interactive && specOf(d, area) && (
                <button className="link" onClick={() => go(areaPage(area) + '/changes')}>
                  <SpecNote area={area} />
                </button>
              )}
            </p>
          )}
          {!messages.length && (
            <div className="opening">
              <h1>
                {threads.length
                  ? mine.length
                    ? '확인할 일이 ' + mine.length + '건 있어요.'
                    : '지금 확인할 일이 없어요.'
                  : area
                    ? areaName(d, area) + '에서 무엇을 할까요?'
                    : '무엇을 만들까요?'}
              </h1>
              {interactive && (
                <p>
                  {threads.length
                    ? '예를 들어 “' +
                      threads[0].module +
                      ' 타임아웃 점검 작업 추가해줘”라고 말하면 스레드로 나눠요.'
                    : '바꿀 모듈과 내용을 말하면 스레드로 나눠요.'}
                </p>
              )}
            </div>
          )}
          {messages.map((m, i) => (
            <Message key={m.id} m={m} previous={messages[i - 1]} latest={m === last} />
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
          {interactive && <NextTurn mine={mine} />}
          {interactive && (
            <Composer
              value={draft}
              onChange={setDraft}
              onSend={say}
              label={name + '에게 보낼 메시지'}
              placeholder={name + '에게 말하기'}
              disabled={!online || busy || !draft.trim()}
            />
          )}
        </div>
      </div>
    </>
  );
}
