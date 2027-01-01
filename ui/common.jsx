import React, { createContext, useContext, useEffect, useRef } from 'react';
import { X, ChevronDown } from 'lucide-react';

export const Context = createContext(null);
export const useApp = () => useContext(Context);
export const roles = {
  coordinator: '코디네이터',
  analysis: '사양 분석',
  implementation: '설계 및 구현',
  review: '코드 리뷰',
  verification: 'TC 작성',
  summary: '요약',
};
export const labels = { low: '낮음', medium: '보통', high: '높음', xhigh: '매우 높음', max: '최대' };

// The records keep where an answer came from. The person is not asked, so these stand in and stay hidden.
export const ANSWERED = '사용자 답변';
export const REQUESTED = '직접 요청';
export const origin = (v) => (v === ANSWERED || v === REQUESTED ? '' : v);

/** Passages without a number carry an internal key that means nothing to a reader. */
export const numbered = (id) => !/^(U[0-9a-f]{13,14}|FIG-\d+)$/.test(id);
export const wording = (id, quote) => {
  // An id can carry a module name when the document uses one number twice.
  const shown = quote.match(/^\[?([\w-]+)/)?.[1];
  return shown && numbered(id) && (id === shown || (/\d/.test(shown) && id.startsWith(shown + '-')))
    ? quote.slice(quote.indexOf(shown) + shown.length).replace(/^[\s:：|\]]+/, '')
    : quote;
};
const checks = { build: '빌드', sil: 'SIL' };
/** Whether the connected scripts, or the person, confirmed this result. */
const confirmed = (r) =>
  r?.checked
    ? checkedNote(r) === '검증 통과'
    : r?.auto
      ? r.auto.sil === 'passed' && !r.auto.left
      : r?.verification === 'passed';
const verifiedNote = (r) =>
  checkedNote(r) ||
  (confirmed(r)
    ? r.auto
      ? '검증 통과'
      : ''
    : r?.auto?.left && r.auto.sil !== 'failed'
      ? '남은 확인 ' + r.auto.left + '건'
      : '검증 전');
export const steps = {
  tc: 'TC 작성',
  build: '빌드',
  sil: 'SIL',
  plan: 'T32 시나리오',
  t32: 'T32',
};
const needs = {
  failed: (k) => steps[k] + ' 실패',
  error: (k) => steps[k] + ' 확인 필요',
  stopped: () => '검증 멈춤',
  held: () => '검증 멈춤',
  blocked: (k) => (k === 'tc' ? 'TC 확인 필요' : '시나리오 확인 필요'),
  allow: () => '스크립트 확인',
  equip: () => '장비 연결 필요',
};
const results = { passed: '통과', failed: '실패' };
/** What the person confirmed outside Conductor, such as '빌드 통과, SIL 실패'. */
export const checkedWords = (r) =>
  Object.keys(checks)
    .filter((k) => r?.checked?.[k])
    .map((k) => checks[k] + ' ' + results[r.checked[k]])
    .join(', ');

/** The same in a list, where there is room for one thing. */
const checkedNote = (r) =>
  r?.checked?.build === 'passed' && r.checked.sil === 'passed' ? '검증 통과' : checkedWords(r);

export const time = (v) =>
  v
    ? new Date(v).toLocaleTimeString('ko-KR', { hour: '2-digit', minute: '2-digit', hour12: false })
    : '';
export const day = (v) =>
  v ? new Date(v).toLocaleDateString('ko-KR', { month: 'long', day: 'numeric' }) + ' ' + time(v) : '';

export const jobOf = (d, t) => d.jobs?.find((j) => j.task === t.id && j.state === 'queued');
export const current = (d, t) => (jobOf(d, t) ? 'queued' : t.state);
export const canRun = (d, t) =>
  !t.sourceChanged &&
  !['running', 'queued', 'question', 'unreadable', 'missing'].includes(current(d, t));
export const stamp = (tasks) => Object.fromEntries(tasks.map((t) => [t.id, t.stamp]));
export const ids = (tasks) => tasks.map((t) => t.id);
export const filesOf = (t) => [...t.files, ...t.context].map((f) => t.module + '/' + f);
export const repeated = (d, t) => d.tasks.some((x) => x.id !== t.id && x.module === t.module);
export const featureOf = (d, t) => d.features.find((f) => f.id === t.feature)?.title || t.feature;
const featureRow = (d, t) => d.features.find((f) => f.id === t.feature);
/** The coordinator a thread belongs to; '' is the one without a specification of its own. */
export const areaOf = (d, t) => featureRow(d, t)?.area || '';
export const releaseOf = (d, t) => featureRow(d, t)?.release || '';
export const areaName = (d, key) => d.areas.find((a) => a.id === key)?.title || '코디네이터';
export const areaPage = (key) => (key ? '~' + key : '');
/** How the two newest documents of a coordinator compare: counts, and whether they were read. */
export const specOf = (d, key) => d.specs?.[key];
export const threadsOf = (d, key) => d.tasks.filter((t) => areaOf(d, t) === key);
/** A conversation holds what was said there and what happened to its own threads. */
export const heard = (d, m, key) =>
  m.area !== undefined || !m.tasks.length
    ? (m.area || '') === key
    : m.tasks.some((id) => d.tasks.some((t) => t.id === id && areaOf(d, t) === key));
