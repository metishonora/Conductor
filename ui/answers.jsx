import React, { useEffect, useState } from 'react';
import {
  useApp,
  Modal,
  Button,
  ANSWERED,
  canRun,
  names,
  standing,
  groups,
  origin,
  numbered,
  wording,
} from './common.jsx';
import { Wording } from './wording.jsx';

export const live = (ds, x) => !ds.some((y) => y.replaces === x.id);
export const answerOf = (d, study, question) =>
  d.decisions.find(
    (x) => x.link?.study === study && x.link.question === question && live(d.decisions, x),
  );
/** The question without the record number and the module that every screen shows beside it. */
export const plain = (q, modules = []) =>
  modules.reduce((text, m) => text.replace(m + ' · ', ''), q.replace(/^Q\d+ · /, ''));

/** A requirement number opens its history. Passages without a number have nothing to show as a name. */
export function Requirement({ study, id, children }) {
  const { open, interactive } = useApp();
  const name = children || id;
  if (!numbered(id) && !children) return null;
  if (!interactive) return <span>{name}</span>;
  return (
    <button className="link" onClick={() => open('requirement', { study, id })}>
      {name}
    </button>
  );
}

const cited = (row) =>
  row.evidence
    .map((e) => ({ ...e, text: wording(row.id, e.quote) }))
    .filter((e, i, all) => all.findIndex((x) => x.page === e.page && x.text === e.text) === i);
/** The passages a question is about. */
export function Evidence({ study, rows }) {
  return rows.slice(0, 4).map((row) => (
    <p className="basis" key={row.id}>
      <Requirement study={study} id={row.id} />{' '}
      {cited(row)
        .slice(0, 4)
        .map((e, i) => (
          <span key={i} className="quote">
            {e.page}쪽{e.text && ' “' + e.text + '”'}
          </span>
        ))}
    </p>
  ));
}

/** Text to send to the person who can answer. It carries the pages and the original wording. */
const letter = (title, version, questions, table) =>
  [
    title + ' ' + version + ' 사양 확인 요청',
    ...questions.map((q, i) =>
      [
        (questions.length > 1 ? i + 1 + '. ' : '') + q.question,
        ...q.requirements.flatMap((id) =>
          cited(table[id] || { id, evidence: [] }).map(
            (e) => '- ' + e.page + '쪽' + (e.quote ? ': ' + e.quote : ' 그림'),
          ),
        ),
      ].join('\n'),
    ),
  ].join('\n\n');
export function useCopy() {
  const { notify } = useApp();
  return async (text, next) => {
    try {
      await navigator.clipboard.writeText(text);
      notify({ text: '복사했어요. ' + next });
    } catch {
      notify({ text: '복사하지 못했어요. 브라우저에서 클립보드를 허용해 주세요.', error: true });
    }
  };
}
export function CopyQuestions({ title, version, questions, rows, children, ...props }) {
  const put = useCopy();
  const copy = () => {
    const table = Object.fromEntries(rows.map((r) => [r.id, r]));
    return put(letter(title, version, questions, table), '메일이나 메신저에 붙여 넣으세요.');
  };
  return (
    <button type="button" onClick={copy} {...props}>
      {children}
    </button>
  );
}

