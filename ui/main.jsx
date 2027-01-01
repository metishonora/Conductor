import React, { useState, useEffect, useRef, useCallback, useMemo } from 'react';
import { createRoot } from 'react-dom/client';
import { Menu, X } from 'lucide-react';
import {
  Context,
  useApp,
  Button,
  turns,
  distinctTurns,
  groups,
  standing,
  active,
  waiting,
  stamp,
  ids,
  repeated,
  featureOf,
  areaOf,
  areaName,
  areaPage,
  areasOf,
  threadsOf,
  day,
} from './common.jsx';
import { Coordinator } from './coordinator.jsx';
import { useTaskDrafts } from './taskDrafts.jsx';
import { Thread } from './thread.jsx';
import { Board } from './board.jsx';
import { Changes } from './changes.jsx';
import { Roles } from './roles.jsx';
import { Links } from './verify.jsx';
import Dialogs from './dialogs.jsx';
import { useAlerts, AlertSwitch } from './alerts.jsx';

const initial = JSON.parse(document.getElementById('data').textContent);
const token = initial.token,
  interactive = !!token;
delete initial.token;
document.getElementById('data').remove();
const headers = { 'Content-Type': 'application/json', 'X-Conductor': token };
async function readLocal(kind, body, signal) {
  const reply = await fetch('/api/' + kind, {
    method: 'POST',
    headers,
    body: JSON.stringify(body),
    signal,
    cache: 'no-store',
  });
  const result = await reply.json();
  if (!reply.ok) throw Error(result.error || '다시 시도하세요.');
  return result;
}
// Unsent text and skipped review notes belong to this browser, not to the shared record.
const box = (area, key) => ({
  get(fallback) {
    try {
      return JSON.parse(area.getItem(key)) ?? fallback;
    } catch {
      return fallback;
    }
  },
  set(value) {
    try {
      area.setItem(key, JSON.stringify(value));
    } catch {}
  },
});
const kept = box(window.sessionStorage, 'conductor-text-' + initial.workspace);
const passed = box(window.localStorage, 'conductor-skip-' + initial.workspace);
const randomKey = () =>
  Array.from(crypto.getRandomValues(new Uint8Array(14)), (v) => v.toString(16).padStart(2, '0')).join(
    '',
  );
const route = () => decodeURIComponent(location.hash.slice(1));

function Tree({ area }) {
  const { d, mine, page, go } = useApp();
  const all = threadsOf(d, area).map((t) => standing(d, t, mine));
  const rows = all.filter((r) => !r.past || r.t.id === page);
  if (!rows.length) return null;
  return (
    <div className="tree">
      {groups.map((title, i) => {
        const list = rows.filter((r) => r.group === i);
        return (
          list.length > 0 && (
            <section key={title} className={i === 0 ? 'mineGroup' : ''}>
              <h2>{title}</h2>
              {list.map(({ t, note, fault }) => (
                <button
                  key={t.id}
                  className={fault ? 'fault' : ''}
                  aria-current={page === t.id ? 'page' : undefined}
                  onClick={() => go(t.id)}
                >
                  {i === 0 && <span className="lamp" aria-hidden="true" />}
                  {i === 1 && note !== '차례 기다림' && <span className="turning" aria-hidden="true" />}
                  <span className="name">
                    {t.module}
                    {repeated(d, t) && <small>{featureOf(d, t)}</small>}
                  </span>
                  {note && <span className="note">{note}</span>}
                </button>
              ))}
            </section>
          )
        );
      })}
    </div>
  );
}
function Sidebar() {
  const { d, mine, inbox, page, area, go, open, interactive, menu } = useApp();
  const here = (name) => (page === name ? 'page' : undefined);
  const list = areasOf(d);
  return (
    <aside className={'side' + (menu ? ' shown' : '')}>
      <p className="project">
        {d.project} {d.release}
      </p>
      <button aria-current={here('~board')} onClick={() => go('~board')}>
        현황
      </button>
      <nav aria-label="코디네이터와 스레드">
        {list.map((key) => {
          const own = inbox.filter((x) => areaOf(d, x.t) === key);
          const waitingFor = new Set(own.map((x) => x.t.id)).size;
          const busyNow = threadsOf(d, key).some((t) => standing(d, t, mine).group === 1);
          const open = key === area;
          return (
            <div key={key} className="lead">
              <button
                className="home"
                aria-current={here(areaPage(key)) || here(areaPage(key) + '/changes')}
                onClick={() => go(areaPage(key))}
              >
                <span className="name">{areaName(d, key)}</span>
                {!open && busyNow && <span className="turning" role="img" aria-label="진행 중" />}
                {!open && waitingFor > 0 && <span className="note lit">내 차례 {waitingFor}</span>}
              </button>
              {open && <Tree area={key} />}
            </div>
          );
        })}
        {interactive && (
          <button className="addLead" onClick={() => open('area')}>
            코디네이터 추가
          </button>
        )}
      </nav>
      <div className="tools">
        {interactive && (
          <button aria-current={here('~roles')} onClick={() => go('~roles')}>
            역할과 지침
          </button>
        )}
        {interactive && (
          <button aria-current={here('~links')} onClick={() => go('~links')}>
            사내 환경 연결
          </button>
        )}
        <button onClick={() => open('decisions')}>결정</button>
        {interactive && <button onClick={() => open('plan', { area })}>작업 직접 추가</button>}
        <AlertSwitch />
        {interactive && <button onClick={() => open('shutdown')}>끄기</button>}
      </div>
    </aside>
  );
}

