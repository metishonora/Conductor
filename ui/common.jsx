import React, { createContext, useContext, useEffect, useRef } from 'react';
import {
  CircleCheck,
  CircleHelp,
  TriangleAlert,
  CircleAlert,
  CirclePause,
  Clock3,
  RotateCcw,
  LoaderCircle,
  CircleDashed,
  X,
  ChevronDown,
  Layers3,
  Square,
  Ban,
} from 'lucide-react';

export const Context = createContext(null);
export const useApp = () => useContext(Context);
export const roles = {
  coordinator: '코디네이터',
  analysis: '사양 분석',
  implementation: '설계 및 구현',
  review: '독립 코드 리뷰',
  summary: '요약',
};
export const drivers = {
  codex: 'Codex',
  claude: 'Claude Code',
  antigravity: 'Antigravity',
  manual: '직접 수정',
};
export const labels = { low: '낮음', medium: '보통', high: '높음', xhigh: '매우 높음', max: '최대' };
export const states = {
  ready: ['실행 가능', 'neutral', CircleDashed],
  missing: ['파일 없음', 'amber', CircleAlert],
  question: ['답변 필요', 'amber', CircleHelp],
  running: ['실행 중', 'blue', LoaderCircle],
  queued: ['대기 중', 'neutral', Clock3],
  done: ['완료', 'green', CircleCheck],
  blocked: ['보류', 'amber', CirclePause],
  changed: ['재검토', 'violet', RotateCcw],
  failed: ['실행 실패', 'red', CircleAlert],
  test_failed: ['검증 실패', 'red', TriangleAlert],
  interrupted: ['중단됨', 'red', CirclePause],
  stopped: ['중지됨', 'neutral', CirclePause],
  cancelled: ['취소됨', 'neutral', Ban],
  unreadable: ['기록 오류', 'red', CircleAlert],
};
export const time = (value) =>
  value
    ? new Date(value).toLocaleTimeString('ko-KR', { hour: '2-digit', minute: '2-digit', hour12: false })
    : '';
export const date = (value) =>
  value
    ? new Date(value).toLocaleDateString('ko-KR', { month: 'numeric', day: 'numeric' }) +
      ' ' +
      time(value)
    : '';
export const jobOf = (d, t) => d.jobs?.find((j) => j.task === t.id && j.state === 'queued');
export const current = (d, t) => (jobOf(d, t) ? 'queued' : t.state);
export const canRun = (d, t) =>
  !['running', 'queued', 'question', 'unreadable', 'missing'].includes(current(d, t));
export const stamp = (tasks) => Object.fromEntries(tasks.map((t) => [t.id, t.stamp]));
export const ids = (tasks) => tasks.map((t) => t.id);
export const duplicateModule = (d, t) => d.tasks.some((x) => x.id !== t.id && x.module === t.module);
export const taskName = (d, t) =>
  duplicateModule(d, t) ? t.module + ' · ' + t.feature + ' / ' + t.id : t.module;
export const taskNames = (d, keys = []) =>
  keys
    .map((k) => {
      const t = d.tasks.find((t) => t.id === k);
      return t ? taskName(d, t) : k;
    })
    .join(', ');
export const coversTask = (r, t) =>
  (!r.feature || r.feature === t.feature) &&
  (!r.review_tasks || r.review_tasks.includes(t.id)) &&
  r.files.some((f) => filesOf(t).includes(f));
export const filesOf = (t) => [...t.files, ...t.context].map((f) => t.module + '/' + f);
export const workerRuns = (d) =>
  [...d.tasks.flatMap((t) => t.history), ...d.reviews].sort(
    (a, b) => b.started.localeCompare(a.started) || Number(b.id.slice(1)) - Number(a.id.slice(1)),
  );
export const active = (d) => workerRuns(d).filter((r) => r.state === 'running');
export const waiting = (d) => d.jobs?.filter((j) => j.state === 'queued') || [];
export const currentReviews = (d) =>
  d.reviews.filter(
    (r, i, a) =>
      !r.stale &&
      a.findIndex(
        (x) => !x.stale && x.feature === r.feature && x.files.join('\n') === r.files.join('\n'),
      ) === i,
  );
export const profileName = (v) =>
  !v
    ? '설정 필요'
    : v.driver === 'manual'
      ? '직접 수정'
      : v.model?.startsWith('demo-')
        ? { sol: 'Sol', sonnet: 'Sonnet' }[v.alias] || v.alias
        : v.model;
export const settingName = (v) =>
  !v
    ? '설정 필요'
    : profileName(v) + (v.driver === 'manual' ? '' : ' · ' + (labels[v.effort] || v.effort));
