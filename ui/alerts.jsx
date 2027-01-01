import React, { useEffect, useRef, useState } from 'react';
import { useApp } from './common.jsx';

const possible = () => 'Notification' in window;

/** Tells the person about a new thing to answer, only while they are looking at something else. */
export function useAlerts(inbox, go) {
  const known = useRef(null);
  const keys = inbox?.map((x) => x.key).join('|');
  useEffect(() => {
    if (!inbox) return;
    const before = known.current;
    known.current = new Set(inbox.map((x) => x.key));
    if (!before || document.hasFocus() || !possible() || Notification.permission !== 'granted') return;
    const fresh = inbox.filter((x) => !before.has(x.key));
    if (!fresh.length) return;
    try {
      const note = new Notification(
        fresh.length > 1
          ? '답할 일이 ' + fresh.length + '건 생겼어요.'
          : fresh[0].t.module + ' ' + fresh[0].label,
        { tag: 'conductor' },
      );
      note.onclick = () => {
        window.focus();
        go(fresh.length > 1 ? '~board' : fresh[0].t.id);
        note.close();
      };
    } catch {
      /* Some browsers allow alerts only from installed pages. The title still counts. */
    }
  }, [keys]);
}
/** Gone once the browser has an answer; it is changed in the browser from then on. */
export function AlertSwitch() {
  const { interactive, notify } = useApp();
  const [state, set] = useState(possible() ? Notification.permission : 'denied');
  if (!interactive || state !== 'default') return null;
  const ask = async () => {
    const answer = await Notification.requestPermission();
    set(answer);
    notify({
      text:
        answer === 'granted'
          ? '다른 창을 보는 동안 답할 일이 생기면 알려 드려요.'
          : '알림을 켜지 않았어요.',
    });
  };
  return <button onClick={ask}>알림 켜기</button>;
}
