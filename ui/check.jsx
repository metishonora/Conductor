import React, { useState } from 'react';
import { useApp, Modal, Button, stamp, canRun } from './common.jsx';

const rows = [
  ['build', '빌드'],
  ['sil', 'SIL'],
];
const choices = [
  ['', '아직'],
  ['passed', '통과'],
  ['failed', '실패'],
];
/** What the person found by building the code or running SIL. Conductor does neither itself. */
export function Check({ m }) {
  const { d, send, run, close, busy } = useApp();
  const t = d.tasks.find((x) => x.id === m.id);
  const [first] = useState(t.history[0]);
  const old = first.checked;
  const [found, set] = useState({ build: old?.build || '', sil: old?.sil || '' });
  const [note, write] = useState(old?.note || '');
  const failed = rows.filter(([k]) => found[k] === 'failed').map(([, name]) => name);
  const any = found.build || found.sil;
  const same =
    ['build', 'sil'].every((k) => found[k] === (old?.[k] || '')) && note === (old?.note || '');
  const moved = t.history[0]?.id !== first.id;
  const save = async (fix) => {
    const next = await send({
      action: 'check',
      tasks: [t.id],
      stamps: stamp([t]),
      run: first.id,
      build: found.build || null,
      sil: found.sil || null,
      note: any ? note.trim() : '',
    });
    if (!next) return;
    close();
    const now = next.tasks.find((x) => x.id === t.id);
    if (fix && canRun(next, now))
      await run([now], {
        instruction: failed.join(', ') + ' 실패를 고쳐 주세요.\n' + note.trim(),
      });
  };
  return (
    <Modal
      title="빌드, SIL 결과"
      sub={t.module}
      warning={moved ? '그사이 다시 실행됐어요. 닫고 새 결과를 확인하세요.' : ''}
      foot={
        <>
          <Button onClick={close} disabled={busy}>
            취소
          </Button>
          <Button
            kind={failed.length ? '' : 'primary'}
            disabled={busy || moved || same || (!any && !old)}
            onClick={() => save(false)}
          >
            저장
          </Button>
          {failed.length > 0 && (
            <Button kind="primary" disabled={busy || moved || !note.trim()} onClick={() => save(true)}>
              저장하고 고치게 하기
            </Button>
          )}
        </>
      }
    >
      <div className="stack">
        {rows.map(([key, name]) => (
          <fieldset className="result" key={key}>
            <legend>{name}</legend>
            {choices.map(([value, word]) => (
              <label key={value}>
                <input
                  type="radio"
                  name={key}
                  checked={found[key] === value}
                  onChange={() => set({ ...found, [key]: value })}
                />
                {word}
              </label>
            ))}
          </fieldset>
        ))}
        {any && (
          <textarea
            rows={3}
            aria-label="메모"
            placeholder={failed.length ? '오류 내용이나 실패한 시험' : '남길 말 (선택)'}
            maxLength={1900}
            value={note}
            onChange={(e) => write(e.target.value)}
          />
        )}
      </div>
    </Modal>
  );
}
