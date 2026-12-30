import React, { useEffect, useState, useRef } from 'react';
import { Check, Plus, Trash2, ArrowLeft, FileCode2, GitCompareArrows, ChevronRight } from 'lucide-react';
import { Button, Modal, ConfirmButtons, Select, roles, useApp } from './common.jsx';

function useLocal(kind, m) {
  const { readLocal } = useApp();
  const [data, set] = useState(null),
    [error, fail] = useState('');
  useEffect(() => {
    const abort = new AbortController();
    const timer = setTimeout(() => abort.abort(), 12000);
    let active = true;
    const body = kind === 'draft' ? { run: m.run } : { proposal: m.message?.id };
    readLocal(kind, body, abort.signal)
      .then((v) => {
        if (active) set(v);
      })
      .catch((e) => {
        if (active)
          fail(
            e.name === 'AbortError' || e instanceof TypeError
              ? '로컬 서버 연결을 확인하세요.'
              : e.message,
          );
      })
      .finally(() => clearTimeout(timer));
    return () => {
      active = false;
      clearTimeout(timer);
      abort.abort();
    };
  }, [kind, m, readLocal]);
  return [data, error];
}
const blank = () => ({
  module: '',
  goal: '',
  role: 'implementation',
  stage: 5,
  accept: '',
  source: '',
  files: '',
  context: '',
  question: '',
});
const list = (text) =>
  text
    .split(/\r?\n/)
    .map((s) => s.trim())
    .filter(Boolean);
const valid = (t) =>
  t.module.trim() && t.goal.trim() && t.accept.trim() && t.source.trim() && list(t.files).length;
const normalize = (t) => ({
  ...t,
  module: t.module.trim(),
  files: list(t.files),
  context: list(t.context),
});