export const areasOf = (d) => [
  ...d.areas.map((a) => a.id),
  ...(!d.areas.length || threadsOf(d, '').length || d.messages?.some((m) => heard(d, m, ''))
    ? ['']
    : []),
];
export const names = (d, keys = []) =>
  keys.map((k) => d.tasks.find((t) => t.id === k)?.module || k).join(', ');
export const allRuns = (d) => [...d.tasks.flatMap((t) => t.history), ...d.reviews];
export const waiting = (d) => d.jobs?.filter((j) => j.state === 'queued') || [];
export const active = (d) => allRuns(d).filter((r) => r.state === 'running');
export const covers = (r, t) =>
  (!r.feature || r.feature === t.feature) &&
  (!r.review_tasks || r.review_tasks.includes(t.id)) &&
  r.files.some((f) => filesOf(t).includes(f));
// Includes a review whose files changed meanwhile: the engine still holds those files until it ends.
export const reviewing = (d, t) => d.reviews.some((r) => r.state === 'running' && covers(r, t));
// Only the newest review of the files as they are now can ask for anything.
export const freshReviews = (d) =>
  d.reviews.filter(
    (r, i, a) =>
      r.current ??
      (!r.stale &&
        a.findIndex(
          (x) => !x.stale && x.feature === r.feature && x.files.join('\n') === r.files.join('\n'),
        ) === i),
  );

export const reviewOf = (d, t) =>
  freshReviews(d).find((r) => covers(r, t)) || d.reviews.find((r) => covers(r, t));

/** A file the person can open in their editor, at the line that is being talked about. */
export function FileLink({ file, line }) {
  const { readLocal, notify, interactive } = useApp();
  const name = file + (line ? ':' + line : '');
  if (!interactive) return <code>{name}</code>;
  const show = async () => {
    try {
      notify({ text: (await readLocal('open', { file, ...(line ? { line } : {}) })).message });
    } catch (e) {
      notify({ text: e.message, error: true });
    }
  };
  return (
    <button className="link file" title="편집기에서 열기" onClick={show}>
      <code>{name}</code>
    </button>
  );
}

const asks = {
  question: [0, '답변 필요'],
  draft: [1, '변경본 확인'],
  failed: [1, '실행 실패'],
  test_failed: [1, '검증 실패'],
  interrupted: [1, '중단됨'],
  blocked: [1, '보류됨'],
  missing: [1, '파일 없음'],
  unreadable: [1, '기록 오류'],
  changed: [2, '다시 확인'],
  verify: [1, '검증'],
  review: [3, '리뷰 실패'],
  finding: [4, '리뷰 지적'],
};
export const faults = ['failed', 'test_failed', 'unreadable', 'review'];

/** Everything that cannot move until the person does something, most blocking first. */
export function turns(d, skipped = []) {
  const list = [];
  const add = (kind, t, extra = {}) => {
    const key = extra.key || t.id + ':' + kind + ':' + (t.history[0]?.id || '');
    if (!list.some((x) => x.key === key))
      list.push({ kind, t, key, rank: asks[kind][0], label: asks[kind][1], ...extra });
  };
  for (const t of d.tasks) {
    const s = current(d, t);
    if (s === 'running' || s === 'queued') continue;
    const next = ['done', 'test_failed'].includes(s) && t.checks?.next;
    if (next?.turn)
      add('verify', t, {
        next,
        label: needs[next.turn](next.kind),
        fault: ['failed', 'error'].includes(next.turn),
        // Mending a finding changes the code, so the board waits until the review is settled.
        rank: next.turn === 'equip' ? 6 : 1,
        key: [t.id, next.turn, next.kind, next.record || next.seal || next.code].join(':'),
      });
    if (s !== 'question' && t.history[0]?.draft?.state === 'available') add('draft', t);
    else if (asks[s] && !(s === 'test_failed' && next)) add(s, t);
    if (s !== 'done') continue;
    for (const r of freshReviews(d).filter((r) => covers(r, t) && r.state !== 'running')) {
      if (!r.report) add('review', t, { r, key: r.id });
      r.report?.findings.forEach((f, index) => {
        const key = r.id + '#' + index;
        if (filesOf(t).includes(f.file) && !skipped.includes(key))
          add('finding', t, {
            r,
            f,
            index,
            key,
            rank: { Critical: 0.5, Major: 4, Minor: 5 }[f.severity],
          });
      });
    }
  }
  return list.sort((a, b) => a.rank - b.rank);
}

