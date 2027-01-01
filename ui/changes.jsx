import React, { useEffect, useRef, useState } from 'react';
import { useApp, Button, areaName, areaPage, specOf, threadsOf } from './common.jsx';
import { Marked, Wording } from './wording.jsx';
import { Modules, AskOwner } from './modules.jsx';
import { useCopy } from './answers.jsx';

const kinds = {
  changed: '바뀜',
  added: '추가',
  removed: '삭제',
  struck: '취소선으로 삭제',
  figure: '그림',
};
const place = (i) =>
  i.old_page && i.page && i.old_page !== i.page
    ? '이전 ' + i.old_page + '쪽, 지금 ' + i.page + '쪽'
    : (i.page || i.old_page) + '쪽';

/** The original pages, drawn on request. */
export function Pages({ area, item }) {
  const { readLocal } = useApp();
  const [images, set] = useState({});
  const [wide, widen] = useState(false);
  const sides = [
    ['old', '이전', item.old_page],
    ['new', '지금', item.page],
  ].filter((x) => x[2]);
  useEffect(() => {
    let live = true;
    for (const [side, , page] of sides)
      readLocal('page', { area, side, page })
        .then((v) => live && set((all) => ({ ...all, [side]: v })))
        .catch((e) => live && set((all) => ({ ...all, [side]: { error: e.message } })));
    return () => {
      live = false;
    };
  }, []);
  return (
    <div className={wide ? 'sheets wide' : 'sheets'}>
      {sides.map(([side, name, page]) => (
        <figure key={side}>
          <figcaption>
            {name} {page}쪽
          </figcaption>
          {images[side]?.image ? (
            <button
              aria-label={name + ' ' + page + '쪽 ' + (wide ? '작게' : '크게') + ' 보기'}
              onClick={() => widen(!wide)}
            >
              <img src={images[side].image} alt="" />
            </button>
          ) : (
            <p className={images[side]?.error ? 'bad' : 'quiet'}>
              {images[side]?.error || '쪽을 그리고 있어요.'}
            </p>
          )}
        </figure>
      ))}
    </div>
  );
}
/** What the comparison could not settle by itself. */
function Doubts({ data }) {
  const rest = data.drawings?.unchecked || [];
  return (
    <>
      {data.unsure.length > 0 && (
        <p className="doubt">
          취소선을 확실히 읽지 못한 쪽이 있어요. 원본에서 확인하세요: {ranges(data.unsure)}쪽
        </p>
      )}
      {rest.length > 0 && (
        <p className="quiet">글자가 바뀐 쪽의 그림은 비교하지 않았어요: {ranges(rest)}쪽</p>
      )}
    </>
  );
}
const ranges = (list) => {
  const out = [];
  for (const n of list) {
    const last = out.at(-1);
    if (last && last[1] === n - 1) last[1] = n;
    else out.push([n, n]);
  }
  const text = out.slice(0, 12).map(([a, b]) => (a === b ? a : a + '~' + b));
  return text.join(', ') + (out.length > 12 ? ' 등' : '');
};

