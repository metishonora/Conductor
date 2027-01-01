import React, { useState } from 'react';
import { Check } from './check.jsx';
import { Script, Cases, Result, Mend } from './verify.jsx';
import { Plan, Draft, DiscardPlan, Changed } from './planning.jsx';
import {
  useApp,
  Modal,
  Button,
  ConfirmButtons,
  names,
  day,
  stamp,
  active,
  waiting,
  ANSWERED,
  origin,
} from './common.jsx';
import { Reach } from './turn.jsx';
import { Assign } from './modules.jsx';
import { Answer, RequirementView } from './answers.jsx';

function Decide({ m }) {
  const { d, send, close } = useApp();
  const [answer, setAnswer] = useState('');
  const [chosen, choose] = useState(m.ids || []);
  const old = m.replaces;
  return (
    <Modal
      title={old ? '결정 바꾸기' : '결정 추가'}
      sub={old ? '지금: ' + old.answer : '한 번 적으면 고른 작업에 모두 전달돼요.'}
      foot={
        <ConfirmButtons
          title="저장"
          disabled={!answer.trim() || !chosen.length}
          submit={async () => {
            const targets = d.tasks.filter((t) => chosen.includes(t.id));
            if (
              await send({
                action: 'decide',
                tasks: chosen,
                stamps: stamp(targets),
                answer,
                source: ANSWERED,
                replaces: old?.id,
              })
            )
              close();
          }}
        />
      }
    >
      <div className="stack">
        <textarea
          data-focus
          rows={3}
          aria-label="결정 내용"
          placeholder="정한 내용"
          maxLength={3000}
          value={answer}
          onChange={(e) => setAnswer(e.target.value)}
        />
        <Reach chosen={chosen} onChange={choose} held={old?.tasks} />
      </div>
    </Modal>
  );
}
function Decisions() {
  const { d, open, interactive } = useApp();
  const live = d.decisions.filter((x) => !d.decisions.some((y) => y.replaces === x.id)).reverse();
  return (
    <Modal
      wide
      title="결정"
      sub="정한 내용은 연결된 작업이 실행될 때마다 전달돼요."
      foot={interactive && <Button onClick={() => open('decide')}>결정 추가</Button>}
    >
      {!live.length && <p className="quiet">아직 정한 내용이 없어요.</p>}
      <ul className="decisions">
        {live.map((x) => {
          const old = d.decisions.find((y) => y.id === x.replaces);
          return (
            <li key={x.id}>
              <div>
                <b>{x.answer}</b>
                {origin(x.source) && <p>{x.source}</p>}
                <p>
                  {names(d, x.tasks)}에 전달, {day(x.time)}
                </p>
                {old && <p>이전 결정: {old.answer}</p>}
              </div>
              {interactive && (
                <Button
                  onClick={() =>
                    x.link
                      ? open('answer', { study: x.link.study, question: x.link.question })
                      : open('decide', { ids: x.tasks, replaces: x })
                  }
                >
                  바꾸기
                </Button>
              )}
            </li>
          );
        })}
      </ul>
    </Modal>
  );
}
function Area({ m }) {
  const { d, send, close, go, busy } = useApp();
  const row = d.areas.find((a) => a.id === m.area);
  const [title, name] = useState(row?.title || '');
  const free = d.features.filter((f) => !f.area);
  const [moved, move] = useState([]);
  const empty = row && !threadsOf(d, row.id).length && !d.messages?.some((x) => x.area === row.id);
  return (
    <Modal
      title={row ? row.title + ' 코디네이터' : '코디네이터 추가'}
      sub="사양 문서 하나에 코디네이터 하나를 두세요."
      foot={
        <>
          {empty && (
            <Button
              kind="text"
              disabled={busy}
              onClick={async () => {
                if (await send({ action: 'deleteArea', area: row.id })) {
                  close();
                  go('~board');
                }
              }}
            >
              지우기
            </Button>
          )}
          <span className="spacer" />
          <ConfirmButtons
            title={row ? '저장' : '추가'}
            disabled={!title.trim()}
            submit={async () => {
              const next = await send({
                action: 'area',
                title: title.trim(),
                features: moved,
                ...(row ? { area: row.id } : {}),
              });
              if (!next) return;
              close();
              go('~' + (row?.id || next.areas.at(-1).id));
            }}
          />
        </>
      }
    >
      <div className="stack">
        <label className="field">
          <span>이름</span>
          <input
            type="text"
            data-focus
            placeholder="예: Charge"
            maxLength={60}
            value={title}
            onChange={(e) => name(e.target.value)}
          />
        </label>
        {free.length > 0 && (
          <fieldset className="reach">
            <legend>이 코디네이터로 옮길 기존 작업</legend>
            {free.map((f) => (
              <label key={f.id}>
                <input
                  type="checkbox"
                  checked={moved.includes(f.id)}
                  onChange={() =>
                    move(moved.includes(f.id) ? moved.filter((k) => k !== f.id) : [...moved, f.id])
                  }
                />
                <span>{f.title}</span>
              </label>
            ))}
          </fieldset>
        )}
      </div>
    </Modal>
  );
}
function Release() {
  const { d, send, close } = useApp();
  const [version, set] = useState(d.release);
  return (
    <Modal
      title="사양 버전"
      sub="모든 코디네이터에 함께 적용돼요."
      foot={
        <ConfirmButtons
          title="저장"
          disabled={!version.trim() || version.trim() === d.release}
          submit={async () => (await send({ action: 'release', version: version.trim() })) && close()}
        />
      }
    >
      <div className="stack">
        <input
          type="text"
          data-focus
          aria-label="사양 버전"
          placeholder="예: 4.1.5"
          maxLength={40}
          value={version}
          onChange={(e) => set(e.target.value)}
        />
        {d.release && (
          <p className="quiet">
            새 버전의 사양이 폴더에 있으면 바뀐 곳을 찾을 수 있어요. 앞으로 추가하는 스레드부터 새
            버전으로 표시해요. 이미 끝난 스레드는 접어 두고, 끝나지 않은 스레드는 이전 버전 표시와 함께
            남겨요.
          </p>
        )}
      </div>
    </Modal>
  );
}
function Shutdown() {
  const { d, send, close } = useApp();
  const n = active(d).length,
    q = waiting(d).length;
  return (
    <Modal
      title="Conductor를 끌까요?"
      foot={
        <ConfirmButtons
          title="끄기"
          submit={async () => (await send({ action: 'shutdown' })) && close()}
        />
      }
    >
      <p>
        {n ? '실행 중인 작업 ' + n + '개는 멈춰요. ' : ''}
        {q ? '기다리는 작업 ' + q + '개는 다음에 이어서 진행할 수 있어요. ' : ''}
        대화와 기록은 남아 있어요.
      </p>
    </Modal>
  );
}
export default function Dialogs() {
  const { modal: m } = useApp();
  if (!m) return null;
  const View = {
    plan: Plan,
    discardPlan: DiscardPlan,
    draft: Draft,
    decide: Decide,
    changed: Changed,
    assign: Assign,
    answer: Answer,
    requirement: RequirementView,
    check: Check,
    script: Script,
    cases: Cases,
    result: Result,
    mend: Mend,
    decisions: Decisions,
    area: Area,
    release: Release,
    shutdown: Shutdown,
  }[m.type];
  return View ? <View m={m} /> : null;
}
