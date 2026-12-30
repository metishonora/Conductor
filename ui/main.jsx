import React, { useState, useEffect, useRef, useCallback } from 'react';
import { createRoot } from 'react-dom/client';
import {
  LayoutDashboard,
  FileCode2,
  NotebookText,
  SlidersHorizontal,
  MessageSquareText,
  Power,
  CircleCheck,
  CircleAlert,
  X,
  Clock3,
  Activity,
} from 'lucide-react';
import { Context, Button, IconButton, Logo, canRun, active, waiting, date } from './common.jsx';
import { Overview, Reviews, Decisions, Settings } from './board.jsx';
import Dialogs from './dialogs.jsx';
import Rail from './rail.jsx';

const initial = JSON.parse(document.getElementById('data').textContent);
const token = initial.token,
  interactive = !!token;
delete initial.token;
document.getElementById('data').remove();
const screens = {
  overview: ['작업 현황', LayoutDashboard, Overview],
  reviews: ['코드 리뷰', FileCode2, Reviews],
  decisions: ['결정 기록', NotebookText, Decisions],
  ...(interactive ? { settings: ['설정', SlidersHorizontal, Settings] } : {}),
};
async function readLocal(kind, body, signal) {
  const reply = await fetch('/api/' + kind, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Conductor': token },
    body: JSON.stringify(body),
    signal,
    cache: 'no-store',
  });
  const result = await reply.json();
  if (!reply.ok) throw Error(result.error || '다시 시도하세요.');
  return result;
}
const storage = 'conductor-draft-' + initial.workspace;
function remembered() {
  try {
    const item = interactive && JSON.parse(sessionStorage.getItem(storage));
    if (
      typeof item?.draft === 'string' &&
      Array.isArray(item.scope) &&
      item.scope.every((k) => initial.tasks.some((t) => t.id === k))
    )
      return item;
  } catch {}
  return { draft: '', scope: [] };
}
const previous = remembered();
const randomKey = () =>
  Array.from(crypto.getRandomValues(new Uint8Array(14)), (v) => v.toString(16).padStart(2, '0')).join(
    '',
  );
const hashScreen = () =>
  Object.hasOwn(screens, location.hash.slice(1)) ? location.hash.slice(1) : 'overview';

