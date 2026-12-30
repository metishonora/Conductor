import React, { useEffect, useState } from 'react';
import {
  Play,
  List,
  Grid2X2,
  ChevronRight,
  ChevronDown,
  X,
  Plus,
  SquarePen,
  SlidersHorizontal,
  Layers3,
  FileCode2,
  CircleCheck,
  RotateCw,
  History,
  NotebookText,
  Bot,
} from 'lucide-react';
import {
  useApp,
  current,
  active,
  waiting,
  canRun,
  currentReviews,
  states,
  settingName,
  roles,
  drivers,
  time,
  date,
  jobOf,
  ids,
  taskNames,
  taskName,
  duplicateModule,
  coversTask,
  filesOf,
  Status,
  Action,
  Button,
  IconButton,
  Select,
  ProfilePicker,
  Empty,
} from './common.jsx';

function attention(d) {
  const rows = [];
  for (const t of d.tasks) {
    const s = current(d, t),
      last = t.history[0],
      r = last?.report || {};
    if (
      [
        'question',
        'missing',
        'failed',
        'interrupted',
        'unreadable',
        'test_failed',
        'changed',
        'blocked',
        'stopped',
      ].includes(s)
    ) {
      const priority = {
        question: 0,
        missing: 1,
        failed: 1,
        unreadable: 1,
        test_failed: 1,
        changed: 2,
        interrupted: 3,
        blocked: 3,
        stopped: 4,
      }[s];
      const [status, tone, icon] = states[s];
      const title = {
        question: t.question,
        missing: 'work/' + t.missing?.[0] + ' 파일을 준비하세요.',
        failed: last?.error || '실행 환경을 확인하세요.',
        unreadable: '결과 기록을 읽을 수 없어요.',
        test_failed: r.evidence || '검증 결과를 확인하세요.',
        changed: t.decisionChanged ? '결정이 바뀌어 다시 확인해야 해요.' : '작업 파일이 변경됐어요.',
        interrupted: '중단된 작업이 있어요.',
        blocked: r.remaining,
        stopped: '중지한 작업을 이어서 실행할 수 있어요.',
      }[s];
      rows.push({ t, priority, status, tone, icon, title, id: t.id, scope: taskName(d, t) });
    }
  }
  for (const r of currentReviews(d)) {
    if (r.state === 'running') continue;
    const findings = r.report?.findings;
    if (findings?.length === 0) continue;
    const failed = !findings;
    const groups = ['Critical', 'Major', 'Minor']
      .map((level) => [level, findings?.filter((f) => f.severity === level).length])
      .filter((x) => x[1])
      .map(([level, n]) => level + ' ' + n + '건');
    rows.push({
      r,
      priority: failed ? 1 : 5,
      status: failed ? '리뷰 확인' : '코드 리뷰',
      tone: failed ? 'red' : 'violet',
      icon: FileCode2,
      title: failed ? r.error || '리뷰를 완료하지 못했어요.' : groups.join(' · '),
      id: r.id,
      scope: r.module,
    });
  }
  return rows.sort((a, b) => a.priority - b.priority);
}
function Attention() {
  const { d, open, nav } = useApp();
  const [more, expand] = useState(false);
  const rows = attention(d);
  return (
    <section className="attention">
      <div className="sectionBar">
        <h2>
          확인 필요 <span className="count">{rows.length}</span>
        </h2>
        {rows.length > 3 && (
          <Button kind="quiet" onClick={() => expand(!more)}>
            {more ? '접기' : '전체 보기'}
            <ChevronDown size={14} />
          </Button>
        )}
      </div>
      <div className="surface alerts">
        {!rows.length && (
          <div className="allClear">
            <CircleCheck size={18} />
            지금 확인할 항목이 없어요.
          </div>
        )}
        {rows
          .slice(0, more ? undefined : 3)
          .map(({ id, t, r, status, tone, title, scope, icon: Icon }) => (
            <div className="alertRow" key={id}>
              <span className={'alertIcon ' + tone}>
                <Icon size={19} />
              </span>
              <button
                className="plain alertCopy"
                onClick={() => (t ? open('task', { id }) : nav('reviews', id))}
              >
                <span className="alertTitle">
                  <b className={'ink ' + tone}>{status}</b>
                  <i />
                  <strong>{scope}</strong>
                </span>
                <span className="alertBody">{title}</span>
              </button>
              {r ? <Button onClick={() => nav('reviews', id)}>리뷰 보기</Button> : <Action t={t} />}
            </div>
          ))}
      </div>
    </section>
  );
}
function StageTable({ t }) {
  const { d, open, nav } = useApp();
  const review = currentReviews(d).find((r) => coversTask(r, t));
  return d.stages.map((s, i) => {
    const rev = i === 5 && review && t.stage !== 6 ? review : null;
    const state = t.stage === i + 1 ? current(d, t) : rev?.state;
    if (!state)
      return (
        <td className="stage" key={s}>
          <span aria-label={s + ' 기록 없음'}>–</span>
        </td>
      );
    const [label, tone, Icon] = states[state] || states.ready;
    return (
      <td className="stage" key={s}>
        <button
          className={'stageBtn ' + tone}
          title={t.module + ' ' + s + ' ' + label}
          aria-label={t.module + ' ' + s + ' ' + label}
          onClick={() => (rev ? nav('reviews', rev.id) : open('task', { id: t.id }))}
        >
          <Icon size={16} />
        </button>
      </td>
    );
  });
}
function ModuleTable() {
  const { d, open, selected, setSelected, interactive, nav, registration, setRegistration, modal } =
    useApp();
  const [matrix, view] = useState(false);
  const [filter, choose] = useState('all');
  useEffect(() => {
    if (!registration || modal) return;
    if (filter !== 'all') {
      choose('all');
      return;
    }
    const target = document.getElementById('task-' + registration);
    if (!target) return;
    const frame = requestAnimationFrame(() => {
      target.scrollIntoView({ block: 'center', inline: 'nearest' });
      target.querySelector('.moduleName')?.focus({ preventScroll: true });
      setRegistration(null);
    });
    return () => cancelAnimationFrame(frame);
  }, [registration, filter, modal, d.tasks, setRegistration]);
  const tasks = d.tasks.filter(
    (t) =>
      filter === 'all' ||
      (filter === 'ready' && current(d, t) === 'ready') ||
      (filter === 'active' && ['running', 'queued'].includes(current(d, t))) ||
      (filter === 'help' && attention(d).some((row) => row.t === t)),
  );
  const possible = tasks.filter((t) => canRun(d, t));
  const all = possible.length > 0 && possible.every((t) => selected.includes(t.id));
  const toggle = (key) =>
    setSelected(selected.includes(key) ? selected.filter((k) => k !== key) : [...selected, key]);
  const chooseAll = () =>
    setSelected(
      all
        ? selected.filter((k) => !possible.some((t) => t.id === k))
        : [...new Set([...selected, ...ids(possible)])],
    );
  return (
    <section className="modules">
      <div className="sectionBar">
        <h2>
          모듈별 진행 <span className="count">{d.tasks.length}</span>
        </h2>
        <div className="toolbar">
          <Select
            label="작업 필터"
            value={filter}
            onChange={(e) => choose(e.target.value)}
            className="filter"
          >
            <option value="all">전체 상태</option>
            <option value="ready">실행 가능</option>
            <option value="active">실행 및 대기</option>
            <option value="help">확인 필요</option>
          </Select>
          <div className="switch" role="group" aria-label="모듈 보기">
            <IconButton
              icon={List}
              title="목록 보기"
              aria-pressed={!matrix}
              onClick={() => view(false)}
            />
            <IconButton
              icon={Grid2X2}
              title="단계 표 보기"
              aria-pressed={matrix}
              onClick={() => view(true)}
            />
          </div>
        </div>
      </div>
      {selected.length > 0 && (
        <div className="selectedBar">
          <span>{selected.length}개 선택</span>
          <span className="selectedNames">{taskNames(d, selected)}</span>
          <IconButton title="선택 해제" icon={X} onClick={() => setSelected([])} />
          <Button kind="primary" icon={Play} onClick={() => open('run', { ids: selected })}>
            선택 실행
          </Button>
        </div>
      )}
      <div className="surface tableWrap">
        {tasks.length ? (
          <table className={matrix ? 'matrix' : ''}>
            <thead>
              <tr>
                {interactive && (
                  <th className="checkCell">
                    <input
                      aria-label="실행 가능한 작업 전체 선택"
                      type="checkbox"
                      checked={all}
                      onChange={chooseAll}
                      disabled={!possible.length}
                      ref={(el) => {
                        if (el) el.indeterminate = !all && possible.some((t) => selected.includes(t.id));
                      }}
                    />
                  </th>
                )}
                <th className="nameCell">모듈 / 작업</th>
                {matrix ? (
                  d.stages.map((s) => (
                    <th key={s} className="stage">
                      {s}
                    </th>
                  ))
                ) : (
                  <>
                    <th className="stageLabel">단계</th>
                    <th>상태</th>
                    <th className="modelCell">모델 · 강도</th>
                  </>
                )}
                <th className="next">
                  <span className="sr">상세 보기</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {tasks.map((t) => {
                const enabled = canRun(d, t),
                  s = current(d, t),
                  last = t.history[0],
                  now = jobOf(d, t)?.requested || last?.requested || t.profile;
                return (
                  <tr
                    key={t.id}
                    className={selected.includes(t.id) ? 'selected' : ''}
                    data-module={t.module}
                    id={'task-' + t.id}
                    onClick={(e) => {
                      if (!e.target.closest('button,input,label')) open('task', { id: t.id });
                    }}
                  >
                    {interactive && (
                      <td className="checkCell">
                        <input
                          type="checkbox"
                          aria-label={taskName(d, t) + ' 선택'}
                          checked={selected.includes(t.id)}
                          disabled={!enabled}
                          onChange={() => toggle(t.id)}
                        />
                      </td>
                    )}
                    <td className="nameCell">
                      <button className="plain moduleName" onClick={() => open('task', { id: t.id })}>
                        <b>
                          {t.module}
                          {duplicateModule(d, t) && (
                            <small className="taskTag">
                              {t.feature} / {t.id}
                            </small>
                          )}
                        </b>
                        <span>{t.goal}</span>
                      </button>
                    </td>
                    {matrix ? (
                      <StageTable t={t} />
                    ) : (
                      <>
                        <td className="stageLabel">{d.stages[t.stage - 1]}</td>
                        <td>
                          <Status state={s} />
                          {s === 'done' && last?.verification === 'unverified' && (
                            <span className="verifyNote">미검증</span>
                          )}
                          {s === 'running' && (t.decisionChanged || t.edited?.length > 0) && (
                            <span className="verifyNote ink amber">
                              {t.decisionChanged ? '결정 변경' : '파일 변경'}
                            </span>
                          )}
                        </td>
                        <td className="modelCell">
                          <span
                            title={
                              now
                                ? (last ? '최근 요청 · ' : '기본 설정 · ') +
                                  now.model +
                                  ' · ' +
                                  now.effort
                                : undefined
                            }
                          >
                            {now ? settingName(now) : '—'}
                          </span>
                        </td>
                      </>
                    )}
                    <td className="next">
                      <IconButton
                        title={t.module + ' 상세 보기'}
                        icon={ChevronRight}
                        onClick={() => open('task', { id: t.id })}
                      />
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        ) : (
          <Empty title={d.tasks.length ? '이 상태의 작업이 없어요.' : '아직 등록된 작업이 없어요.'}>
            {d.tasks.length ? (
              <Button onClick={() => choose('all')}>전체 보기</Button>
            ) : (
              <span>plan 명령으로 작업을 등록하세요.</span>
            )}
          </Empty>
        )}
      </div>
    </section>
  );
}
export function Overview() {
  const { d, open, interactive, selected, showRail } = useApp();
  const count = active(d).length;
  return (
    <>
      <div className="titleBar">
        <h1>작업 현황</h1>
        {interactive && (
          <div className="toolbar">
            <button className="plain runCounter" onClick={() => showRail('runs')}>
              <span className={'dot ' + (count ? 'active' : '')} />
              실행 <b>{count} / 2</b>
              <i />
              대기 <b>{waiting(d).length}</b>
            </button>
            <Button icon={Plus} className="newTask" onClick={() => open('plan')}>
              새 작업
            </Button>
            <Button
              icon={Play}
              kind="primary"
              disabled={!d.tasks.length}
              onClick={() => open('run', { ids: selected })}
            >
              작업 지시
            </Button>
          </div>
        )}
      </div>
      <Attention />
      <ModuleTable />
    </>
  );
}
function Review({ r }) {
  const { d, open, interactive, send } = useApp();
  const rep = r.report;
  const targets = d.tasks.filter((t) => t.role === 'implementation' && coversTask(r, t));
  return (
    <article className="surface review" id={'review-' + r.id}>
      <div className="reviewHead">
        <div>
          <div className="row">
            <b>{r.id}</b>
            {r.feature && <span>{r.feature}</span>}
            <span>·</span>
            {date(r.started)}
            <span>·</span>
            {r.automatic ? '자동 리뷰' : '수동 리뷰'}
          </div>
          <h2>{r.module}</h2>
        </div>
        <div className="toolbar">
          {r.stale && <span className="badge amber">이전 버전</span>}
          <Status state={r.state} />
        </div>
      </div>
      <div className="reviewMeta">
        <span>{settingName(r.requested)}</span>
        <i />
        <span>독립 세션</span>
        <i />
        <span>{r.files.length}개 파일</span>
      </div>
      {r.error && <div className="notice red">{r.error}</div>}
      {rep && (
        <>
          <p className="reviewSummary">{rep.summary}</p>
          {rep.findings.length === 0 && (
            <div className="notice green">
              <CircleCheck size={17} />이 버전에서 지적 사항을 찾지 못했어요.
            </div>
          )}
          {rep.findings.map((f, index) => {
            const match = targets.filter((t) => filesOf(t).includes(f.file));
            return (
              <div className="finding" key={index}>
                <div className="findingHead">
                  <span
                    className={
                      'badge ' +
                      (f.severity === 'Minor' ? 'neutral' : f.severity === 'Critical' ? 'red' : 'amber')
                    }
                  >
                    {f.severity}
                  </span>
                  <code>
                    {f.file}:{f.line}
                  </code>
                </div>
                <h3>{f.issue}</h3>
                <p>{f.impact}</p>
                <div className="recommend">
                  <b>수정 제안</b>
                  <span>{f.recommendation}</span>
                </div>
                {interactive && !r.stale && match.length > 0 && (
                  <div className="end">
                    <Button
                      icon={SquarePen}
                      onClick={() =>
                        open('run', {
                          ids: ids(match.filter((t) => canRun(d, t)).slice(0, 1)),
                          fix: { id: r.id, index },
                          finding: f,
                          eligible: ids(match),
                        })
                      }
                      disabled={!match.some((t) => canRun(d, t))}
                    >
                      수정 요청
                    </Button>
                  </div>
                )}
              </div>
            );
          })}
          {[...rep.uncertain, ...rep.unverified].length > 0 && (
            <div className="reviewRemarks">
              {rep.uncertain.map((v, i) => (
                <p key={i}>확인 필요 · {v}</p>
              ))}
              {rep.unverified.map((v, i) => (
                <p key={i}>미검증 · {v}</p>
              ))}
            </div>
          )}
        </>
      )}
      <div className="reviewFooter">
        <details>
          <summary>검토 파일과 버전</summary>
          {r.files.map((f) => (
            <code key={f}>{f}</code>
          ))}
          <code>{r.version?.slice(0, 12)}</code>
          <p>
            CLI 보고 · {r.observed?.model || '모델 미확인'} / {r.observed?.effort || '강도 미확인'}
          </p>
        </details>
        {interactive && r.state === 'running' && (
          <Button kind="dangerText" onClick={() => open('stop', { run: r })}>
            중지
          </Button>
        )}
        {interactive && r.state !== 'running' && targets.length > 0 && (
          <Button icon={RotateCw} onClick={() => open('review', { ids: ids(targets), files: r.files })}>
            다시 리뷰
          </Button>
        )}
      </div>
    </article>
  );
}
export function Reviews() {
  const { d, open, interactive, reviewFocus } = useApp();
  const [past, togglePast] = useState(false);
  const latest = currentReviews(d);
  const others = d.reviews.filter((r) => !latest.includes(r));
  useEffect(() => {
    if (!reviewFocus) return;
    if (others.some((r) => r.id === reviewFocus.id)) togglePast(true);
    const handle = requestAnimationFrame(() =>
      document.getElementById('review-' + reviewFocus.id)?.scrollIntoView({ block: 'start' }),
    );
    return () => cancelAnimationFrame(handle);
  }, [reviewFocus]);
  return (
    <>
      <div className="titleBar">
        <h1>코드 리뷰</h1>
        {interactive && (
          <Button
            kind="primary"
            icon={Plus}
            onClick={() => open('review', { ids: [] })}
            disabled={!d.tasks.some((t) => t.role === 'implementation')}
          >
            새 리뷰
          </Button>
        )}
      </div>
      {latest.map((r) => (
        <Review r={r} key={r.id} />
      ))}
      {!latest.length && (
        <Empty
          icon={FileCode2}
          title={others.length ? '현재 파일 버전을 리뷰해 주세요.' : '아직 코드 리뷰가 없어요.'}
        />
      )}
      {others.length > 0 && (
        <>
          <button className="historyToggle" aria-expanded={past} onClick={() => togglePast(!past)}>
            <History size={16} />
            이전 리뷰 {others.length}건<ChevronDown size={15} />
          </button>
          {past && others.map((r) => <Review r={r} key={r.id} />)}
        </>
      )}
    </>
  );
}
export function Decisions() {
  const { d, open, interactive } = useApp();
  return (
    <>
      <div className="titleBar">
        <h1>결정 기록</h1>
        {interactive && (
          <Button
            icon={Plus}
            kind="primary"
            onClick={() => open('decide', { ids: [] })}
            disabled={!d.tasks.length}
          >
            결정 추가
          </Button>
        )}
      </div>
      {!d.decisions.length && <Empty title="확정한 결정이 없어요." icon={NotebookText} />}
      {[...d.decisions].reverse().map((r) => {
        const next = d.decisions.find((x) => x.replaces === r.id);
        return (
          <article key={r.id} className="surface decision">
            <div className="row">
              <b>{r.id}</b>
              <span>{date(r.time)}</span>
              {next ? (
                <span className="badge neutral">{next.id}로 대체됨</span>
              ) : (
                <span className="badge green">적용 중</span>
              )}
              {r.replaces && <span>{r.replaces} 변경</span>}
            </div>
            <h2>{r.answer}</h2>
            <p>{r.source}</p>
            <div className="decisionFoot">
              <div className="tags">
                {r.tasks.map((i) => (
                  <Button key={i} kind="soft" onClick={() => open('task', { id: i })}>
                    {taskNames(d, [i])}
                    <ChevronRight size={13} />
                  </Button>
                ))}
              </div>
              {interactive && !next && (
                <Button icon={SquarePen} onClick={() => open('decide', { ids: r.tasks, replaces: r })}>
                  결정 변경
                </Button>
              )}
            </div>
          </article>
        );
      })}
    </>
  );
}
export function Settings() {
  const { d, send, busy } = useApp();
  const cfg = d.profiles || {};
  const [draft, change] = useState(null);
  const entries = draft?.entries || cfg.saved || {};
  const save = async (reset = false) => {
    const ok = await send({
      action: 'settings',
      version: draft?.version || d.settingsVersion,
      roles: reset ? {} : entries,
    });
    if (ok) change(null);
  };
  return (
    <>
      <div className="titleBar">
        <h1>설정</h1>
      </div>
      <section>
        <div className="sectionBar">
          <h2>역할별 모델과 추론 강도</h2>
        </div>
        <div className="surface profileList">
          {Object.keys(roles).map((role) => {
            const p = cfg.roles?.[role],
              v = entries[role] || { model: p?.alias, effort: p?.effort };
            const model = cfg.models?.find((m) => m.alias === v.model);
            return (
              <div className="profileRow" key={role}>
                <div>
                  <b>{roles[role]}</b>
                  <span>{drivers[model?.driver] || '프로필 미설정'}</span>
                </div>
                <ProfilePicker
                  role={role}
                  oneShot={false}
                  value={v}
                  onChange={(entry) =>
                    change({
                      version: draft?.version || d.settingsVersion,
                      entries: { ...entries, [role]: entry },
                    })
                  }
                />
              </div>
            );
          })}
          <div className="prefsFoot">
            <Button onClick={() => save(true)} disabled={busy || !Object.keys(cfg.saved || {}).length}>
              설정 파일 기본값 복원
            </Button>
            <div className="toolbar">
              {draft && <Button onClick={() => change(null)}>취소</Button>}
              <Button kind="primary" disabled={busy || !draft} onClick={() => save()}>
                변경 저장
              </Button>
            </div>
          </div>
        </div>
        <p className="secondary">
          저장 후 새로 요청하는 작업에 적용돼요. 한 번만 변경한 값과 모듈별 설정이 우선해요.
        </p>
      </section>
      <section>
        <div className="sectionBar">
          <h2>실행 환경</h2>
        </div>
        <div className="surface environment">
          <div>
            <Layers3 size={17} />
            <b>{d.project}</b>
            <span>{d.mode === 'demo' ? '합성 데이터 · 사내 CLI 미사용' : '사내 CLI 모드'}</span>
          </div>
          <div>
            <Bot size={17} />
            <b>Antigravity</b>
            <span>{cfg.antigravity ? '설정 확인 표시됨' : '비활성'}</span>
          </div>
          {cfg.modules?.length > 0 && (
            <div>
              <SlidersHorizontal size={17} />
              <b>모듈별 설정</b>
              <span>{cfg.modules.join(', ')}</span>
            </div>
          )}
        </div>
        <p className="secondary">CLI 경로, 모델 ID와 사내 연결 승인은 로컬 config.toml에서 관리해요.</p>
      </section>
    </>
  );
}