export function Plan({ m }) {
  const { d, close, send, nav, busy } = useApp();
  const [catalog, error] = useLocal('catalog', m);
  const initial = m.message?.proposal.plan;
  const [title, name] = useState(initial?.title || '');
  const [tasks, update] = useState(() =>
    initial
      ? initial.tasks.map((t) => ({ ...t, files: t.files.join('\n'), context: t.context.join('\n') }))
      : [blank()],
  );
  const [index, select] = useState(0);
  const [warning, warn] = useState('');
  const [expanded, expand] = useState(!!tasks[0].context || !!tasks[0].question);
  const first = useRef();
  const t = tasks[index];
  const scoped = !!m.message?.tasks.length;
  const choices = Object.keys(catalog?.modules || {});
  const folder = t.module.trim();
  const known = choices.includes(folder);
  const files = known ? catalog.modules[folder] : [];
  const selected = list(t.files);
  const absent = [...selected, ...list(t.context)].filter((f) => !files.includes(f));
  const needs = tasks.filter((task) => !valid(task)).length;
  const issues = tasks.map((task) => {
    const paths = catalog?.modules?.[task.module.trim()] || [];
    const missing =
      catalog &&
      !catalog.truncated &&
      task.module.trim() &&
      [...list(task.files), ...list(task.context)].some((f) => !paths.includes(f));
    return [missing ? '파일 없음' : '', task.question.trim() ? '답변 필요' : '']
      .filter(Boolean)
      .join(' · ');
  });
  const set = (values) => {
    warn('');
    update(tasks.map((v, i) => (i === index ? { ...v, ...values } : v)));
  };
  const field = (key) => ({
    value: t[key],
    onChange: (e) => set({ [key]: e.target.value }),
    maxLength: 3000,
  });
  const change = (i) => {
    select(i);
    warn('');
    expand(!!tasks[i]?.context || !!tasks[i]?.question);
    first.current?.closest('.modalBody')?.scrollTo(0, 0);
  };
  const add = () => {
    update([...tasks, blank()]);
    change(tasks.length);
  };
  const remove = () => {
    update(tasks.filter((_, i) => i !== index));
    change(Math.max(0, index - 1));
  };
  const submit = async () => {
    if (!title.trim()) {
      warn('기능 이름을 입력하세요.');
      first.current?.focus();
      return;
    }
    const invalid = tasks.findIndex((task) => !valid(task));
    if (invalid !== -1) {
      change(invalid);
      warn('모듈, 목표, 대상 파일, 완료 조건과 근거를 입력하세요.');
      return;
    }
    if (
      await send(
        {
          action: 'plan',
          proposal: m.message?.id,
          confirmed: true,
          plan: { title: title.trim(), tasks: tasks.map(normalize) },
        },
        { nonce: m.key },
      )
    ) {
      close();
      nav('overview');
    }
  };
  return (
    <Modal
      wide
      title={initial ? '작업 제안 검토' : '새 작업'}
      sub="새 기능으로 등록 · 실행은 별도 요청"
      warning={warning}
      foot={
        <>
          <span className="planCount">{needs ? needs + '개 입력 필요' : tasks.length + '개 작업'}</span>
          <span className="spacer" />
          <ConfirmButtons
            icon={Check}
            disabled={!catalog || busy}
            title={tasks.length + '개 작업 등록'}
            submit={submit}
          />
        </>
      }
    >
      <div className="planForm">
        {error && (
          <p className="notice red" role="alert">
            {error}
          </p>
        )}
        <label className="field">
          <span>기능 이름</span>
          <input
            type="text"
            ref={first}
            value={title}
            onChange={(e) => {
              name(e.target.value);
              warn('');
            }}
            maxLength={150}
            placeholder="예) 수신 신호 만료 처리"
            data-focus="true"
          />
        </label>
        <div className="taskSteps" role="group" aria-label="작업별 편집">
          {tasks.map((v, i) => (
            <button key={i} aria-pressed={index === i} onClick={() => change(i)}>
              <span>{i + 1}</span>
              {v.module.trim() || '새 작업'}
              {issues[i] && <small className="planIssue">{issues[i]}</small>}
            </button>
          ))}
          {tasks.length < 20 && (
            <button className="addTask" onClick={add}>
              <Plus size={15} />
              작업 추가
            </button>
          )}
        </div>
        <div className="taskForm" key={index}>
          <div className="planCols">
            <label className="field">
              <span>모듈</span>
              {scoped ? (
                <Select label="모듈" {...field('module')}>
                  <option value="">선택</option>
                  {choices.map((v) => (
                    <option key={v}>{v}</option>
                  ))}
                </Select>
              ) : (
                <input
                  type="text"
                  list="known-modules"
                  placeholder="SignalRx"
                  {...field('module')}
                  maxLength={63}
                />
              )}
            </label>
            <datalist id="known-modules">
              {choices.map((v) => (
                <option key={v} value={v} />
              ))}
            </datalist>
            <label className="field">
              <span>역할</span>
              <Select
                label="역할"
                value={t.role}
                onChange={(e) =>
                  set({
                    role: e.target.value,
                    stage: { analysis: 1, implementation: 5, summary: 6 }[e.target.value],
                  })
                }
              >
                {['analysis', 'implementation', 'summary'].map((key) => (
                  <option key={key} value={key}>
                    {roles[key]}
                  </option>
                ))}
              </Select>
            </label>
            <label className="field">
              <span>단계</span>
              <Select
                label="단계"
                value={t.stage}
                onChange={(e) => set({ stage: Number(e.target.value) })}
              >
                {d.stages.map((v, i) => (
                  <option key={v} value={i + 1}>
                    {i + 1}. {v}
                  </option>
                ))}
              </Select>
            </label>
          </div>
          <label className="field">
            <span>목표</span>
            <textarea rows={2} placeholder="무엇을 변경하거나 확인하나요?" {...field('goal')} />
          </label>
          <div className="field">
            <label className="field">
              <span>
                대상 파일 <small>모듈 기준 · 한 줄에 하나</small>
              </span>
              <textarea
                className="pathInput"
                aria-label="대상 파일"
                rows={Math.min(4, Math.max(1, selected.length))}
                placeholder="src/SignalRx.c"
                {...field('files')}
                maxLength={15000}
              />
            </label>
            {files.length > 0 && (
              <div className="paths">
                {files
                  .filter((f) => !selected.includes(f))
                  .slice(0, 8)
                  .map((f) => (
                    <button key={f} onClick={() => set({ files: [...selected, f].join('\n') })}>
                      <Plus size={13} />
                      {f}
                    </button>
                  ))}
              </div>
            )}
            {catalog?.truncated && (
              <p className="hint">파일이 많아 일부 이름만 표시합니다. 경로를 직접 입력할 수 있어요.</p>
            )}
            {catalog && folder && (!known || absent.length > 0) && (
              <div className="notice amber planNotice" role="status">
                <b>
                  {!known && !catalog.truncated ? '새 모듈 · ' : ''}
                  {absent.length
                    ? (catalog.truncated ? '목록에 없음' : '파일 없음') + ' · ' + absent.join(', ')
                    : '폴더 확인 필요'}
                </b>
                <span>등록 후 work/{folder}/에 파일을 준비하면 실행할 수 있어요.</span>
              </div>
            )}
          </div>
          <label className="field">
            <span>완료 조건</span>
            <textarea rows={2} placeholder="검증할 동작과 기대 결과" {...field('accept')} />
          </label>
          <label className="field">
            <span>근거</span>
            <input type="text" placeholder="사양서 버전, 페이지 또는 요청 출처" {...field('source')} />
          </label>
          <details open={expanded} onToggle={(e) => expand(e.currentTarget.open)}>
            <summary>
              <ChevronRight size={15} />
              담당자 질문 · 참고 파일 <small>선택</small>
            </summary>
            <label className="field">
              <span>담당자 질문</span>
              <textarea
                rows={2}
                placeholder="질문이 있으면 답변 전까지 실행을 보류해요."
                {...field('question')}
              />
            </label>
            <label className="field">
              <span>
                참고 파일 <small>읽기 전용 · 한 줄에 하나</small>
              </span>
              <textarea
                rows={2}
                aria-label="참고 파일"
                className="pathInput"
                placeholder="include/SignalRx.h"
                {...field('context')}
                maxLength={15000}
              />
            </label>
          </details>
          {tasks.length > 1 && (
            <Button kind="dangerText" icon={Trash2} onClick={remove}>
              이 작업 제외
            </Button>
          )}
        </div>
      </div>
    </Modal>
  );
}