/** One question of an analysis: who it concerns now, and a save that fails if that has changed. */
export function useAnswer(study, question, seen) {
  const { readLocal, send, run, notify } = useApp();
  const [view, set] = useState(null);
  const [problem, fail] = useState('');
  useEffect(() => {
    if (!study) return;
    let on = true;
    readLocal('trace', { op: 'impact', study, question })
      .then((v) => on && (set(v), fail('')))
      .catch((e) => on && fail(e.message));
    return () => {
      on = false;
    };
  }, [study, question, seen]);
  const save = async (answer, { start, accept, targets }) => {
    let fresh;
    try {
      fresh = await readLocal('trace', { op: 'impact', study, question, answer, source: ANSWERED });
    } catch (e) {
      notify({ text: e.message, error: true });
      return false;
    }
    const now = fresh.tasks.map((t) => t.task);
    if (
      [...now].sort().join() !== [...targets].sort().join() ||
      fresh.previous?.id !== view?.previous?.id ||
      fresh.uncertain !== view?.uncertain
    ) {
      set(fresh);
      notify({ text: '그 사이 전달할 작업이 바뀌었어요. 확인하고 다시 저장하세요.', error: true });
      return false;
    }
    const next = await send({
      action: 'answerQuestion',
      study,
      question,
      answer,
      source: ANSWERED,
      confirmed: true,
      stamp: fresh.stamp,
      ...(fresh.previous ? { replaces: fresh.previous.id } : {}),
      ...(accept ? { acceptUnknown: true } : {}),
    });
    if (next && start) await run(next.tasks.filter((t) => now.includes(t.id) && canRun(next, t)));
    return next;
  };
  return { view, problem, save };
}
/** How many of these threads could start once this question is settled. */
export const startable = (tasks, question) =>
  tasks.filter(
    (t) =>
      !(t.pendingQuestions || []).some((q) => q !== question) &&
      !t.missing?.length &&
      !t.sourceChanged &&
      !['running', 'queued', 'unreadable'].includes(t.state),
  ).length;

export function Doubt({ view, accept, onChange }) {
  if (!view?.uncertain) return null;
  return (
    <label className="doubtful">
      <input type="checkbox" checked={accept} onChange={(e) => onChange(e.target.checked)} />
      <span>영향을 받는 작업이 더 있을 수 있어요. 확인된 작업에만 적용할게요.</span>
    </label>
  );
}

/** An answer before its module is assigned, or a different answer to a settled question. */
export function Answer({ m }) {
  const { d, busy, close } = useApp();
  const [text, write] = useState('');
  const [accept, agree] = useState(false);
  const { view, problem, save } = useAnswer(m.study, m.question);
  const old = view?.previous;
  const tasks = view ? d.tasks.filter((t) => view.tasks.some((x) => x.task === t.id)) : [];
  const done = tasks.filter((t) => t.history.length && t.state !== 'running');
  const running = tasks.filter((t) => t.state === 'running');
  const count = startable(tasks, m.question);
  const ready = view && text.trim() && !busy && (!view.uncertain || accept);
  const submit = async (start) => {
    if (await save(text.trim(), { start, accept, targets: tasks.map((t) => t.id) })) close();
  };
  const list = (rows) =>
    names(
      d,
      rows.map((t) => t.id),
    );
  return (
    <Modal
      title={old ? '답 바꾸기' : '답하기'}
      sub={old && '지금 답: ' + old.answer}
      warning={problem}
      foot={
        <>
          <Button onClick={close} disabled={busy}>
            취소
          </Button>
          <Button kind={count ? '' : 'primary'} disabled={!ready} onClick={() => submit(false)}>
            답만 저장
          </Button>
          {count > 0 && (
            <Button kind="primary" disabled={!ready} onClick={() => submit(true)}>
              저장하고 {count}개 실행
            </Button>
          )}
        </>
      }
    >
      {view && (
        <div className="stack">
          <p>{plain(view.question.question, view.modules)}</p>
          <Evidence study={m.study} rows={view.evidence} />
          <textarea
            data-focus
            autoFocus
            rows={2}
            aria-label="답변"
            placeholder="담당자에게 확인한 답"
            maxLength={3000}
            value={text}
            onChange={(e) => write(e.target.value)}
          />
          {old && done.length > 0 && (
            <p className="quiet">{list(done)}의 결과는 다시 실행해야 맞아요.</p>
          )}
          {running.length > 0 && (
            <p className="quiet">지금 실행 중인 {list(running)}의 결과는 적용하지 않아요.</p>
          )}
          {!tasks.length && <p className="quiet">모듈을 배정하면 이 답이 함께 전달돼요.</p>}
          <Doubt view={view} accept={accept} onChange={agree} />
        </div>
      )}
    </Modal>
  );
}

