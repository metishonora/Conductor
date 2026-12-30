import React, { useEffect, useRef, useState } from 'react';
import {
  MessageSquareText,
  Activity,
  ArrowUp,
  ChevronDown,
  ChevronRight,
  Layers3,
  FileCode2,
  Square,
  X,
  History,
  Play,
  ArrowUpRight,
} from 'lucide-react';
import {
  useApp,
  ids,
  Status,
  Button,
  IconButton,
  Empty,
  ProfilePicker,
  Logo,
  settingName,
  current,
  taskNames,
  workerRuns,
  active,
  waiting,
  time,
} from './common.jsx';

function ActivityList() {
  const { d, send, open, nav, interactive } = useApp();
  const queue = waiting(d),
    running = active(d);
  const history = [
    ...workerRuns(d).filter((r) => r.state !== 'running'),
    ...(d.jobs || []).filter((j) => j.state !== 'queued'),
  ].sort((a, b) => (b.ended || b.started || b.time).localeCompare(a.ended || a.started || a.time));
  function line(r) {
    const review = r.role === 'review' || r.kind === 'review';
    const s = r.state === 'done' && r.verification === 'failed' ? 'test_failed' : r.state;
    const t = r.task ? taskNames(d, [r.task]) : r.module || r.modules?.join(', ');
    const job = r.id[0] === 'Q';
    const detail = () => (review ? nav('reviews', job ? null : r.id) : open('task', { id: r.task }));
    return (
      <div className="activityItem" key={r.id} data-run={r.id}>
        <div>
          <button className="plain" onClick={detail}>
            <b>{t}</b>
            {review ? ' · 리뷰' : ''}
          </button>
          <Status state={s} />
        </div>
        <div className="row">
          <span className="mono">{r.id}</span>
          <span>{settingName(r.requested)}</span>
          <time>{time(r.started || r.time)}</time>
        </div>
        {r.recovered && (
          <p className="ink amber">{job ? '재시작 후 복구 · ' + r.feature : '중단 후 파일 대조 완료'}</p>
        )}
        {r.instruction && <p>{r.instruction}</p>}
        {r.error && <p className="ink red">{r.error}</p>}
        {s === 'test_failed' && <p className="ink red">{r.report?.evidence}</p>}
        {s === 'done' && (
          <p>
            {review
              ? (r.report?.findings?.length ?? '—') + '건 지적'
              : r.report?.summary +
                ' · ' +
                (r.verification === 'passed' ? '에이전트 보고 통과' : '미검증')}
          </p>
        )}
        {interactive && s === 'queued' && (
          <div className="end">
            <Button onClick={() => send({ action: 'cancel', job: r.id })}>대기 취소</Button>
          </div>
        )}
        {interactive && s === 'running' && (
          <div className="end">
            <Button
              icon={Square}
              kind="dangerText"
              disabled={d.stopping?.includes(r.id)}
              onClick={() => open('stop', { run: r })}
            >
              {d.stopping?.includes(r.id) ? '중지 중' : '중지'}
            </Button>
          </div>
        )}
      </div>
    );
  }
  return (
    <div className="activityScroll">
      {d.paused && (
        <div className="notice amber">
          서버 재시작 후 대기열이 멈춰 있어요.
          <Button onClick={() => send({ action: 'resumeQueue' })}>대기열 재개</Button>
        </div>
      )}
      {running.length > 0 && (
        <>
          <h3>
            실행 중 <span>{running.length} / 2</span>
          </h3>
          {running.map(line)}
        </>
      )}
      {queue.length > 0 && (
        <>
          <h3>
            대기 중 <span>{queue.length}</span>
          </h3>
          {queue.map(line)}
        </>
      )}
      {history.length > 0 && (
        <>
          <h3>이전 실행</h3>
          {history.map(line)}
        </>
      )}
      {!history.length && !running.length && !queue.length && (
        <Empty icon={History} title="실행 기록이 없어요." />
      )}
    </div>
  );
}
function Welcome({ sendChat }) {
  const { d, scope } = useApp();
  const target = scope.length ? d.tasks.filter((t) => scope.includes(t.id)) : d.tasks;
  const bad = target.filter((t) => ['test_failed', 'failed', 'blocked'].includes(current(d, t)));
  const questions = target.filter((t) => t.state === 'question');
  const ready = target.filter((t) => current(d, t) === 'ready');
  const lines = [];
  if (questions.length)
    lines.push(questions.map((t) => t.module).join(', ') + '에 담당자 답변이 필요해요.');
  if (bad.length)
    lines.push(
      bad.map((t) => t.module).join(', ') +
        '의 ' +
        (bad[0].state === 'test_failed' ? '검증 실패' : '실행 결과') +
        '도 확인해 주세요.',
    );
  if (!target.length) lines.push('모듈 이름과 원하는 변경을 말하면 새 작업을 제안할게요.');
  if (!lines.length && ready.length) lines.push(ready.length + '개 작업을 시작할 수 있어요.');
  const suggestions = [
    ['진행 상황 요약', '진행 상황을 짧게 정리해줘.'],
    ...(bad.length ? [['실패 원인 확인', '실패 원인과 필요한 조치를 알려줘.']] : []),
    ...(questions.length ? [['질문 모아보기', '답변이 필요한 질문을 정리해줘.']] : []),
  ];
  return (
    <div className="welcome">
      <div className="sender">
        <Logo compact />
        <strong>코디네이터</strong>
        {d.mode === 'demo' && <span className="simLabel">모의 응답</span>}
      </div>
      <div className="intro">
        <p>{lines.join(' ') || '모듈을 선택해 진행 상황을 묻거나 작업을 요청하세요.'}</p>
        <div className="prompts">
          {suggestions.map(([title, text]) => (
            <button key={title} onClick={() => sendChat(text)}>
              {title}
              <ArrowUpRight size={13} />
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
function Bubble({ m }) {
  const { d, open, send, nav } = useApp();
  if (m.role === 'system') {
    const run = m.run && workerRuns(d).find((r) => r.id === m.run);
    return (
      <div className="event">
        {run ? (
          <button onClick={() => (run.task ? open('task', { id: run.task }) : nav('reviews', run.id))}>
            {m.text}
            <ChevronRight size={13} />
          </button>
        ) : (
          <span>{m.text}</span>
        )}
      </div>
    );
  }
  if (m.role === 'user')
    return (
      <div className="myMessage">
        <span>
          {m.tasks.length ? taskNames(d, m.tasks) : '전체 프로젝트'}
          {m.command ? ' · 작업 지시' : ''}
        </span>
        <p>{m.text}</p>
      </div>
    );
  const p = m.proposal;
  const registered =
    m.resolution?.state === 'registered' ? d.features.find((f) => f.id === m.resolution.feature) : null;
  const instruction = d.messages.find((u) => u.id === m.parent)?.text;
  return (
    <div className="agentMessage">
      <div className="sender">
        <Logo compact />
        <strong>코디네이터</strong>
        <time>{time(m.time)}</time>
      </div>
      <div className="reply">
        {m.state === 'running' || m.state === 'queued' ? (
          <div className="row">
            <span>{m.state === 'queued' ? '답변 대기 중' : '답변 작성 중'}…</span>
            <IconButton
              title="답변 중지"
              icon={Square}
              onClick={() => send({ action: 'stop', run: m.id })}
            />
          </div>
        ) : (
          <p className={m.state === 'failed' ? 'ink red' : ''}>{m.text}</p>
        )}
        {p?.action === 'plan' && (
          <div className="proposal planSummary">
            <b>{registered?.title || p.plan.title}</b>
            {registered ? (
              <div className="registeredTasks">
                {m.resolution.tasks.map((id) => (
                  <button key={id} onClick={() => open('task', { id })}>
                    {id} · {d.tasks.find((t) => t.id === id)?.module}
                    <ChevronRight size={13} />
                  </button>
                ))}
              </div>
            ) : (
              <span>{p.plan.tasks.map((t) => t.module).join(' · ')}</span>
            )}
            {m.resolution ? (
              <small>
                {m.resolution.state === 'registered' ? m.resolution.feature + ' 등록됨' : '버린 제안'}
              </small>
            ) : (
              <div className="toolbar">
                <Button icon={FileCode2} onClick={() => open('plan', { message: m })}>
                  제안 검토
                </Button>
                <Button kind="quiet" onClick={() => open('discardPlan', { message: m })}>
                  버리기
                </Button>
              </div>
            )}
          </div>
        )}
        {p && p.action !== 'plan' && (
          <div className="proposal">
            <b>{taskNames(d, p.tasks)}</b>
            <Button
              icon={p.action === 'review' ? FileCode2 : Play}
              onClick={() => open(p.action, { ids: p.tasks, instruction })}
            >
              {p.action === 'review' ? '리뷰 대상 확인' : '실행 대상 확인'}
            </Button>
          </div>
        )}
      </div>
    </div>
  );
}
function Chat() {
  const { d, scope, setScope, draft, setDraft, send, open, busy, focusKey, online } = useApp();
  const [profile, choose] = useState({});
  const composer = useRef(null),
    scroll = useRef(null),
    near = useRef(true);
  const messages = (d.messages || []).filter(
    (m) => !scope.length || m.tasks.some((id) => scope.includes(id)),
  );
  const last = messages.at(-1);
  useEffect(() => {
    const el = scroll.current;
    if (el && near.current) el.scrollTop = el.scrollHeight;
  }, [last?.state, last?.id, last?.text, scope.join()]);
  useEffect(() => {
    if (focusKey) composer.current?.focus();
  }, [focusKey]);
  const sendChat = async (text) => {
    if (busy || !text.trim()) return;
    near.current = true;
    if (await send({ action: 'chat', text, tasks: scope, profile }, { silent: true })) {
      if (text === draft) setDraft((current) => (current === text ? '' : current));
      choose({});
      composer.current?.focus();
    }
  };
  const keyDown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing && e.keyCode !== 229) {
      e.preventDefault();
      sendChat(draft);
    }
  };
  return (
    <div className="conversation">
      <div
        className="chatScroll"
        ref={scroll}
        onScroll={(e) => {
          const x = e.currentTarget;
          near.current = x.scrollHeight - x.clientHeight - x.scrollTop < 100;
        }}
      >
        {!messages.length ? (
          <Welcome sendChat={sendChat} />
        ) : (
          messages.map((m) => <Bubble key={m.id} m={m} />)
        )}
      </div>
      <div className="composeArea">
        <div className="compose">
          <button className="scope" title="대화 대상 변경" onClick={() => open('scope', { ids: scope })}>
            <Layers3 size={14} />
            <span>{scope.length ? taskNames(d, scope) : '전체 프로젝트'}</span>
            <ChevronDown size={13} />
          </button>
          <textarea
            aria-label="코디네이터 메시지"
            placeholder="질문하거나 작업을 요청하세요"
            ref={composer}
            value={draft}
            rows={3}
            maxLength={3000}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={keyDown}
          />
          <div className="composeTools">
            <ProfilePicker compact role="coordinator" value={profile} onChange={choose} />
            <IconButton
              title="메시지 전송"
              icon={ArrowUp}
              className="send"
              disabled={!online || busy || !draft.trim()}
              onClick={() => sendChat(draft)}
            />
          </div>
        </div>
        <div className="composeHint">
          {d.mode === 'demo' ? '모의 모드 · 실제 모델 호출 없음' : '사내 CLI · 제안 확인 후 작업 실행'}
        </div>
      </div>
    </div>
  );
}
export default function Rail() {
  const { d, rail, setRail, mobile, setMobile, interactive } = useApp();
  const count = active(d).length + waiting(d).length;
  return (
    <aside className={'rail' + (mobile ? ' expanded' : '')} aria-label="코디네이터 및 실행 기록">
      <header>
        {interactive && (
          <button
            className={rail === 'chat' ? 'active' : ''}
            aria-pressed={rail === 'chat'}
            onClick={() => setRail('chat')}
          >
            <MessageSquareText size={16} />
            대화
          </button>
        )}
        <button
          className={rail === 'runs' ? 'active' : ''}
          aria-pressed={rail === 'runs'}
          onClick={() => setRail('runs')}
        >
          <Activity size={16} />
          실행 기록{!!count && <b>{count}</b>}
        </button>
        <IconButton className="railClose" title="패널 닫기" icon={X} onClick={() => setMobile(false)} />
      </header>
      {rail === 'chat' && interactive ? <Chat /> : <ActivityList />}
    </aside>
  );
}