function App() {
  const [d, setData] = useState(initial);
  const [hash, setHash] = useState(route);
  const [online, setOnline] = useState(interactive),
    [offReason, reason] = useState(''),
    [off, shutdown] = useState(false);
  const [modal, setModal] = useState(null),
    [modalError, fail] = useState(''),
    [busy, setBusy] = useState(false);
  // One unsent message per coordinator. Earlier versions kept a single string.
  const [said, setSaid] = useState(() => {
    const v = interactive ? kept.get({}) : {};
    return typeof v === 'string' ? { '': v } : v;
  });
  const taskDrafts = useTaskDrafts(interactive ? initial.workspace : null);
  const [skipped, setSkipped] = useState(() => passed.get([]));
  const [toast, notify] = useState(null);
  const [menu, setMenu] = useState(false);
  const refs = useRef({ seq: 0, etag: null, pending: false, posting: false, off: false, data: initial });
  const task = d.tasks.find((t) => t.id === hash);
  const leads = areasOf(d);
  const asked = hash.startsWith('~') ? hash.slice(1) : hash;
  const page = task
    ? task.id
    : hash === '~board' || (['~roles', '~links'].includes(hash) && interactive)
      ? hash
      : leads.includes(asked)
        ? areaPage(asked)
        : interactive && asked.endsWith('/changes') && leads.includes(asked.split('/')[0])
          ? hash
          : '~board';
  const changes = page.endsWith('/changes');
  // The coordinator whose threads stay open in the list while looking at something else.
  const lead = task ? areaOf(d, task) : page.startsWith('~') ? page.slice(1).split('/')[0] : page;
  const [area, stay] = useState(lead);
  useEffect(() => {
    if (leads.includes(lead)) stay(lead);
  }, [lead]);
  const title =
    task?.module ||
    { '~board': '현황', '~roles': '역할과 지침', '~links': '사내 환경 연결' }[page] ||
    areaName(d, lead);
  const mine = useMemo(() => turns(d, skipped), [d, skipped]);
  const inbox = useMemo(() => distinctTurns(mine), [mine]);

  useEffect(() => {
    if (interactive) kept.set(said);
  }, [said]);
  useEffect(() => passed.set(skipped), [skipped]);
  useEffect(() => {
    document.title =
      (inbox.length ? '(' + inbox.length + ') ' : '') + (task?.module || d.project) + ' - Conductor';
  }, [inbox.length, task?.module, d.project]);
  useEffect(() => {
    const listen = () => setHash(route());
    window.addEventListener('hashchange', listen);
    return () => window.removeEventListener('hashchange', listen);
  }, []);
  useEffect(() => {
    if (!toast) return;
    const timer = setTimeout(() => notify(null), toast.error ? 8000 : 2600);
    return () => clearTimeout(timer);
  }, [toast]);

  const refresh = useCallback(async (force = false) => {
    const r = refs.current;
    if (!interactive || r.off || (!force && (r.pending || r.posting))) return r.data;
    const seq = ++r.seq;
    r.pending = true;
    const abort = new AbortController(),
      timer = setTimeout(() => abort.abort(), 6000);
    try {
      const reply = await fetch('/api/state', {
        headers: { 'X-Conductor': token, ...(r.etag && !force ? { 'If-None-Match': r.etag } : {}) },
        signal: abort.signal,
        cache: 'no-store',
      });
      const data = reply.status === 304 ? null : await reply.json();
      if (seq !== r.seq) return r.data;
      if (!reply.ok && reply.status !== 304)
        throw Error(data?.error || '로컬 서버에 다시 연결하고 있어요.');
      if (data) {
        r.etag = reply.headers.get('ETag');
        r.data = data;
        setData(data);
      }
      setOnline(true);
    } catch (e) {
      if (seq === r.seq) {
        setOnline(false);
        reason(
          e instanceof TypeError || e.name === 'AbortError'
            ? '연결이 끊겼어요. 마지막으로 확인한 내용이에요.'
            : e.message,
        );
      }
    } finally {
      clearTimeout(timer);
      if (seq === r.seq) r.pending = false;
    }
    return r.data;
  }, []);
  const lively =
    active(d).length ||
    waiting(d).length ||
    d.tasks.some((t) => t.checks?.next?.busy || t.checks?.next?.do) ||
    d.messages?.some((m) => ['queued', 'running'].includes(m.state));
  useEffect(() => {
    if (!interactive || off) return;
    const update = () => refresh();
    const timer = setInterval(update, lively ? 600 : 1600);
    window.addEventListener('focus', update);
    return () => {
      clearInterval(timer);
      window.removeEventListener('focus', update);
    };
  }, [lively, off, refresh]);

  const go = (id) => {
    setMenu(false);
    location.hash = id;
    setHash(id);
  };
  useAlerts(interactive ? inbox : null, go);
  const close = () => {
    fail('');
    setModal(null);
  };
  const open = (type, extra = {}) => {
    fail('');
    setMenu(false);
    setModal({ type, ...extra, key: randomKey() });
  };
  const skip = (key) => setSkipped((v) => [...v, key].slice(-500));

  /** Resolves to the state after the action, or false. */
  async function send(body, opts = {}) {
    const r = refs.current;
    if (!interactive || r.off || r.posting) return false;
    r.posting = true;
    setBusy(true);
    fail('');
    const abort = new AbortController(),
      timer = setTimeout(() => abort.abort(), 18000);
    try {
      const reply = await fetch('/api/action', {
        method: 'POST',
        headers,
        body: JSON.stringify({ ...body, nonce: opts.nonce || randomKey() }),
        signal: abort.signal,
      });
      const data = await reply.json();
      if (!reply.ok) throw Error(data.error || '요청을 처리할 수 없습니다.');
      if (body.action === 'shutdown') {
        r.off = true;
        shutdown(true);
        return r.data;
      }
      const next = await refresh(true);
      if (
        !opts.silent &&
        ['settings', 'guide', 'release', 'ack', 'review', 'applyDraft', 'discardDraft'].includes(
          body.action,
        )
      )
        notify({ text: data.message });
      return next;
    } catch (e) {
      const text =
        e instanceof TypeError || e.name === 'AbortError'
          ? '응답을 받지 못했어요. 다시 보내기 전에 목록에서 상태를 확인하세요.'
          : e.message;
      if (modal) fail(text);
      else notify({ text, error: true });
      await refresh(true);
      return false;
    } finally {
      clearTimeout(timer);
      setBusy(false);
      r.posting = false;
    }
  }
  const run = (tasks, { instruction = '', briefs, profile = {}, fresh = false, fix } = {}) =>
    tasks.length > 0 &&
    send(
      {
        action: 'run',
        tasks: ids(tasks),
        stamps: stamp(tasks),
        instruction: instruction.trim(),
        profile,
        fresh,
        ...(fix ? { fix } : {}),
        ...(briefs ? { briefs } : {}),
      },
      { silent: true },
    );

  if (off)
    return (
      <main className="gone">
        <h1>Conductor를 껐어요.</h1>
        <p>
          {d.mode === 'demo'
            ? '다시 쓰려면 start.py를 실행하세요.'
            : '다시 쓰려면 사내 실행 명령으로 여세요.'}
        </p>
      </main>
    );
  const value = {
    d,
    mine,
    inbox,
    page,
    go,
    open,
    close,
    send,
    run,
    skip,
    skipped,
    restore: (key) => setSkipped((v) => v.filter((k) => k !== key)),
    ...taskDrafts,
    readLocal,
    notify,
    interactive,
    online,
    busy,
    modal,
    modalError,
    said,
    setSaid,
    area,
    menu,
  };
  return (
    <Context.Provider value={value}>
      <div className="app">
        <Sidebar />
        {menu && <button className="veil" aria-label="목록 닫기" onClick={() => setMenu(false)} />}
        <main>
          <div className="top">
            <button
              className="icon"
              aria-label={menu ? '목록 닫기' : '작업 목록'}
              aria-expanded={menu}
              onClick={() => setMenu(!menu)}
            >
              {menu ? <X size={20} /> : <Menu size={20} />}
            </button>
            <span>{title}</span>
            {inbox.length > 0 && <span className="note">내 차례 {inbox.length}</span>}
          </div>
          {!interactive && (
            <p className="strip">{day(d.time)}에 저장한 화면이에요. 보기만 할 수 있어요.</p>
          )}
          {interactive && d.mode === 'demo' && (
            <p className="strip">연습 모드예요. 실제 모델과 코드는 쓰지 않아요.</p>
          )}
          {interactive && !online && (
            <p className="strip alarm" role="alert">
              {offReason} <Button onClick={() => location.reload()}>다시 연결</Button>
            </p>
          )}
          {d.errors.map((e, i) => (
            <p className="strip alarm" key={i} role="alert">
              {e}
            </p>
          ))}
          {task ? (
            <Thread key={task.id} t={task} />
          ) : page === '~board' ? (
            <Board />
          ) : page === '~roles' ? (
            <Roles />
          ) : page === '~links' ? (
            <Links />
          ) : changes ? (
            <Changes key={page} area={lead} />
          ) : (
            <Coordinator key={page} area={lead} />
          )}
        </main>
      </div>
      <Dialogs key={modal?.key || 'none'} />
      <div className="toastArea" role="status" aria-live="polite">
        {toast && <p className={toast.error ? 'alarm' : ''}>{toast.text}</p>}
      </div>
    </Context.Provider>
  );
}
createRoot(document.getElementById('app')).render(<App />);