export function Logo({ compact = false }) {
  return (
    <span className={'logo ' + (compact ? 'small' : '')} aria-hidden="true">
      <svg viewBox="0 0 36 36" fill="none">
        <path d="M4 14.4 16.7 7a3 3 0 0 1 3.1 0l11.5 6.7v7.6L18.2 13.8 4 22Z" fill="currentColor" />
        <path d="m4 14.4 6.5 3.8v7.4L4 21.9Z" fill="currentColor" opacity=".7" />
        <path d="m12.7 19.5 5.4-3.1 13.2 7.5-5.5 3.2Z" fill="currentColor" opacity=".88" />
        <path d="m4 24.4 6.5-3.8 13.1 7.7-4 2.3a3 3 0 0 1-3 0Z" fill="currentColor" opacity=".62" />
      </svg>
    </span>
  );
}
export function Status({ state, children }) {
  const [title, tone, Icon] = states[state] || states.ready;
  return (
    <span className={'badge ' + tone}>
      <Icon size={13} className={state === 'running' ? 'spin' : ''} />
      {children || title}
    </span>
  );
}
export function Button({ icon: Icon, children, kind = '', className = '', ...props }) {
  return (
    <button type="button" className={['btn', kind, className].filter(Boolean).join(' ')} {...props}>
      {Icon && <Icon size={15} aria-hidden="true" />}
      {children}
    </button>
  );
}
export function IconButton({ title, icon: Icon, children, className = '', ...props }) {
  return (
    <button type="button" className={'iconBtn ' + className} title={title} aria-label={title} {...props}>
      {Icon ? <Icon size={17} /> : children}
    </button>
  );
}
export function Action({ t, small = false }) {
  const { d, open, send, interactive } = useApp(),
    state = current(d, t),
    run = t.history[0];
  if (!interactive)
    return (
      <Button kind="quiet" onClick={() => open('task', { id: t.id })}>
        상세 보기
      </Button>
    );
  if (state === 'queued')
    return (
      <Button kind="quiet" onClick={() => send({ action: 'cancel', job: jobOf(d, t).id })}>
        대기 취소
      </Button>
    );
  if (state === 'running')
    return (
      <Button
        kind="dangerText"
        icon={Square}
        disabled={d.stopping?.includes(run.id)}
        onClick={() => open('stop', { run })}
      >
        {d.stopping?.includes(run.id) ? '중지 중' : '중지'}
      </Button>
    );
  if (state === 'missing')
    return (
      <Button kind="quiet" onClick={() => open('task', { id: t.id })}>
        파일 확인
      </Button>
    );
  if (run?.draft?.state === 'available' && state !== 'question')
    return (
      <Button
        kind={small ? 'quiet' : 'outline'}
        onClick={() => open('draft', { run: run.id, id: t.id })}
      >
        변경본 비교
      </Button>
    );
  if (state === 'question')
    return (
      <Button kind={small ? 'quiet' : 'outline'} onClick={() => open('decide', { ids: [t.id] })}>
        답변 등록
      </Button>
    );
  if (state === 'changed' || state === 'unreadable')
    return (
      <Button kind="quiet" onClick={() => open('task', { id: t.id })}>
        변경 확인
      </Button>
    );
  return (
    <Button kind={small ? 'quiet' : 'outline'} onClick={() => open('run', { ids: [t.id] })}>
      {{
        ready: '실행',
        stopped: '이어서 실행',
        interrupted: '이어서 실행',
        done: '다시 실행',
        blocked: '이어서 실행',
      }[state] || '재시도'}
    </Button>
  );
}
export function Select({ label, children, className = '', ...props }) {
  return (
    <span className={'select ' + className}>
      <select aria-label={label} {...props}>
        {children}
      </select>
      <ChevronDown size={14} />
    </span>
  );
}
export function ProfilePicker({
  role,
  value,
  onChange,
  compact = false,
  multiple = false,
  defaults,
  oneShot = true,
}) {
  const { d } = useApp();
  const profiles = d.profiles || {};
  const base = defaults || profiles.roles?.[role];
  const models = (profiles.models || []).filter((m) => role !== 'coordinator' || m.driver === 'claude');
  const selected = models.find((m) => m.alias === (value.model || (!multiple ? base?.alias : null)));
  const efforts = selected?.efforts || [...new Set(models.flatMap((m) => m.efforts))];
  const modelValue = oneShot ? value.model || '' : value.model || base?.alias || '';
  const effortValue = oneShot ? value.effort || '' : value.effort || base?.effort || '';
  const changeModel = (e) => {
    const next = { ...value },
      alias = e.target.value;
    if (alias) next.model = alias;
    else delete next.model;
    const m = models.find((m) => m.alias === alias);
    if (m && !m.efforts.includes(next.effort || base?.effort)) next.effort = m.efforts[0];
    onChange(next);
  };
  const changeEffort = (e) => {
    const next = { ...value };
    if (e.target.value) next.effort = e.target.value;
    else delete next.effort;
    onChange(next);
  };
  return (
    <div className={'picker' + (compact ? ' compact' : '')}>
      <Select
        label={roles[role] + ' 모델'}
        value={modelValue}
        onChange={changeModel}
        disabled={!models.length}
      >
        {oneShot && (
          <option value="">
            {multiple ? '기본 모델' : profileName(base) + (compact ? '' : ' (기본)')}
          </option>
        )}
        {models.map((m) => (
          <option key={m.alias} value={m.alias}>
            {profileName(m) + (compact ? '' : ' · ' + drivers[m.driver])}
          </option>
        ))}
      </Select>
      <Select
        label={roles[role] + ' 추론 강도'}
        value={effortValue}
        onChange={changeEffort}
        disabled={!efforts.length}
      >
        {oneShot && (
          <option value="">
            {multiple
              ? '기본 강도'
              : (labels[base?.effort] || base?.effort || '기본 강도') + (compact ? '' : ' (기본)')}
          </option>
        )}
        {efforts.map((o) => (
          <option key={o} value={o}>
            {labels[o] || o}
            {compact || !labels[o] ? '' : ' · ' + o}
          </option>
        ))}
      </Select>
    </div>
  );
}
export function Empty({ title, icon: Icon = Layers3, children }) {
  return (
    <div className="empty">
      <Icon size={25} />
      <strong>{title}</strong>
      {children}
    </div>
  );
}
export function Modal({ title, sub, children, foot, wide = false, warning }) {
  const ref = useRef(null),
    { close, modalError, busy } = useApp();
  useEffect(() => {
    const el = ref.current,
      prior = document.activeElement;
    el.showModal();
    const target = el.querySelector('[data-focus]');
    if (target) target.focus();
    return () => {
      el.close();
      prior?.focus?.({ preventScroll: true });
    };
  }, []);
  return (
    <dialog
      ref={ref}
      aria-labelledby="dialog-title"
      className={wide ? 'wide' : ''}
      onCancel={(e) => {
        e.preventDefault();
        if (!busy) close();
      }}
      onClick={(e) => {
        if (e.target === e.currentTarget && !busy) {
          const r = e.target.getBoundingClientRect();
          if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom)
            close();
        }
      }}
    >
      <div className="modalFrame">
        <header className="modalHead">
          <div>
            {sub && <div className="eyebrow">{sub}</div>}
            <h2 id="dialog-title">{title}</h2>
          </div>
          <IconButton title="닫기" icon={X} onClick={close} disabled={busy} />
        </header>
        <div className="modalBody">{children}</div>
        {(warning || modalError) && (
          <div className="errorLine" role="alert">
            <CircleAlert size={16} />
            {warning || modalError}
          </div>
        )}
        {foot && <footer className="modalFoot">{foot}</footer>}
      </div>
    </dialog>
  );
}
export function ConfirmButtons({
  children,
  submit,
  disabled = false,
  title = '확인',
  icon: Icon,
  kind = 'primary',
}) {
  const { busy, close } = useApp();
  return (
    <>
      <Button onClick={close} disabled={busy}>
        취소
      </Button>
      {children}
      <Button kind={kind} icon={busy ? LoaderCircle : Icon} disabled={busy || disabled} onClick={submit}>
        {busy ? '처리 중' : title}
      </Button>
    </>
  );
}
export function Modules({
  data,
  chosen,
  onChange,
  filter = () => true,
  held = [],
  disable = () => false,
}) {
  return (
    <div className="choices">
      {data.tasks.filter(filter).map((t) => {
        const selected = chosen.includes(t.id),
          locked = held.includes(t.id) || disable(t);
        return (
          <label key={t.id} className={locked ? 'locked' : ''}>
            <input
              type="checkbox"
              aria-label={taskName(data, t) + ' 대상'}
              checked={selected}
              disabled={locked}
              onChange={() => onChange(selected ? chosen.filter((x) => x !== t.id) : [...chosen, t.id])}
            />
            <span>
              <b>{taskName(data, t)}</b>
              <small>{t.goal}</small>
            </span>
            <Status state={current(data, t)} />
          </label>
        );
      })}
    </div>
  );
}