const kinds = {
  modified: '바뀜',
  added: '추가',
  deleted: '삭제',
  struck: '취소선으로 삭제',
  figure: '그림이 바뀜',
};
export const changeWord = (c) => kinds[c.kind];
export const pagesOf = (c) => {
  const [a, b] = [c.before[0]?.page, c.after[0]?.page];
  return a && b && a !== b ? '이전 ' + a + '쪽, 지금 ' + b + '쪽' : (b || a) + '쪽';
};
/** The old and the new wording of one requirement. */
export function Passage({ change }) {
  const text = (refs) => refs.map((r) => wording(change.id, r.quote)).join('\n');
  if (change.kind === 'figure') return <p className="near">그림이 달라졌어요. 원본에서 확인하세요.</p>;
  if (change.kind === 'struck') return <Wording before={text(change.before)} struck />;
  return <Wording before={text(change.before)} after={text(change.after)} />;
}

/** Where one requirement came from and where it went. */
export function RequirementView({ m }) {
  const { d, mine, readLocal, go, close, open } = useApp();
  const [v, set] = useState(null);
  const [problem, fail] = useState('');
  useEffect(() => {
    let on = true;
    readLocal('trace', { op: 'trace', study: m.study, requirement: m.id })
      .then((x) => on && set(x))
      .catch((e) => on && fail(e.message));
    return () => {
      on = false;
    };
  }, [JSON.stringify(d.tasks.map((t) => t.stamp))]);
  const row = v?.current || v?.change;
  const visit = (id) => {
    close();
    go(id);
  };
  return (
    <Modal
      wide
      title={numbered(m.id) ? m.id : '번호 없는 요구사항'}
      sub={row && (row.module && row.module !== '*' ? row.module : '공통') + ', 사양 ' + v.version}
      warning={problem}
    >
      {v && (
        <ol className="trail">
          <li>
            <h3>
              사양{' '}
              <span>
                {v.change
                  ? pagesOf(v.change) + ', ' + changeWord(v.change)
                  : v.current.evidence[0].page + '쪽'}
              </span>
            </h3>
            {v.change ? (
              <Passage change={v.change} />
            ) : (
              <p>
                {cited(v.current)
                  .map((e) => e.text)
                  .join('\n')}
              </p>
            )}
            {v.stale && <p className="quiet">이 분석 뒤에 사양 파일이 바뀌었어요.</p>}
          </li>
          {v.questions.map((q) => {
            const now = v.decisions.find((x) => x.link.question === q.id && live(v.decisions, x));
            const before = now && v.decisions.find((x) => x.id === now.replaces);
            return (
              <li key={q.id}>
                <h3>{now ? '결정' : '질문'}</h3>
                <p className="quiet">{plain(q.question, q.modules)}</p>
                <p>
                  {now?.answer}{' '}
                  {!v.stale && (
                    <button
                      className="link"
                      onClick={() => open('answer', { study: v.study, question: q.id })}
                    >
                      {now ? '답 바꾸기' : '답하기'}
                    </button>
                  )}
                </p>
                {origin(now?.source) && <p className="quiet">{now.source}</p>}
                {before && <p className="quiet">이전 답: {before.answer}</p>}
              </li>
            );
          })}
          <li>
            <h3>작업</h3>
            {v.tasks.map((x) => {
              const t = d.tasks.find((y) => y.id === x.task);
              if (!t) return null;
              const s = standing(d, t, mine);
              const code = t.history.find((r) => r.changed?.length && (!r.manual || r.draft_from));
              return (
                <div className="trailTask" key={x.task}>
                  <button className="link" onClick={() => visit(t.id)}>
                    {t.module}
                  </button>
                  <span>{s.note || groups[s.group]}</span>
                  {code && (
                    <button className="link" onClick={() => open('changed', { run: code.id })}>
                      바뀐 코드 보기
                    </button>
                  )}
                </div>
              );
            })}
            {v.unassigned.length > 0 && (
              <p className="quiet">{v.unassigned.join(', ')}: 아직 배정하지 않았어요.</p>
            )}
          </li>
        </ol>
      )}
    </Modal>
  );
}