export function DiscardPlan({ m }) {
  const { send, close } = useApp();
  return (
    <Modal
      title="이 제안을 버릴까요?"
      foot={
        <ConfirmButtons
          title="제안 버리기"
          kind="danger"
          icon={Trash2}
          submit={async () => {
            if (
              await send(
                { action: 'discardPlan', proposal: m.message.id, confirmed: true },
                { nonce: m.key },
              )
            )
              close();
          }}
        />
      }
    >
      <p>
        {m.message.proposal.plan.title} · {m.message.proposal.plan.tasks.length}개 작업
      </p>
    </Modal>
  );
}

export function Draft({ m }) {
  const { open, send, close, busy } = useApp();
  const [view, error] = useLocal('draft', m);
  const [which, confirm] = useState('');
  const discard = which === 'discardDraft';
  const act = async () => {
    if (await send({ action: which, run: m.run, confirmed: true, stamp: view.stamp }, { nonce: m.key }))
      close();
  };
  return (
    <Modal
      wide
      title={which ? (discard ? '변경본을 버릴까요?' : '변경본을 적용할까요?') : '변경본 비교'}
      sub={m.id + ' · ' + m.run + ' / 현재 파일과 보관본'}
      foot={
        which ? (
          <>
            <Button onClick={() => confirm('')} disabled={busy}>
              비교로 돌아가기
            </Button>
            <Button
              icon={discard ? Trash2 : Check}
              disabled={busy}
              kind={discard ? 'danger' : 'primary'}
              onClick={act}
            >
              {discard ? '버리기 확인' : '적용 확인'}
            </Button>
          </>
        ) : (
          <>
            <Button kind="quiet" icon={ArrowLeft} onClick={() => open('task', { id: m.id })}>
              작업 상세
            </Button>
            <span className="spacer" />
            <Button onClick={() => confirm('discardDraft')} kind="dangerText" disabled={!view}>
              버리기
            </Button>
            <Button
              kind="primary"
              icon={Check}
              onClick={() => confirm('applyDraft')}
              disabled={!view || !!view.reason}
            >
              변경본 적용
            </Button>
          </>
        )
      }
    >
      {error && (
        <p role="alert" className="notice red">
          {error}
        </p>
      )}
      {!view && !error && <p role="status">변경 내용을 확인하고 있어요.</p>}
      {view &&
        (which ? (
          <>
            <p className="notice amber">
              {discard
                ? '보관본을 삭제하면 되돌릴 수 없어요. 현재 작업 파일은 유지돼요.'
                : '현재 파일을 아래 보관본으로 교체하고 미검증 상태로 기록해요. 이전 파일은 실행별로 백업해요.'}
            </p>
            <div className="field">
              {view.files.map((f) => (
                <code key={f.file}>{f.file}</code>
              ))}
            </div>
          </>
        ) : (
          <>
            <div className="diffLegend">
              <GitCompareArrows size={16} />
              <b>{view.files.length}개 파일</b>
              <span>− 현재 파일</span>
              <span>+ 보관본</span>
            </div>
            {view.reason && <p className="notice amber">{view.reason}</p>}
            {view.files.map((f) => (
              <section className="diffFile" key={f.file}>
                <h3>
                  <FileCode2 size={16} />
                  {f.file}
                  {f.created ? ' · 새 파일' : ''}
                </h3>
                <pre>
                  {f.diff.split('\n').map((line, i) => (
                    <span
                      key={i}
                      className={
                        line.startsWith('+')
                          ? 'added'
                          : line.startsWith('-')
                            ? 'removed'
                            : line.startsWith('@@')
                              ? 'range'
                              : ''
                      }
                    >
                      {line + '\n'}
                    </span>
                  ))}
                </pre>
              </section>
            ))}
          </>
        ))}
    </Modal>
  );
}