function App() {
  const [d, setData] = useState(initial),
    [screen, setScreen] = useState(hashScreen);
  const [online, setOnline] = useState(interactive),
    [offlineReason, reason] = useState(''),
    [off, shutdown] = useState(false);
  const [reviewFocus, targetReview] = useState(null);
  const [registration, setRegistration] = useState(null);
  const [modal, setModal] = useState(null),
    [modalError, fail] = useState(''),
    [busy, setBusy] = useState(false);
  const [selected, setSelected] = useState([]),
    [scope, setScope] = useState(previous.scope),
    [draft, setDraft] = useState(previous.draft);
  const [rail, setRail] = useState(interactive ? 'chat' : 'runs'),
    [mobile, setMobile] = useState(false);
  const [toast, notify] = useState(null),
    [focusKey, focus] = useState(0);
  const refs = useRef({ seq: 0, etag: null, pending: false, posting: false, off: false });
  const main = useRef(null);
  const screenData = screens[screen] || screens.overview,
    Page = screenData[2];
  useEffect(() => {
    if (interactive)
      try {
        if (!draft && !scope.length) sessionStorage.removeItem(storage);
        else sessionStorage.setItem(storage, JSON.stringify({ scope, draft }));
      } catch {}
  }, [draft, scope]);
  useEffect(() => {
    document.title = screenData[0] + ' · ' + d.project + ' — Conductor';
    main.current?.scrollTo(0, 0);
  }, [screen, d.project]);
  useEffect(() => {
    const listener = () => {
      setScreen(hashScreen());
      setMobile(false);
    };
    window.addEventListener('hashchange', listener);
    return () => window.removeEventListener('hashchange', listener);
  }, []);
  useEffect(() => {
    if (!toast) return;
    const timer = setTimeout(() => notify(null), toast.error ? 6500 : 2900);
    return () => clearTimeout(timer);
  }, [toast]);
  const refresh = useCallback(async (force = false) => {
    const r = refs.current;
    if (!interactive || r.off || (!force && (r.pending || r.posting))) return;
    const seq = ++r.seq;
    r.pending = true;
    const abort = new AbortController(),
      timer = setTimeout(() => abort.abort(), 6000);
    try {
      const response = await fetch('/api/state', {
        headers: { 'X-Conductor': token, ...(r.etag && !force ? { 'If-None-Match': r.etag } : {}) },
        signal: abort.signal,
        cache: 'no-store',
      });
      const data = response.status === 304 ? null : await response.json();
      if (seq !== r.seq) return;
      if (!response.ok && response.status !== 304)
        throw Error(data?.error || '로컬 서버에 다시 연결하고 있어요.');
      if (data) {
        r.etag = response.headers.get('ETag');
        setData(data);
        setSelected((old) => old.filter((k) => data.tasks.some((t) => t.id === k && canRun(data, t))));
      }
      setOnline(true);
      reason('');
    } catch (err) {
      if (seq === r.seq) {
        setOnline(false);
        reason(
          err instanceof TypeError || err.name === 'AbortError'
            ? '연결이 끊겼어요. 마지막으로 확인한 상태입니다.'
            : err.message,
        );
      }
    } finally {
      clearTimeout(timer);
      if (seq === r.seq) r.pending = false;
    }
  }, []);
  useEffect(() => {
    if (!interactive || off) return;
    const update = () => refresh();
    const timer = setInterval(
      update,
      active(d).length ||
        waiting(d).length ||
        d.messages?.some((m) => ['queued', 'running'].includes(m.state))
        ? 480
        : 1400,
    );
    window.addEventListener('focus', update);
    return () => {
      clearInterval(timer);
      window.removeEventListener('focus', update);
    };
  }, [d, off, refresh]);
  const nav = (name, id) => {
    if (!Object.hasOwn(screens, name)) return;
    setMobile(false);
    setScreen(name);
    location.hash = name;
    if (name === 'reviews') targetReview(id ? { id } : null);
  };
  const close = () => {
    fail('');
    setModal(null);
  };
  const open = (type, extra = {}) => {
    fail('');
    setModal({ type, ...extra, key: randomKey(), data: d });
  };
  const showRail = (type) => {
    setRail(type);
    setMobile(window.matchMedia('(max-width: 1000px)').matches);
  };
  const ask = (keys) => {
    if (draft.trim() && keys.join() != scope.join()) {
      notify({
        error: true,
        text: '작성 중인 대화의 대상을 유지했어요. 대상 메뉴에서 변경할 수 있어요.',
      });
    } else setScope(keys);
    showRail('chat');
    focus((v) => v + 1);
  };
  const afterQueue = (keys) => {
    showRail('runs');
    setSelected((old) => old.filter((k) => !keys.includes(k)));
  };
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
        headers: { 'Content-Type': 'application/json', 'X-Conductor': token },
        body: JSON.stringify({ ...body, nonce: opts.nonce || randomKey() }),
        signal: abort.signal,
      });
      const data = await reply.json();
      if (!reply.ok) throw Error(data.error || '요청을 처리할 수 없습니다.');
      if (body.action === 'shutdown') {
        r.off = true;
        shutdown(true);
        setOnline(false);
      } else {
        await refresh(true);
        if (data.registered?.length) setRegistration(data.registered[0]);
        if (!opts.silent) notify({ text: data.message });
      }
      return true;
    } catch (err) {
      const text =
        err instanceof TypeError || err.name === 'AbortError'
          ? '응답을 받지 못했어요. 다시 보내기 전에 실행 기록을 확인하세요.'
          : err.message;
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
  if (off)
    return (
      <main className="shutdown">
        <Logo />
        <h1>로컬 서버를 종료했어요.</h1>
        <p>
          다시 사용하려면{' '}
          {d.mode === 'demo' ? 'start.py를 실행하세요.' : '사내 실행 명령으로 다시 여세요.'}
        </p>
      </main>
    );
  const value = {
    d,
    readLocal,
    registration,
    setRegistration,
    reviewFocus,
    interactive,
    selected,
    setSelected,
    online,
    modal,
    modalError,
    busy,
    open,
    close,
    send,
    nav,
    ask,
    showRail,
    afterQueue,
    scope,
    setScope,
    draft,
    setDraft,
    rail,
    setRail,
    mobile,
    setMobile,
    focusKey,
  };
  return (
    <Context.Provider value={value}>
      <header className="topbar">
        <div className="identity">
          <a className="brand" href="#overview">
            <Logo />
            Conductor
          </a>
          <span className="divider" />
          <span className="project" title={d.project}>
            {d.project}
          </span>
          <span className={'mode ' + (d.mode === 'cli' ? 'live' : '')}>
            {!interactive ? '미리보기' : d.mode === 'demo' ? '모의' : '사내'}
          </span>
        </div>
        <nav aria-label="주 메뉴">
          {Object.entries(screens).map(([key, [name, Icon]]) => (
            <a
              key={key}
              href={'#' + key}
              aria-current={screen === key ? 'page' : undefined}
              onClick={() => setMobile(false)}
            >
              <Icon size={16} />
              {name}
            </a>
          ))}
        </nav>
        <div className="utilities">
          {interactive ? (
            <>
              <span className={'connection ' + (online ? '' : 'lost')}>
                <i />
                {online ? '로컬 연결됨' : '연결 끊김'}
              </span>
              <IconButton title="서버 종료" icon={Power} onClick={() => open('shutdown')} />
            </>
          ) : (
            <span className="snapshot">{date(d.time)} 저장</span>
          )}
          <IconButton
            className="railOpen"
            title="대화 및 실행 기록 열기"
            icon={interactive ? MessageSquareText : Activity}
            onClick={() => setMobile(!mobile)}
          />
        </div>
      </header>
      <div className="layout">
        <main ref={main} className="main">
          <div className="content">
            {!interactive && (
              <div className="notice blue snapshotNotice">
                <Clock3 size={17} />
                <span>저장된 현황입니다. 대화와 작업 제어는 로컬 서버에서 사용할 수 있어요.</span>
              </div>
            )}
            {interactive && !online && (
              <div className="notice red" role="alert">
                <CircleAlert size={16} />
                {offlineReason}
                <Button onClick={() => location.reload()}>다시 연결</Button>
              </div>
            )}
            {d.errors.map((e, i) => (
              <div className="notice red" key={i} role="alert">
                {e}
              </div>
            ))}
            {d.paused && interactive && (
              <div className="notice amber">
                <Clock3 size={17} />
                이전 작업 {waiting(d).length}개가 대기 중이에요.
                <Button onClick={() => send({ action: 'resumeQueue' })}>대기열 재개</Button>
              </div>
            )}
            <Page />
          </div>
        </main>
        {mobile && (
          <button
            className="railBackdrop"
            aria-label="대화 패널 닫기"
            onClick={() => setMobile(false)}
          />
        )}
        <Rail />
      </div>
      <Dialogs key={modal?.key || 'none'} />
      <div className="snackWrap" role="status" aria-live="polite">
        {toast && (
          <div className={'snack ' + (toast.error ? 'error' : '')}>
            {toast.error ? <CircleAlert size={17} /> : <CircleCheck size={17} />}
            {toast.text}
            <IconButton title="알림 닫기" icon={X} onClick={() => notify(null)} />
          </div>
        )}
      </div>
    </Context.Provider>
  );
}
createRoot(document.getElementById('app')).render(<App />);