// A shared question needs one answer, even though every affected thread waits for it.
export function distinctTurns(list) {
  const seen = new Set();
  return list.filter(({ kind, t, next }) => {
    if (next?.turn === 'allow') {
      const key = next.kind + ':' + next.seal;
      return !seen.has(key) && seen.add(key);
    }
    if (kind !== 'question' || !t.pendingQuestions?.length) return true;
    const key = t.basis.study + ':' + t.pendingQuestions[0];
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

export function Button({ kind = '', className = '', children, ...props }) {
  return (
    <button type="button" className={['btn', kind, className].filter(Boolean).join(' ')} {...props}>
      {children}
    </button>
  );
}
export function Select({ label, children, ...props }) {
  return (
    <span className="select">
      <select aria-label={label} {...props}>
        {children}
      </select>
      <ChevronDown size={14} aria-hidden="true" />
    </span>
  );
}
export const modelName = (v) =>
  !v
    ? '설정 필요'
    : v.model?.startsWith('demo-')
      ? { sol: 'Sol', sonnet: 'Sonnet' }[v.alias] || v.alias
      : v.model;
export function ProfilePicker({ role, value, onChange, base, optional = false }) {
  const { d } = useApp();
  const models = (d.profiles?.models || []).filter(
    (m) => role !== 'coordinator' || m.driver === 'claude',
  );
  const picked = models.find((m) => m.alias === (value.model || base?.alias));
  const efforts = picked?.efforts || [];
  const setModel = (e) => {
    const next = { ...value, model: e.target.value };
    if (!next.model) delete next.model;
    const m = models.find((m) => m.alias === (next.model || base?.alias));
    if (m && !m.efforts.includes(next.effort || base?.effort)) next.effort = m.efforts[0];
    onChange(next);
  };
  const setEffort = (e) => {
    const next = { ...value, effort: e.target.value };
    if (!next.effort) delete next.effort;
    onChange(next);
  };
  return (
    <span className="picker">
      <Select
        label={roles[role] + ' 모델'}
        value={optional ? value.model || '' : picked?.alias || ''}
        onChange={setModel}
      >
        {optional && <option value="">{modelName(base)} (기본)</option>}
        {models.map((m) => (
          <option key={m.alias} value={m.alias}>
            {modelName(m)}
          </option>
        ))}
      </Select>
      <Select
        label={roles[role] + ' 추론 강도'}
        value={optional ? value.effort || '' : value.effort || base?.effort || ''}
        onChange={setEffort}
      >
        {optional && <option value="">{labels[base?.effort] || base?.effort} (기본)</option>}
        {efforts.map((o) => (
          <option key={o} value={o}>
            {labels[o] || o}
          </option>
        ))}
      </Select>
    </span>
  );
}
export function Modal({ title, sub, children, foot, wide = false, warning }) {
  const ref = useRef(null);
  const { close, modalError, busy } = useApp();
  useEffect(() => {
    const el = ref.current,
      prior = document.activeElement;
    el.showModal();
    el.querySelector('[data-focus]')?.focus();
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
      onMouseDown={(e) => e.target === ref.current && !busy && close()}
    >
      <div className="modalFrame">
        <header className="modalHead">
          <div>
            <h2 id="dialog-title">{title}</h2>
            {sub && <p>{sub}</p>}
          </div>
          <button className="icon" aria-label="닫기" onClick={close} disabled={busy}>
            <X size={18} />
          </button>
        </header>
        <div className="modalBody">{children}</div>
        {(warning || modalError) && (
          <p className="problem" role="alert">
            {warning || modalError}
          </p>
        )}
        {foot && <footer className="modalFoot">{foot}</footer>}
      </div>
    </dialog>
  );
}
export function ConfirmButtons({ submit, disabled = false, title = '확인', kind = 'primary' }) {
  const { busy, close } = useApp();
  return (
    <>
      <Button onClick={close} disabled={busy}>
        취소
      </Button>
      <Button kind={kind} disabled={busy || disabled} onClick={submit}>
        {title}
      </Button>
    </>
  );
}

export const groups = ['내 차례', '진행 중', '시작 전', '멈춤', '끝남'];
/** Where a thread stands, in the words every screen uses. */
export function standing(d, t, mine) {
  const s = current(d, t),
    own = mine.filter((x) => x.t.id === t.id);
  const checking = ['done', 'test_failed'].includes(s) && t.checks?.next;
  const moving = checking && (checking.busy || checking.do);
  const group = own.length
    ? 0
    : moving
      ? 1
      : s === 'running' || s === 'queued' || (s === 'done' && reviewing(d, t))
        ? 1
        : s === 'done'
          ? 4
          : s === 'stopped'
            ? 3
            : 2;
  const note = own.length
    ? own[0].kind === 'finding'
      ? '지적 ' + own.length + '건'
      : own[0].label
    : s === 'queued' || (moving && checking.do)
      ? '차례 기다림'
      : moving
        ? steps[checking.kind] + ' 중'
        : group === 1 && s === 'done'
          ? '리뷰 중'
          : group === 4 && t.role === 'implementation'
            ? verifiedNote(t.history[0])
            : '';
  const past = group === 4 && !!d.release && releaseOf(d, t) !== d.release;
  const fault = own.length > 0 && (own[0].fault || faults.includes(own[0].kind));
  const unsure = group === 4 && t.role === 'implementation' && !confirmed(t.history[0]);
  return { t, group, note, past, fault, unsure };
}
export const withModel = (v) => modelName(v) + (v ? ' ' + (labels[v.effort] || v.effort) : '');
