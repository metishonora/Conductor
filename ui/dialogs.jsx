import React, { useState } from 'react';
import { Plan, Draft, DiscardPlan } from './planning.jsx';
import {
  useApp,
  Modal,
  Button,
  ConfirmButtons,
  ProfilePicker,
  roles,
  names,
  day,
  stamp,
  active,
  waiting,
} from './common.jsx';
import { Reach } from './turn.jsx';

function Decide({ m }) {
  const { d, send, close } = useApp();
  const [answer, setAnswer] = useState('');
  const [source, setSource] = useState('');
  const [chosen, choose] = useState(m.ids || []);
  const old = m.replaces;
  return (
    <Modal
      title={old ? '결정 바꾸기' : '결정 추가'}
      sub={old ? '지금: ' + old.answer : '한 번 적으면 고른 작업에 모두 전달돼요.'}
      foot={
        <ConfirmButtons
          title="저장"
          disabled={!answer.trim() || !source.trim() || !chosen.length}
          submit={async () => {
            const targets = d.tasks.filter((t) => chosen.includes(t.id));
            if (
              await send({
                action: 'decide',
                tasks: chosen,
                stamps: stamp(targets),
                answer,
                source,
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
        <input
          type="text"
          aria-label="근거"
          placeholder="근거 (예: 담당자 메일, 사양서 p.41)"
          maxLength={3000}
          value={source}
          onChange={(e) => setSource(e.target.value)}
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
                <p>{x.source}</p>
                <p>
                  {names(d, x.tasks)}에 전달, {day(x.time)}
                </p>
                {old && <p>이전 결정: {old.answer}</p>}
              </div>
              {interactive && (
                <Button onClick={() => open('decide', { ids: x.tasks, replaces: x })}>바꾸기</Button>
              )}
            </li>
          );
        })}
      </ul>
    </Modal>
  );
}
function Settings() {
  const { d, send, busy, close } = useApp();
  const cfg = d.profiles || {};
  const [draft, change] = useState(null);
  const entries = draft?.entries || cfg.saved || {};
  const save = async (roles) => {
    if (await send({ action: 'settings', version: draft?.version || d.settingsVersion, roles })) close();
  };
  return (
    <Modal
      title="모델 설정"
      sub="다음에 실행하는 작업부터 적용돼요."
      foot={
        <>
          {Object.keys(cfg.saved || {}).length > 0 && (
            <Button kind="text" disabled={busy} onClick={() => save({})}>
              처음 설정으로
            </Button>
          )}
          <span className="spacer" />
          <ConfirmButtons title="저장" disabled={!draft} submit={() => save(entries)} />
        </>
      }
    >
      <div className="settings">
        {Object.keys(roles).map((role) => (
          <div key={role}>
            <span>{roles[role]}</span>
            <ProfilePicker
              role={role}
              base={cfg.roles?.[role]}
              value={entries[role] || {}}
              onChange={(v) => {
                const base = cfg.roles?.[role];
                change({
                  version: draft?.version || d.settingsVersion,
                  entries: {
                    ...entries,
                    [role]: { model: v.model || base?.alias, effort: v.effort || base?.effort },
                  },
                });
              }}
            />
          </div>
        ))}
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
    decisions: Decisions,
    settings: Settings,
    shutdown: Shutdown,
  }[m.type];
  return View ? <View m={m} /> : null;
}
