import React, { useEffect, useState } from 'react';
import { useApp, Button, ProfilePicker, roles } from './common.jsx';

const tabs = { common: '모든 역할', ...roles };
const about = {
  common: '다섯 역할 모두에게 먼저 전달돼요. 답하는 방식처럼 늘 지켜야 할 것만 적으세요.',
  coordinator: '대화에 답하고, 일을 스레드로 나누고, 스레드마다 지시를 써요. 파일은 고치지 못해요.',
  analysis: '사양을 읽고 정리해요. 파일을 고치지 않는 스레드가 써요.',
  implementation: '코드를 고치는 스레드가 써요. 빌드나 검증 명령도 여기에 적으세요.',
  review: '구현이 끝나면 새 세션에서 코드만 보고 검토해요. 이전 대화는 전달되지 않아요.',
  summary: '결과를 읽기 좋게 줄여요. 파일을 고치지 않는 스레드가 써요.',
};
const LONG = 2500;
const drafts = {}; // Unsaved text survives moving to another screen, not a reload.

export function Roles() {
  const { d, send, busy, online, readLocal } = useApp();
  const [data, setData] = useState(null);
  const [problem, setProblem] = useState('');
  const [key, pick] = useState('common');
  const [, redraw] = useState(0);
  const load = () =>
    readLocal('guides', {})
      .then((v) => {
        setData(v);
        setProblem('');
      })
      .catch((e) => setProblem(e.message));
  useEffect(() => {
    load();
  }, [JSON.stringify(d.guides)]);
  const row = data?.guides.find((g) => g.key === key);
  const draft = drafts[key];
  const text = draft?.text ?? row?.text ?? '';
  const change = (value) => {
    if (value === row.text) delete drafts[key];
    else drafts[key] = { text: value, version: draft?.version || row.version };
    redraw((n) => n + 1);
  };
  const save = async (value) => {
    if (
      await send({ action: 'guide', role: key, text: value, version: draft?.version || row.version })
    ) {
      delete drafts[key];
      await load();
    }
  };
  const areaTab = d.areas.find((a) => a.id === key);
  const tab = areaTab ? areaTab.title : tabs[key];
  const cfg = d.profiles || {};
  const base = cfg.roles?.[key];
  const outdated = draft && row && draft.version !== row.version;
  return (
    <div className="scroll">
      <div className="column roles">
        <h1>역할과 지침</h1>
        <div className="tabs">
          {[...Object.entries(tabs), ...d.areas.map((a) => [a.id, a.title])].map(([k, name]) => (
            <button key={k} aria-pressed={k === key} onClick={() => pick(k)}>
              {name}
              {drafts[k] && <span className="lamp" role="img" aria-label="저장하지 않음" />}
            </button>
          ))}
        </div>
        <p className="quiet">
          {areaTab
            ? tab + ' 코디네이터와 그 스레드, 리뷰에만 전달돼요. 이 사양에서만 지킬 것을 적으세요.'
            : about[key]}
        </p>
        {key !== 'common' && base && (
          <div className="roleModel">
            <span>모델</span>
            <ProfilePicker
              role={key}
              base={base}
              value={cfg.saved?.[key] || {}}
              onChange={(v) =>
                send({
                  action: 'settings',
                  version: d.settingsVersion,
                  roles: {
                    ...cfg.saved,
                    [key]: { model: v.model || base.alias, effort: v.effort || base.effort },
                  },
                })
              }
            />
          </div>
        )}
        {problem && (
          <p className="bad" role="alert">
            {problem}
          </p>
        )}
        {row && (
          <>
            <textarea
              className="guide"
              aria-label={tab + ' 지침'}
              placeholder={areaTab ? '예: 이 사양에서 쓰는 용어, 지켜야 할 규칙' : ''}
              maxLength={data.limit}
              value={text}
              onChange={(e) => change(e.target.value)}
              spellCheck={false}
            />
            {outdated && (
              <p className="bad" role="alert">
                그 사이 파일이 바뀌었어요. 필요한 내용을 복사한 뒤 취소하고 다시 여세요.
              </p>
            )}
            <div className="guideFoot">
              <span className="quiet">
                {text.length.toLocaleString()}자.{' '}
                {text.length > LONG
                  ? '길어졌어요. 꼭 필요한 것만 남겨 보세요.'
                  : draft
                    ? '아직 저장하지 않았어요.'
                    : row.custom
                      ? '직접 고친 지침이에요.'
                      : areaTab
                        ? '아직 적은 지침이 없어요.'
                        : '기본 지침이에요.'}
              </span>
              <span className="acts">
                {draft ? (
                  <Button
                    onClick={() => {
                      delete drafts[key];
                      redraw((n) => n + 1);
                    }}
                  >
                    취소
                  </Button>
                ) : (
                  row.custom && (
                    <Button disabled={busy} onClick={() => save(null)}>
                      {areaTab ? '비우기' : '기본으로 되돌리기'}
                    </Button>
                  )
                )}
                <Button kind="primary" disabled={!draft || busy || !online} onClick={() => save(text)}>
                  저장
                </Button>
              </span>
            </div>
            {row.fixed && (
              <details className="fixed">
                <summary>항상 함께 전달되는 규칙 (고칠 수 없음)</summary>
                <pre>{row.fixed}</pre>
              </details>
            )}
            <p className="quiet">
              작업 폴더의 <code>guides/{key}.md</code>를 직접 고쳐도 돼요.
            </p>
          </>
        )}
      </div>
    </div>
  );
}
