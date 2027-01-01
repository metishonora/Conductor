import React, { useEffect, useState } from 'react';
import { useApp, Modal, Button, canRun, areaPage, numbered, threadsOf } from './common.jsx';
import { useLocal } from './planning.jsx';
import {
  Requirement,
  Passage,
  CopyQuestions,
  answerOf,
  changeWord,
  pagesOf,
  plain,
} from './answers.jsx';

const words = (c) =>
  new Set(
    [...c.before, ...c.after]
      .map((r) => r.quote.replace(/~~.*?~~/g, ''))
      .join(' ')
      .split(/\s+/)
      .filter(Boolean),
  );
/** A passage without a number is one deletion and one addition. Shown together when most words agree. */
function paired(changes) {
  const gone = changes.filter((c) => c.kind === 'deleted' && !numbered(c.id));
  const used = new Set();
  const rows = changes.map((c) => {
    if (c.kind !== 'added' || numbered(c.id)) return c;
    const now = words(c);
    const old = gone.find((g) => {
      const was = words(g);
      const same = [...was].filter((w) => now.has(w)).length;
      return !used.has(g.id) && g.module === c.module && same * 2 > Math.max(was.size, now.size);
    });
    if (!old) return c;
    used.add(old.id);
    return { ...c, kind: 'modified', before: old.before };
  });
  return rows.filter((c) => !used.has(c.id));
}

/** Why a module is in the list, in one line. */
function reason(data, m, changes, asks) {
  const own = changes.filter((c) => c.module === m.name || c.module === '*');
  const parts = [];
  if (own.length) parts.push('바뀐 요구사항 ' + own.length + '건');
  else if (changes.length) {
    const via = data.requirements
      .filter((r) => changes.some((c) => c.id === r.id))
      .flatMap((r) => r.via)
      .find((x) => x.consumer === m.name);
    const ids = changes.map((c) => c.id).filter(numbered);
    const what = ids.length ? ids.slice(0, 3).join(', ') : changes[0].module + ' 변경';
    parts.push(
      (via
        ? via.producer + '에서 받는 ' + via.signal + '의 조건이 바뀌었어요'
        : '다른 모듈의 변경에 영향을 받아요') +
        ' (' +
        what +
        ')',
    );
  } else parts.push('요구사항 ' + m.requirements.length + '건');
  if (asks) parts.push('확인할 것 ' + asks + '건');
  return parts.join(', ');
}

