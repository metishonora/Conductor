import React, { useEffect, useState } from 'react';
import {
  useApp,
  Button,
  Modal,
  ConfirmButtons,
  modelName,
  withModel,
  stamp,
  steps,
  time,
  day,
} from './common.jsx';
import { Requirement, useCopy } from './answers.jsx';
import { Working } from './thread.jsx';

const scripts = ['build', 'sil', 't32'];
/** Records as entries of the conversation. A build and the SIL run after it are one report. */
export function checkTalk(records = []) {
  const talk = [];
  for (const r of records) {
    const last = talk.at(-1);
    const joins = last && last.run === r.run && r.kind === 'sil' && last.list.at(-1).kind === 'build';
    if (joins) last.list.push(r);
    else talk.push({ id: r.id, started: r.started, run: r.run, state: r.state, list: [r] });
  }
  return talk;
}
const spent = (s) => (s >= 60 ? Math.round(s / 60) + '분' : s + '초');
function Needs({ t, id }) {
  return t.basis ? <Requirement study={t.basis.study} id={id} /> : id === t.id ? null : id;
}
function outcome(r) {
  if (r.state === 'stale') return '도는 동안 코드가 바뀌어 쓰지 않았어요.';
  if (r.error) return r.error;
  if (r.total)
    return 'TC ' + r.total + '건 ' + (r.good === r.total ? '모두 통과' : '중 ' + r.good + '건 통과');
  return r.state === 'failed' ? '실패' : '통과';
}
function Writing({ r, t }) {
  const { open, interactive } = useApp();
  return (
    <div className="report">
      <p className="who">
        {r.kind === 'tc' ? 'SIL TC 작성' : 'T32 시나리오 작성'}
        {r.requested && ', ' + withModel(r.requested)}{' '}
        <time title={day(r.started)}>{time(r.started)}</time>
      </p>
      {r.state === 'running' ? (
        <Working
          r={r}
          text={r.kind === 'tc' ? '사양을 보고 TC를 쓰고 있어요.' : '시나리오를 쓰고 있어요.'}
        />
      ) : r.state !== 'done' ? (
        <p className={r.state === 'error' ? 'bad' : ''}>{r.error || r.summary}</p>
      ) : (
        <>
          <p>
            {r.kind === 'tc'
              ? '요구사항 ' + r.covered + '건에 TC ' + r.cases + '건을 썼어요.'
              : '시험 ' + r.cases + '건의 시나리오를 썼어요.'}
          </p>
          {r.left?.length > 0 && (
            <>
              <p>SIL로 확인할 수 없는 요구사항 {r.left.length}건</p>
              <ul className="left">
                {r.left.map((x) => (
                  <li key={x.requirement}>
                    <Needs t={t} id={x.requirement} /> {x.reason}
                  </li>
                ))}
              </ul>
            </>
          )}
          {r.missing?.length > 0 && <p className="bad">TC가 없는 요구사항: {r.missing.join(', ')}</p>}
          {interactive && (
            <Button onClick={() => open('cases', { record: r })}>
              {r.kind === 'tc' ? 'TC' : '시나리오'} 보기
            </Button>
          )}
        </>
      )}
    </div>
  );
}
export function Checks({ list, t }) {
  const { open, interactive } = useApp();
  if (!scripts.includes(list[0].kind)) return <Writing r={list[0]} t={t} />;
  return (
    <div className="report">
      <p className="who">
        {list[0].kind === 't32'
          ? 'T32 시험'
          : list.length > 1 || list[0].kind === 'sil'
            ? '빌드와 SIL'
            : '빌드'}{' '}
        <time title={day(list[0].started)}>{time(list[0].started)}</time>
      </p>
      <ul className="ran">
        {list.map((r) => (
          <li key={r.id}>
            <b>{steps[r.kind]}</b>
            {r.state === 'running' ? (
              <Working r={r} text="돌리고 있어요." />
            ) : (
              <span className={['failed', 'error'].includes(r.state) ? 'bad' : ''}>
                {outcome(r)}
                {r.seconds > 0 && <small>{spent(r.seconds)}</small>}
              </span>
            )}
            {interactive && r.state !== 'running' && (
              <button className="link" onClick={() => open('result', { record: r })}>
                기록
              </button>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
function Failed({ list, t }) {
  return list.slice(0, 3).map((c) => (
    <dl className="failed" key={c.id}>
      <dt>TC</dt>
      <dd>
        {c.id}
        {c.title && ', ' + c.title}
      </dd>
      {c.requirement && c.requirement !== t.id && (
        <>
          <dt>요구사항</dt>
          <dd>
            <Needs t={t} id={c.requirement} />
          </dd>
        </>
      )}
      {c.expected && (
        <>
          <dt>기대</dt>
          <dd>{c.expected}</dd>
        </>
      )}
      {c.actual && (
        <>
          <dt>실제</dt>
          <dd>{c.actual}</dd>
        </>
      )}
      {c.message && (
        <>
          <dt>내용</dt>
          <dd>{c.message}</dd>
        </>
      )}
    </dl>
  ));
}
export function CheckTurn({ t, next }) {
  const { send, open, busy, readLocal } = useApp();
  const copy = useCopy();
  const { turn, kind } = next;
  const r = t.checks.records.find((x) => x.id === next.record);
  const act = (op, extra = {}) =>
    send({
      action: 'verify',
      op,
      kind,
      tasks: [t.id],
      stamps: stamp([t]),
      ...(next.record ? { record: next.record } : {}),
      ...extra,
    });
  const mend = (op) => open('mend', { id: t.id, next, op });
  const name = steps[kind];
  if (turn === 'allow')
    return (
      <>
        <h2>{name} 스크립트를 처음 실행해요.</h2>
        <p className="basis">
          새로 연결했거나 내용이 바뀌었어요. 한 번 확인하면 바뀔 때까지 다시 묻지 않아요.
        </p>
        <div className="acts">
          <Button kind="primary" onClick={() => open('script', { id: t.id, next })}>
            내용 보고 허용하기
          </Button>
        </div>
      </>
    );
  if (turn === 'held')
    return (
      <>
        <h2>{name}부터 이어서 할까요?</h2>
        <div className="acts">
          <Button kind="primary" disabled={busy} onClick={() => act('again')}>
            이어서 하기
          </Button>
        </div>
      </>
    );
  if (turn === 'equip')
    return (
      <>
        <h2>SIL로 확인할 수 없는 시험 {r.cases}건을 실장비에서 해요.</h2>
        <p className="basis">준비할 것: {r.equipment}</p>
        <ol className="scenario">
          {r.steps.map((x, i) => (
            <li key={i}>{x}</li>
          ))}
        </ol>
        <div className="acts">
          <Button kind="primary" disabled={busy} onClick={() => act('equip')}>
            장비를 연결했어요, 시험 시작
          </Button>
          <Button disabled={busy} onClick={() => mend('fixPlan')}>
            시나리오 고치게 하기
          </Button>
          <Button onClick={() => open('cases', { record: r })}>스크립트 보기</Button>
        </div>
      </>
    );
  if (turn === 'failed')
    return (
      <>
        <h2>
          {kind === 'build'
            ? '빌드가 실패했어요.'
            : 'TC ' + r.total + '건 중 ' + (r.total - r.good) + '건이 실패했어요.'}
        </h2>
        {r.message && <p className="basis said">{r.message}</p>}
        <Failed list={r.failed} t={t} />
        {r.total - r.good > 3 && (
          <button className="link" onClick={() => open('result', { record: r })}>
            나머지 {r.total - r.good - 3}건 보기
          </button>
        )}
        <div className="acts">
          <Button kind="primary" disabled={busy} onClick={() => mend('fixCode')}>
            코드 고치게 하기
          </Button>
          {kind !== 'build' && (
            <Button disabled={busy} onClick={() => mend('fixTests')}>
              {kind === 'sil' ? 'TC' : '시나리오'} 고치게 하기
            </Button>
          )}
          <Button disabled={busy} onClick={() => act('again')}>
            {name} 다시 실행
          </Button>
        </div>
      </>
    );
  if (turn === 'blocked')
    return (
      <>
        <h2>{r.summary}</h2>
        {r.remaining !== '없음' && <p className="basis">{r.remaining}</p>}
        <div className="acts">
          {t.checks.records.some((x) => x.run === r.run && x.state === 'failed') && (
            <Button kind="primary" disabled={busy} onClick={() => mend('fixCode')}>
              코드 고치게 하기
            </Button>
          )}
          <Button disabled={busy} onClick={() => mend('fixTests')}>
            {kind === 'tc' ? 'TC' : '시나리오'} 다시 쓰게 하기
          </Button>
        </div>
      </>
    );
  const script = scripts.includes(kind);
  return (
    <>
      <h2>{turn === 'stopped' ? name + '에서 멈췄어요.' : next.error || r.error}</h2>
      {r?.missing?.length > 0 && (
        <p className="basis">
          {r.missing.slice(0, 5).join(', ')}
          {r.missing.length > 5 && ' 외 ' + (r.missing.length - 5) + '건'}
        </p>
      )}
      {(next.code || r?.code) && <p className="basis">코드 {next.code || r.code}</p>}
      <div className="acts">
        {(r || turn === 'stopped') && (
          <Button kind="primary" disabled={busy} onClick={() => act('again')}>
            {name} 다시 실행
          </Button>
        )}
        {script && turn === 'error' && (
          <Button
            kind={r ? '' : 'primary'}
            onClick={async () => {
              const v = await readLocal('verify', r ? { op: 'record', id: r.id } : { op: 'links' });
              copy(v.request, '사내 AI에게 붙여 넣으세요.');
            }}
          >
            사내 AI에게 맡길 말 복사
          </Button>
        )}
        {script && r && <Button onClick={() => open('result', { record: r })}>기록 보기</Button>}
      </div>
    </>
  );
}

function useRead(body) {
  const { readLocal } = useApp();
  const [view, set] = useState(null);
  const [problem, fail] = useState('');
  useEffect(() => {
    readLocal('verify', body).then(set, (e) => fail(e.message));
  }, []);
  return [view, problem];
}
function Files({ files, open = false }) {
  return files.map((f) => (
    <details className="source" key={f.name} open={open}>
      <summary>{f.name}</summary>
      <pre tabIndex={0}>{f.text}</pre>
    </details>
  ));
}
export function Script({ m }) {
  const { d, send, close } = useApp();
  const t = d.tasks.find((x) => x.id === m.id);
  const [view, problem] = useRead({ op: 'script', kind: m.next.kind });
  return (
    <Modal
      wide
      title={steps[m.next.kind] + ' 스크립트'}
      warning={problem}
      foot={
        <ConfirmButtons
          title="실행 허용"
          disabled={!view}
          submit={async () => {
            const body = { action: 'verify', op: 'allow', kind: m.next.kind, seal: view.seal };
            if (await send({ ...body, tasks: [t.id], stamps: stamp([t]) })) close();
          }}
        />
      }
    >
      {view && <Files files={view.files} open />}
    </Modal>
  );
}
function CaseList({ cases, states }) {
  return (
    <ul className="cases">
      {cases.map((c) => (
        <li key={c.id}>
          <b>{c.id}</b>
          <span>
            {c.title}
            {c.state === 'failed' && (
              <small>
                {[c.expected && '기대 ' + c.expected, c.actual && '실제 ' + c.actual, c.message]
                  .filter(Boolean)
                  .join(', ')}
              </small>
            )}
          </span>
          <span className={c.state === 'failed' ? 'bad' : 'quiet'}>
            {states ? { passed: '통과', failed: '실패', skipped: '안 돌림' }[c.state] : c.requirement}
          </span>
        </li>
      ))}
    </ul>
  );
}
export function Cases({ m }) {
  const [view, problem] = useRead({ op: 'record', id: m.record.id });
  return (
    <Modal
      wide
      title={m.record.kind === 'tc' ? 'SIL TC' : 'T32 시나리오'}
      sub={m.record.module}
      warning={problem}
    >
      {view && (
        <>
          <CaseList cases={view.cases} />
          <Files files={view.files} open={view.files.length === 1} />
        </>
      )}
    </Modal>
  );
}
export function Result({ m }) {
  const [view, problem] = useRead({ op: 'record', id: m.record.id });
  const sorted = [...(view?.cases || [])].sort(
    (a, b) => (b.state === 'failed') - (a.state === 'failed'),
  );
  return (
    <Modal wide title={steps[m.record.kind] + ' 기록'} sub={m.record.module} warning={problem}>
      {view && (
        <>
          {sorted.length > 0 && <CaseList cases={sorted} states />}
          {view.log ? (
            <Files files={[{ name: '출력', text: view.log }]} open={!sorted.length} />
          ) : (
            !sorted.length && <p className="quiet">남은 출력이 없어요.</p>
          )}
        </>
      )}
    </Modal>
  );
}
const mending = {
  fixCode: ['코드 고치게 하기', '실패한 내용은 함께 전달돼요.'],
  fixTests: ['TC 고치게 하기', '실패한 내용은 함께 전달돼요. 기대값은 사양에 맞춰요.'],
  fixPlan: ['시나리오 고치게 하기', '무엇을 바꿀지 적어 주세요.'],
};
/** An optional word to whoever mends it. The failure itself goes along. */
export function Mend({ m }) {
  const { d, send, close } = useApp();
  const t = d.tasks.find((x) => x.id === m.id);
  const [text, write] = useState('');
  const [title, sub] = mending[m.op];
  const plan = ['plan', 't32'].includes(m.next.kind) && m.op !== 'fixCode';
  return (
    <Modal
      title={plan ? '시나리오 고치게 하기' : title}
      sub={sub}
      foot={
        <ConfirmButtons
          title="맡기기"
          disabled={m.op === 'fixPlan' && !text.trim()}
          submit={async () => {
            const body = {
              action: 'verify',
              op: m.op === 'fixPlan' ? 'fixTests' : m.op,
              kind: m.next.kind,
              record: m.next.record,
              text: text.trim(),
            };
            if (await send({ ...body, tasks: [t.id], stamps: stamp([t]) })) close();
          }}
        />
      }
    >
      <textarea
        data-focus
        rows={3}
        aria-label="덧붙일 말"
        placeholder={m.op === 'fixPlan' ? '예: 보드 리셋은 빼 주세요.' : '덧붙일 말 (선택)'}
        maxLength={1500}
        value={text}
        onChange={(e) => write(e.target.value)}
      />
    </Modal>
  );
}

/** What this computer has connected. An in-house AI fills it in; the person hands over one message. */
export function Links() {
  const { readLocal } = useApp();
  const copy = useCopy();
  const [view, set] = useState(null);
  const [problem, fail] = useState('');
  const [looking, look] = useState(true);
  const load = () => {
    look(true);
    readLocal('verify', { op: 'links' })
      .then((v) => (set(v), fail('')))
      .catch((e) => fail(e.message))
      .finally(() => look(false));
  };
  useEffect(load, []);
  const words = { O: '연결됨', X: '고칠 것 있음', '-': '연결 전' };
  return (
    <div className="scroll">
      <div className="column">
        <h1>사내 환경 연결</h1>
        <p className="quiet">사내 AI가 이 PC의 폴더와 스크립트를 보고 채워요.</p>
        {problem && (
          <p className="bad" role="alert">
            {problem}
          </p>
        )}
        {view && (
          <ul className="wired">
            {view.rows.map((r) => (
              <li key={r.name}>
                <b>{r.name}</b>
                <span>
                  {r.state !== '-' && r.words}
                  {r.code && <small>코드 {r.code}</small>}
                </span>
                <span className={r.state === 'X' ? 'lit' : 'quiet'}>{words[r.state]}</span>
              </li>
            ))}
          </ul>
        )}
        <div className="acts">
          <Button
            kind={view?.rows.some((r) => r.state !== 'O') ? 'primary' : ''}
            disabled={!view}
            onClick={() => copy(view.request, '사내 AI에게 붙여 넣으세요.')}
          >
            사내 AI에게 맡길 말 복사
          </Button>
          <Button disabled={looking} onClick={load}>
            {looking ? '확인하는 중' : '다시 확인'}
          </Button>
        </div>
      </div>
    </div>
  );
}
