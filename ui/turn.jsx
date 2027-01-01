import React, { useState } from 'react';
import { useTaskDraft } from './taskDrafts.jsx';
import { CheckTurn } from './verify.jsx';
import { useAnswer, Evidence, CopyQuestions, Doubt, startable } from './answers.jsx';
import {
  useApp,
  Button,
  canRun,
  stamp,
  ids,
  filesOf,
  repeated,
  featureOf,
  areaOf,
  areaName,
  areasOf,
  threadsOf,
  faults,
  checkedWords,
  reviewing,
  FileLink,
  names,
  ANSWERED,
  origin,
} from './common.jsx';

/** Chips that show who else hears the same answer. */
export function Reach({ chosen, onChange, held = [], home }) {
  const { d, area } = useApp();
  const first = home ?? area;
  const pick = (t) => (
    <label key={t.id}>
      <input
        type="checkbox"
        checked={chosen.includes(t.id)}
        disabled={held.includes(t.id)}
        onChange={() =>
          onChange(chosen.includes(t.id) ? chosen.filter((k) => k !== t.id) : [...chosen, t.id])
        }
      />
      <span>
        {t.module}
        {repeated(d, t) && ' (' + featureOf(d, t) + ')'}
      </span>
    </label>
  );
  const others = areasOf(d).filter((k) => k !== first && threadsOf(d, k).length);
  const away = d.tasks.filter((t) => areaOf(d, t) !== first && chosen.includes(t.id)).length;
  return (
    <fieldset className="reach">
      <legend>이 답을 전달할 작업</legend>
      {threadsOf(d, first).map(pick)}
      {others.length > 0 && (
        <details className="more" open={away > 0 || undefined}>
          <summary>다른 코디네이터의 스레드{away > 0 && ' ' + away + '개 선택'}</summary>
          {others.map((k) => (
            <p key={k}>
              <b>{areaName(d, k)}</b> {threadsOf(d, k).map(pick)}
            </p>
          ))}
        </details>
      )}
    </fieldset>
  );
}
function Question({ t }) {
  const { d, send, run, busy } = useApp();
  const question = t.pendingQuestions?.[0];
  const study = question && t.basis.study;
  const owner = question ? { feature: study, id: question } : t;
  const scope = t.answerTargets || [t.id];
  const [draft, update, clear] = useTaskDraft(owner, question ? 'study-answer' : 'question', {
    answer: '',
    chosen: scope,
  });
  const { answer, chosen } = draft;
  const changed = question && chosen.join() !== scope.join();
  const targets = d.tasks.filter((x) => chosen.includes(x.id));
  const count = question ? startable(targets, question) : chosen.length;
  const { view, save: settle } = useAnswer(study, question, scope.join());
  const [accept, agree] = useState(false);
  const ready =
    answer.trim() && !busy && !changed && (!question || (view && (!view.uncertain || accept)));
  const save = async (start) => {
    if (question) {
      if (await settle(answer.trim(), { start, accept, targets: chosen })) clear();
      return;
    }
    const next = await send({
      action: 'decide',
      tasks: chosen,
      stamps: stamp(targets),
      answer,
      source: ANSWERED,
    });
    if (next) clear();
    if (next && start) await run(next.tasks.filter((x) => chosen.includes(x.id) && canRun(next, x)));
  };
  return (
    <>
      <h2>{t.question.replace(/^Q\d+ · /, '')}</h2>
      {view ? (
        <Evidence study={study} rows={view.evidence} />
      ) : (
        origin(t.source) && <p className="basis">{t.source}</p>
      )}
      <textarea
        rows={answer.trim() ? 2 : 1}
        aria-label="답변"
        placeholder="담당자에게 확인한 답"
        maxLength={3000}
        value={answer}
        onChange={(e) => update({ ...draft, answer: e.target.value })}
      />
      {answer.trim() && (
        <>
          {question ? (
            <>
              <p className="basis">
                {names(d, scope)}에 전달돼요.
                {view?.unassigned.length > 0 &&
                  ' 아직 배정하지 않은 ' + view.unassigned.join(', ') + '도 배정할 때 이 답을 받아요.'}
              </p>
              <Doubt view={view} accept={accept} onChange={agree} />
              {changed && (
                <Button onClick={() => update({ ...draft, chosen: scope })}>바뀐 대상 확인</Button>
              )}
            </>
          ) : (
            <Reach
              chosen={chosen}
              onChange={(ids) => update({ ...draft, chosen: ids })}
              held={[t.id]}
              home={areaOf(d, t)}
            />
          )}
          <div className="acts">
            {count > 0 && (
              <Button kind="primary" disabled={!ready} onClick={() => save(true)}>
                {count > 1 || chosen.length > 1 ? '답하고 ' + count + '개 실행' : '답하고 실행'}
              </Button>
            )}
            <Button kind={count ? undefined : 'primary'} disabled={!ready} onClick={() => save(false)}>
              답만 저장
            </Button>
          </div>
        </>
      )}
      {view && (
        <CopyQuestions
          className="link copyAsk"
          title={areaName(d, areaOf(d, t))}
          version={view.version}
          questions={[view.question]}
          rows={view.evidence}
        >
          질문 복사
        </CopyQuestions>
      )}
    </>
  );
}
function Retry({ title, basis, t, label = '다시 실행', children }) {
  const { d, run, busy, page } = useApp();
  const inline = !page; // A task page already has its own instruction box below.
  const [text, setText, clear] = useTaskDraft(t, 'retry', '');
  return (
    <>
      <h2>{title}</h2>
      {basis && <p className="basis">{basis}</p>}
      {inline && (
        <textarea
          rows={1}
          aria-label="추가 지시"
          placeholder="덧붙일 지시 (선택)"
          maxLength={3000}
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
      )}
      {(inline || children) && (
        <div className="acts">
          {children}
          {inline && (
            <Button
              kind={children ? '' : 'primary'}
              disabled={busy || !canRun(d, t)}
              onClick={async () => {
                if (await run([t], { instruction: text })) clear();
              }}
            >
              {label}
            </Button>
          )}
        </div>
      )}
    </>
  );
}
function Finding({ t, r, f, index, turnKey }) {
  const { d, run, skip, busy } = useApp();
  return (
    <>
      <h2>{f.issue}</h2>
      <p className="basis">
        <FileLink file={f.file} line={f.line} /> {f.impact}
      </p>
      <p>{f.recommendation}</p>
      <div className="acts">
        <Button
          kind="primary"
          disabled={busy || !canRun(d, t)}
          onClick={() => run([t], { fix: { id: r.id, index } })}
        >
          고치게 하기
        </Button>
        <Button onClick={() => skip(turnKey)}>넘어가기</Button>
      </div>
    </>
  );
}
function Body({ turn }) {
  const { d, open, send, busy } = useApp();
  const { kind, t, r } = turn;
  const last = t.history[0];
  if (kind === 'verify') return <CheckTurn t={t} next={turn.next} />;
  if (kind === 'question') return <Question t={t} />;
  if (kind === 'finding') return <Finding {...turn} turnKey={turn.key} />;
  if (kind === 'draft')
    return (
      <>
        <h2>고친 코드를 아직 적용하지 않았어요.</h2>
        <p className="basis">{last.error}</p>
        <div className="acts">
          <Button kind="primary" onClick={() => open('draft', { run: last.id, id: t.id })}>
            바뀐 부분 보기
          </Button>
        </div>
      </>
    );
  if (kind === 'missing')
    return (
      <>
        <h2>파일을 넣으면 실행할 수 있어요.</h2>
        {(t.missing || []).map((p) => (
          <code className="path" key={p}>
            work/{p}
          </code>
        ))}
      </>
    );
  if (kind === 'review')
    return (
      <>
        <h2>코드 리뷰를 끝내지 못했어요.</h2>
        <p className="basis">{r.error}</p>
        <div className="acts">
          <Button
            kind="primary"
            disabled={busy}
            onClick={() => {
              const targets = d.tasks.filter(
                (x) => x.role === 'implementation' && r.files.some((f) => filesOf(x).includes(f)),
              );
              send({ action: 'review', tasks: ids(targets), stamps: stamp(targets), files: r.files });
            }}
          >
            다시 리뷰
          </Button>
        </div>
      </>
    );
  if (t.sourceChanged && ['unreadable', 'changed'].includes(kind))
    return (
      <>
        <h2>분석한 사양이 바뀌었어요.</h2>
        <p className="basis">현재 사양을 다시 분석한 뒤 작업을 배정하세요.</p>
      </>
    );
  if (kind === 'unreadable')
    return (
      <>
        <h2>결과 기록을 읽을 수 없어요.</h2>
        <p className="basis">작업 폴더의 results/{last?.id}.md를 확인하세요.</p>
      </>
    );
  if (kind === 'changed' && !t.decisionChanged && t.role === 'implementation')
    return (
      <Retry
        t={t}
        title="파일을 직접 고쳤나요?"
        basis={
          reviewing(d, t) ? (
            '이전 내용을 리뷰하고 있어요. 끝나면 확정할 수 있어요.'
          ) : (
            <>
              {(t.edited || []).map((f) => (
                <React.Fragment key={f}>
                  <FileLink file={f} />{' '}
                </React.Fragment>
              ))}
              내용이 마지막 결과와 달라요.
            </>
          )
        }
      >
        <Button
          kind="primary"
          disabled={busy || reviewing(d, t)}
          onClick={() => send({ action: 'ack', tasks: [t.id], stamps: stamp([t]) })}
        >
          이대로 확정
        </Button>
      </Retry>
    );
  if (kind === 'changed')
    return <Retry t={t} title="결정이 바뀌었어요." basis="바뀐 내용으로 다시 실행해야 결과가 맞아요." />;
  if (kind === 'test_failed') {
    const manual = last?.checked?.build === 'failed' || last?.checked?.sil === 'failed';
    return (
      <Retry
        t={t}
        title={manual ? checkedWords(last) : '검증이 실패했어요.'}
        basis={manual ? last.checked.note : last?.report?.evidence}
      />
    );
  }
  if (kind === 'blocked')
    return (
      <Retry
        t={t}
        title={t.blocker || last?.report?.summary || '원인 미확인'}
        basis={
          last?.report?.remaining !== t.blocker && last?.report?.remaining !== '없음'
            ? last?.report?.remaining
            : undefined
        }
        label="지시하고 실행"
      />
    );
  if (kind === 'interrupted')
    return <Retry t={t} title="실행이 중간에 끊겼어요." basis={last?.error} label="이어서 실행" />;
  return <Retry t={t} title="실행하지 못했어요." basis={last?.error} />;
}
export function Turn({ turn, showName = false, more }) {
  const { go } = useApp();
  return (
    <section
      className={'turn' + (turn.fault || faults.includes(turn.kind) ? ' fault' : '')}
      aria-label={turn.t.module + ' ' + turn.label}
    >
      <header>
        <span className="lamp" aria-hidden="true" />
        {showName && (
          <button className="link" onClick={() => go(turn.t.id)}>
            {turn.t.module}
          </button>
        )}
        <span>{turn.label}</span>
        {more}
      </header>
      <Body turn={turn} />
    </section>
  );
}