/** Every module of the specification, and who has taken what changed in it. */
export function Modules({ data, area, picked, pick, Pages, pdf, onRestore }) {
  const { d, go, open } = useApp();
  const first = data.comparison !== 'available';
  const rows = data.modules.map((m) => {
    const state = data.coverage?.[m.name] || { tasks: [], left: m.changes, skipped: false };
    const changes = paired(data.changes.filter((c) => m.changes.includes(c.id)));
    const taken = state.tasks.length > 0 && !state.left.length;
    return { m, state, changes, taken };
  });
  const listed = rows.filter((r) => (first || r.changes.length) && !r.state.skipped);
  const same = rows.filter((r) => !first && !r.changes.length && !r.state.skipped);
  const skipped = rows.filter((r) => r.state.skipped);
  const few = listed.reduce((n, r) => n + r.changes.length, 0) <= 12;
  const [shown, show] = useState({});
  const [pages, look] = useState([]);
  const questions = (m) => data.questions.filter((q) => q.modules.includes(m.name));
  const Row = ({ m, state, changes, taken }) => {
    const asks = questions(m);
    const own = changes.filter((c) => c.module === m.name || c.module === '*');
    const more = own.length > 0 || asks.length > 0;
    const on = more && (shown[m.name] ?? (few && !taken && own.length > 0));
    return (
      <li>
        <header>
          {taken ? (
            <span />
          ) : (
            <input
              type="checkbox"
              aria-label={m.name + ' 고르기'}
              checked={picked.includes(m.name)}
              onChange={() =>
                pick(picked.includes(m.name) ? picked.filter((n) => n !== m.name) : [...picked, m.name])
              }
            />
          )}
          <p>
            {more ? (
              <button
                className="modName"
                aria-expanded={on}
                onClick={() => show({ ...shown, [m.name]: !on })}
              >
                {m.name}
              </button>
            ) : (
              <b>{m.name}</b>
            )}{' '}
            <small>
              {reason(data, m, changes, asks.filter((q) => !answerOf(d, data.id, q.id)).length)}
            </small>
          </p>
          {state.tasks.length > 0 && (
            <span>
              {state.tasks.map((id) => (
                <button key={id} className="link" onClick={() => go(id)}>
                  {d.tasks.find((t) => t.id === id)?.module || id} 스레드
                </button>
              ))}
              {taken ? '에서 맡았어요' : '에서 일부만 맡았어요'}
            </span>
          )}
        </header>
        {on && (
          <div className="modBody">
            {own.map((c) => (
              <section key={c.id}>
                <p className="modHead">
                  <Requirement study={data.id} id={c.id} />
                  <span>
                    {changeWord(c)}, {pagesOf(c)}
                  </span>
                  {pdf && !pages.includes(m.name + c.id) && (
                    <button className="link" onClick={() => look([...pages, m.name + c.id])}>
                      원본 쪽 보기
                    </button>
                  )}
                </p>
                <Passage change={c} />
                {pages.includes(m.name + c.id) && (
                  <Pages area={area} item={{ old_page: c.before[0]?.page, page: c.after[0]?.page }} />
                )}
              </section>
            ))}
            {asks.map((q) => {
              const now = answerOf(d, data.id, q.id);
              return (
                <p key={q.id} className="ask">
                  <span>{plain(q.question, q.modules)}</span> {now && <b>{now.answer}</b>}{' '}
                  <button
                    className="link"
                    onClick={() => open('answer', { study: data.id, question: q.id })}
                  >
                    {now ? '답 바꾸기' : '답하기'}
                  </button>
                </p>
              );
            })}
          </div>
        )}
      </li>
    );
  };
  return (
    <>
      <ul className="modules">
        {listed.map((r) => (
          <React.Fragment key={r.m.name}>{Row(r)}</React.Fragment>
        ))}
      </ul>
      {same.length > 0 && (
        <details className="more">
          <summary>바뀐 것이 없는 모듈 {same.length}개</summary>
          <ul className="modules">
            {same.map((r) => (
              <React.Fragment key={r.m.name}>{Row(r)}</React.Fragment>
            ))}
          </ul>
        </details>
      )}
      {skipped.length > 0 && (
        <details className="more">
          <summary>작업이 필요 없다고 한 모듈 {skipped.length}개</summary>
          {skipped.map(({ m }) => (
            <p key={m.name}>
              {m.name}{' '}
              <button className="link" onClick={() => onRestore(m.name)}>
                되돌리기
              </button>
            </p>
          ))}
        </details>
      )}
    </>
  );
}
export function AskOwner({ data }) {
  const { d } = useApp();
  const open = data.questions.filter((q) => !answerOf(d, data.id, q.id));
  if (!open.length) return null;
  return (
    <CopyQuestions
      className="link"
      title={data.title}
      version={data.to}
      questions={open}
      rows={data.requirements}
    >
      담당자에게 물어볼 것 {open.length}건 복사
    </CopyQuestions>
  );
}