function ModuleList({ study, data, area, modules, choose, setAside }) {
  return (
    <Modules
      data={study}
      area={area}
      picked={modules}
      pick={choose}
      Pages={Pages}
      pdf={data?.pdf}
      onRestore={(name) => setAside(false, [name])}
    />
  );
}
/** Every difference between two documents, and who has taken it. Nothing here comes from a model. */
export function Changes({ area }) {
  const { d, send, go, open, readLocal, busy, online } = useApp();
  const spec = specOf(d, area);
  const [data, setData] = useState(null);
  const [problem, fail] = useState('');
  const [reading, read] = useState(null);
  const [study, analyze] = useState(null);
  const [unsplit, explain] = useState('');
  const [view, show] = useState('');
  const [picked, pick] = useState([]);
  const [modules, choose] = useState([]);
  const [opened, look] = useState([]);
  const name = areaName(d, area);
  const turn = useRef(0);
  const load = async () => {
    const mine = ++turn.current;
    read({});
    fail('');
    try {
      const compare = async () => {
        let v;
        do {
          v = await readLocal('spec', { area });
          if (turn.current !== mine) return null;
          if (v.reading) read(v.reading);
        } while (v.reading);
        return v;
      };
      const pair = spec.state !== 'alone';
      if (pair && !(await compare())) return;
      // Dividing by module may fail on a document that the plain comparison can still show.
      let split = null,
        reason = '';
      try {
        read({ split: true });
        split = await readLocal('study', { area, op: 'read' });
      } catch (e) {
        reason = e.message;
      }
      if (turn.current !== mine) return;
      const v = pair ? await compare() : null;
      if (turn.current !== mine) return;
      if (!pair && !split?.modules.length) throw Error(reason || '사양에서 모듈을 찾지 못했어요.');
      setData(v);
      analyze(split?.modules.length ? split : null);
      explain(reason);
    } catch (e) {
      if (turn.current !== mine) return;
      setData(null);
      analyze(null);
      fail(e.message);
    }
    read(null);
  };
  useEffect(() => () => void turn.current++, []);
  // Counts change when a thread takes a change, or when a document is replaced.
  useEffect(() => {
    if (['read', 'unread', 'alone'].includes(spec?.state)) load();
    else {
      setData(null);
      analyze(null);
    }
  }, [JSON.stringify(spec), threadsOf(d, area).length]);
  // A change that a module accounts for is shown there and nowhere else.
  const items = (data?.items || []).filter((i) => !study || !i.requirements);
  const group = (i) => (i.tasks.length ? 'taken' : i.skipped ? 'skipped' : 'left');
  const count = (k) => items.filter((i) => group(i) === k).length;
  const views = {
    ...(study ? { modules: '모듈별' } : {}),
    left: study ? '그 밖의 변경' : '남은 것',
    taken: '맡긴 것',
    skipped: '제외한 것',
  };
  const tabs = Object.keys(views).filter((k) => !study || k === 'modules' || count(k));
  const tab = tabs.includes(view) ? view : tabs[0];
  const shown = items.filter((i) => group(i) === tab);
  const free = study?.modules.filter((x) => {
    const s = study.coverage?.[x.name];
    return !s?.skipped && (!s?.tasks.length || s.left.length);
  });
  const ready = modules.filter((n) => free?.some((x) => x.name === n));
  const waiting = free?.filter((x) => study.comparison !== 'available' || x.changes.length).length;
  const setAside = async (off, list) => {
    if (await send({ action: 'skipChanges', area, id: data.id, modules: list, off })) {
      choose([]);
      await load();
    }
  };
  const chosen = picked.filter((n) => items.some((i) => i.n === n && group(i) === 'left'));
  const split = async () => {
    const text = '변경 ' + chosen.join(', ') + '을 작업으로 나눠줘';
    if (await send({ action: 'chat', text, tasks: [], area }, { silent: true })) go(areaPage(area));
  };
  const copy = useCopy();
  const mark = async (off, list) => {
    if (await send({ action: 'skipChanges', area, id: data.id, items: list, off })) pick([]);
  };
  return (
    <>
      <div className="scroll">
        <div className="column">
          <p className="crumb">
            <button className="link" onClick={() => go(areaPage(area))}>
              {name}
            </button>{' '}
            코디네이터
          </p>
          <h1 className="pageTitle">
            {data
              ? name + ' ' + data.from + '에서 ' + data.to + '으로'
              : name + (study ? ' ' + study.to : ' 사양')}
          </h1>
          {(!spec || spec.state === 'missing') && (
            <div className="howto">
              <p>
                {!spec
                  ? '현황에서 사양 버전을 먼저 적어 주세요.'
                  : name + ' ' + spec.to + ' 사양을 찾지 못했어요.'}
              </p>
              {spec && (
                <>
                  <p>
                    <code>{spec.want}</code> 자리에 넣거나, 사양이 다른 폴더에 있으면 사내 AI에게 연결을
                    맡기세요.
                  </p>
                  <Button kind="primary" onClick={() => copy(spec.ask, '사내 AI에게 붙여 넣으세요.')}>
                    사내 AI에게 맡길 말 복사
                  </Button>
                </>
              )}
            </div>
          )}
          {reading && !data && !study && (
            <p className="quiet" role="status">
              <span className="turning" aria-hidden="true" />{' '}
              {reading.split ? '모듈별로 나누고 있어요.' : '두 문서의 글자, 취소선, 그림을 읽고 있어요.'}
              {reading.total > 0 && ' ' + reading.done + '/' + reading.total + '쪽'}
            </p>
          )}
          {problem && (
            <p className="bad" role="alert">
              {problem}{' '}
              <button className="link" onClick={load}>
                다시 읽기
              </button>
            </p>
          )}
          {study && (
            <p className="specHead">
              <span>
                {waiting ? '모듈 ' + waiting + '개에 맡길 일이 남았어요.' : '맡길 모듈이 남지 않았어요.'}
                {!data && ' 이전 버전 PDF가 없어 바뀐 곳은 알 수 없어요.'}
              </span>
              <AskOwner data={study} />
            </p>
          )}
          {data && !study && (
            <p className="quiet">
              모듈별로 나누지 못해 바뀐 곳을 차례로 보여 드려요.{unsplit && ' ' + unsplit}
            </p>
          )}
          {study && tab === 'modules' && tabs.length < 2 && (
            <ModuleList {...{ study, data, area, modules, choose, setAside }} />
          )}
          {data && (
            <>
              <p className="quiet">
                {data.pages[0]}쪽과 {data.pages[1]}쪽을 비교했어요.
                {!data.pdf && ' 그림 속 변경은 나오지 않아요.'}
                {data.blank.length > 0 && ' 글자가 없는 쪽: ' + data.blank.slice(0, 12).join(', ') + '.'}
              </p>
              <Doubts data={data} />
              {tabs.length > 1 && (
                <div className="tabs">
                  {tabs.map((k) => (
                    <button key={k} aria-pressed={k === tab} onClick={() => show(k)}>
                      {views[k]} {k === 'modules' ? waiting : count(k)}
                    </button>
                  ))}
                  {tab === 'left' && shown.length > 1 && (
                    <button
                      className="all"
                      onClick={() => pick(chosen.length === shown.length ? [] : shown.map((i) => i.n))}
                    >
                      {chosen.length === shown.length ? '모두 해제' : '모두 고르기'}
                    </button>
                  )}
                </div>
              )}
              {study && tab === 'modules' && tabs.length > 1 && (
                <ModuleList {...{ study, data, area, modules, choose, setAside }} />
              )}
              {tab !== 'modules' && !shown.length && (
                <p className="quiet">
                  {tab === 'left'
                    ? items.length
                      ? '남은 변경이 없어요.'
                      : '바뀐 곳이 없어요.'
                    : '아직 없어요.'}
                </p>
              )}
              <ul className="changes">
                {shown.map((i) => (
                  <li key={i.n}>
                    <header>
                      <label>
                        {tab === 'left' && (
                          <input
                            type="checkbox"
                            checked={chosen.includes(i.n)}
                            onChange={() =>
                              pick(
                                chosen.includes(i.n)
                                  ? chosen.filter((n) => n !== i.n)
                                  : [...chosen, i.n],
                              )
                            }
                          />
                        )}
                        <b>
                          변경 {i.n}. {i.heading ? <Marked text={i.heading} /> : '제목 없음'}
                        </b>
                      </label>
                      <span>
                        {kinds[i.kind]}, {place(i)}
                      </span>
                    </header>
                    {i.before && (
                      <p className="near">
                        <Marked text={i.before} />
                      </p>
                    )}
                    {i.kind === 'struck' ? (
                      <p className="struck">
                        <Marked text={i.new} />
                      </p>
                    ) : (
                      <Wording before={i.old} after={i.new} />
                    )}
                    {i.kind === 'figure' && (
                      <p className="near">글자는 같고 그림이 달라졌어요. 원본에서 확인하세요.</p>
                    )}
                    {data.pdf &&
                      (opened.includes(i.n) ? (
                        <Pages area={area} item={i} />
                      ) : (
                        <button className="link sheetLink" onClick={() => look([...opened, i.n])}>
                          원본 쪽 보기
                        </button>
                      ))}
                    {i.tasks.length > 0 && (
                      <p className="takers">
                        {i.tasks.map((id) => (
                          <button key={id} className="link" onClick={() => go(id)}>
                            {d.tasks.find((t) => t.id === id)?.module || id}
                          </button>
                        ))}
                        에서 맡았어요.
                      </p>
                    )}
                    {tab === 'skipped' && (
                      <button className="link" onClick={() => mark(false, [i.n])}>
                        남은 것으로 되돌리기
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            </>
          )}
        </div>
      </div>
      {tab === 'modules' && ready.length > 0 && (
        <div className="dock">
          <div className="column picked">
            <span>{ready.length}개 골랐어요.</span>
            {data && (
              <Button disabled={busy} onClick={() => setAside(true, ready)}>
                작업 필요 없음
              </Button>
            )}
            <Button
              kind="primary"
              disabled={busy || !online}
              onClick={() => open('assign', { data: study, area, modules: ready })}
            >
              모듈 {ready.length}개 배정
            </Button>
          </div>
        </div>
      )}
      {tab !== 'modules' && chosen.length > 0 && (
        <div className="dock">
          <div className="column picked">
            <span>{chosen.length}건 골랐어요.</span>
            <Button disabled={busy} onClick={() => mark(true, chosen)}>
              작업 필요 없음
            </Button>
            <Button kind="primary" disabled={busy || !online} onClick={split}>
              작업으로 나누기
            </Button>
          </div>
        </div>
      )}
    </>
  );
}