const header = /\.(h|hh|hpp|hxx)$/i;
const guess = (name, files) => {
  const own = files.find((f) => f.split('/').at(-1).toLowerCase() === name.toLowerCase() + '.c');
  const code = files.filter((f) => /\.(c|cc|cpp|cxx|py|m)$/i.test(f) && !header.test(f));
  return own ? [own] : code.length === 1 ? code : [];
};
function Files({ name, files, value, onChange }) {
  const [extra, type] = useState('');
  const toggle = (key, other, f) =>
    onChange({
      ...value,
      [key]: value[key].includes(f) ? value[key].filter((x) => x !== f) : [...value[key], f],
      [other]: value[other].filter((x) => x !== f),
    });
  const add = () => {
    const f = extra.trim();
    if (f && !value.files.includes(f)) onChange({ ...value, files: [...value.files, f] });
    type('');
  };
  const all = [...new Set([...files, ...value.files])];
  return (
    <div className="fileChoice">
      {all.map((f) => (
        <p key={f}>
          <code>{f}</code>
          <label>
            <input
              type="checkbox"
              aria-label={name + '/' + f + ' 고치기'}
              checked={value.files.includes(f)}
              onChange={() => toggle('files', 'context', f)}
            />
            고치기
          </label>
          <label>
            <input
              type="checkbox"
              aria-label={name + '/' + f + ' 읽기만'}
              checked={value.context.includes(f)}
              onChange={() => toggle('context', 'files', f)}
            />
            읽기만
          </label>
        </p>
      ))}
      <input
        type="text"
        className="pathInput"
        aria-label={name + '에 새로 만들 파일'}
        placeholder="새로 만들 파일 (예: src/New.c)"
        maxLength={240}
        value={extra}
        onChange={(e) => type(e.target.value)}
        onBlur={add}
        onKeyDown={(e) => e.key === 'Enter' && !e.nativeEvent.isComposing && add()}
      />
    </div>
  );
}
/** Which files each chosen module may change. Nothing starts unless the person asks for it. */
export function Assign({ m }) {
  const { d, readLocal, send, run, close, go, busy } = useApp();
  const { data, area } = m;
  const [catalog, missing] = useLocal('catalog', m);
  const [chosen, choose] = useState({});
  const [opened, unfold] = useState([]);
  const [plan, preview] = useState({});
  const value = (name) =>
    chosen[name] || { files: guess(name, catalog?.modules[name] || []), context: [] };
  const modules = m.modules.map((module) => ({ module, ...value(module) }));
  const key = JSON.stringify(modules);
  const whole = !!catalog && modules.every((x) => x.files.length);
  useEffect(() => {
    if (!whole) return;
    let on = true;
    readLocal('trace', { op: 'plan', study: data.id, modules })
      .then((view) => on && preview({ key, view }))
      .catch((e) => on && preview({ key, error: e.message }));
    return () => {
      on = false;
    };
  }, [key, whole]);
  const now = whole && plan.key === key ? plan : {};
  const ready = now.view?.tasks.filter((t) => !t.pending.length && !t.missing.length).length || 0;
  const submit = async (start) => {
    const known = new Set(d.tasks.map((t) => t.id));
    const next = await send({
      action: 'assignStudy',
      study: data.id,
      modules,
      confirmed: true,
      stamp: now.view.stamp,
    });
    if (!next) return;
    close();
    go(areaPage(area));
    if (start) await run(threadsOf(next, area).filter((t) => !known.has(t.id) && canRun(next, t)));
  };
  const asked = new Set();
  return (
    <Modal
      wide
      title={'모듈 ' + modules.length + '개 배정'}
      warning={missing || now.error}
      foot={
        <>
          <Button onClick={close} disabled={busy}>
            취소
          </Button>
          <Button
            kind={ready ? '' : 'primary'}
            disabled={busy || !now.view}
            onClick={() => submit(false)}
          >
            {ready ? '만들기만' : '스레드 ' + modules.length + '개 만들기'}
          </Button>
          {ready > 0 && (
            <Button kind="primary" disabled={busy} onClick={() => submit(true)}>
              만들고 {ready}개 실행
            </Button>
          )}
        </>
      }
    >
      {catalog && (
        <ul className="assign">
          {modules.map((x) => {
            const files = catalog.modules[x.module] || [];
            const wide = opened.includes(x.module) || !x.files.length;
            const task = now.view?.tasks.find((t) => t.module === x.module);
            const waits = (task?.pending || []).map((id) => {
              const q = data.questions.find((v) => v.id === id);
              const again = asked.has(id);
              asked.add(id);
              const other = again && modules.find((y) => q.modules.includes(y.module)).module;
              return again ? other + '와 같은 질문' : plain(q.question, q.modules);
            });
            return (
              <li key={x.module}>
                <b>{x.module}</b>
                <dl>
                  <dt>고칠 파일</dt>
                  <dd>
                    {wide ? (
                      <Files
                        name={x.module}
                        files={files}
                        value={{ files: x.files, context: x.context }}
                        onChange={(v) => {
                          unfold((all) => [...new Set([...all, x.module])]);
                          choose({ ...chosen, [x.module]: v });
                        }}
                      />
                    ) : (
                      <>
                        {x.files.map((f) => (
                          <code key={f}>{x.module + '/' + f}</code>
                        ))}
                        <button className="link" onClick={() => unfold([...opened, x.module])}>
                          바꾸기
                        </button>
                      </>
                    )}
                  </dd>
                  {task?.missing.length > 0 && (
                    <>
                      <dt>파일 없음</dt>
                      <dd>
                        {task.missing.map((f) => (
                          <code key={f}>work/{f}</code>
                        ))}
                        넣으면 실행할 수 있어요.
                      </dd>
                    </>
                  )}
                  {waits.length > 0 && (
                    <>
                      <dt>답을 기다림</dt>
                      <dd>{waits.join('\n')}</dd>
                    </>
                  )}
                </dl>
              </li>
            );
          })}
        </ul>
      )}
    </Modal>
  );
}
