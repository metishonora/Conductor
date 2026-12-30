import React, { useState } from 'react';
import { Plan, Draft, DiscardPlan } from './planning.jsx';
import { Play, FileCode2, Check, MessageSquareText, PencilLine, Plus, ChevronRight } from 'lucide-react';
import {
  useApp,
  current,
  canRun,
  ids,
  roles,
  time,
  date,
  stamp,
  settingName,
  filesOf,
  taskName,
  coversTask,
  jobOf,
  Action,
  Button,
  Select,
  Status,
  ProfilePicker,
  Modal,
  Modules,
  ConfirmButtons,
} from './common.jsx';

function Execution({ m, review = false }) {
  const { send, close, afterQueue, d } = useApp(),
    data = m.data;
  const [keys, set] = useState(m.ids || []);
  const previous = m.ids?.length === 1 ? data.tasks.find((t) => t.id === m.ids[0])?.history[0] : null;
  const resume =
    !review &&
    !m.fix &&
    !m.instruction &&
    ['stopped', 'interrupted', 'failed'].includes(previous?.state);
  const [instruction, type] = useState(m.instruction || (resume && previous.instruction) || '');
  const [profile, choose] = useState(m.profile || {});
  const [fresh, renew] = useState(false);
  const [files, select] = useState(m.files || null);
  const chosen = keys.map((id) => data.tasks.find((t) => t.id === id)).filter(Boolean);
  const task = chosen[0],
    fileChoices = [...new Set(chosen.flatMap(filesOf))];
  const role = review ? 'review' : task?.role || 'implementation';
  const reset = (values) => {
    set(values);
    select(null);
    choose({});
  };
  const single = chosen.length === 1;
  const model = data.profiles?.models?.find((v) => v.alias === profile.model);
  const actual = chosen.map((t) => ({
    ...t.profile,
    ...model,
    effort: profile.effort || t.profile?.effort,
  }));
  const hints = chosen.map((t, i) => t.sessions?.[actual[i].driver] || 'new');
  const hasHistory =
    chosen.some((t) => t.history.length) || hints.some((h) => ['resume', 'broken'].includes(h));
  const needsFresh = !fresh && hints.includes('broken');
  const sessionLabels = {
    new: '새 세션',
    resume: '이어서 실행',
    legacy: '새 세션 · 이전 형식의 연결은 보존',
    isolated: '새 세션 · 남은 임시 폴더 격리',
    broken: '연결 불일치 · 새 세션 선택 필요',
  };
  const submit = async () => {
    const body = { action: review ? 'review' : 'run', tasks: keys, stamps: stamp(chosen), profile };
    if (review) body.files = files || fileChoices;
    else {
      body.instruction = instruction.trim();
      body.fresh = fresh;
      if (m.fix) body.fix = m.fix;
    }
    if (await send(body)) {
      afterQueue(keys);
      close();
    }
  };
  const title = review
    ? '독립 코드 리뷰'
    : m.fix
      ? '수정 요청'
      : single && m.ids?.length
        ? task.module + ' 작업 지시'
        : '작업 지시';
  return (
    <Modal
      title={title}
      sub={
        review
          ? '선택한 파일만 새 세션에 전달'
          : m.fix
            ? m.fix.id + ' · ' + m.finding.file + ':' + m.finding.line
            : undefined
      }
      foot={
        <ConfirmButtons
          disabled={
            !keys.length ||
            (review && !(files || fileChoices).length) ||
            (!review && (needsFresh || chosen.some((t) => !canRun(data, t))))
          }
          title={
            review
              ? '리뷰 요청'
              : m.fix
                ? '수정 요청 보내기'
                : keys.length > 1
                  ? keys.length + '개 작업 실행'
                  : '작업 실행'
          }
          icon={review ? FileCode2 : Play}
          submit={submit}
        />
      }
    >
      {m.finding && (
        <div className="quote">
          <b>{m.finding.issue}</b>
          <p>{m.finding.recommendation}</p>
        </div>
      )}
      {m.fix && m.eligible.length > 1 ? (
        <label className="field">
          <span>담당 작업</span>
          <Select label="담당 작업" value={keys[0]} onChange={(e) => reset([e.target.value])}>
            {data.tasks
              .filter((t) => m.eligible.includes(t.id))
              .map((t) => (
                <option value={t.id} key={t.id} disabled={!canRun(data, t)}>
                  {t.module} · {t.id}
                </option>
              ))}
          </Select>
        </label>
      ) : m.fix || (single && m.ids?.length === 1 && !review) ? (
        <div className="chosenTask">
          <strong>{taskName(data, task)}</strong>
          <span>{task.goal}</span>
        </div>
      ) : (
        <div className="field">
          <div className="labelBar">
            <b>대상 모듈 {keys.length || ''}</b>
            <Button
              kind="quiet"
              onClick={() =>
                reset(
                  keys.length
                    ? []
                    : ids(
                        data.tasks.filter((t) =>
                          review ? t.role === 'implementation' : canRun(data, t),
                        ),
                      ),
                )
              }
            >
              {keys.length ? '선택 해제' : '전체 선택'}
            </Button>
          </div>
          <Modules
            data={data}
            chosen={keys}
            onChange={reset}
            filter={(t) => !review || t.role === 'implementation'}
            disable={(t) => !review && !canRun(data, t)}
          />
        </div>
      )}
      {review && fileChoices.length > 0 && (
        <div className="field">
          <b>검토 파일</b>
          <div className="checks">
            {fileChoices.map((f) => (
              <label key={f}>
                <input
                  type="checkbox"
                  checked={(files || fileChoices).includes(f)}
                  onChange={(e) =>
                    select(
                      e.target.checked
                        ? [...(files || fileChoices), f]
                        : (files || fileChoices).filter((x) => x !== f),
                    )
                  }
                />
                <code>{f}</code>
              </label>
            ))}
          </div>
        </div>
      )}
      {!review && (
        <label className="field">
          <span>
            추가 지시 <small>선택</small>
          </span>
          <textarea
            maxLength={m.fix ? 900 : 3000}
            rows={3}
            data-focus={m.ids?.length ? 'true' : undefined}
            value={instruction}
            onChange={(e) => type(e.target.value)}
            placeholder={
              m.fix ? '수정 시 유의할 점을 입력하세요.' : '이번 작업에만 적용할 내용을 입력하세요.'
            }
          />
        </label>
      )}
      <div className="field">
        <b>이번 실행의 모델과 강도</b>
        <ProfilePicker
          role={role}
          value={profile}
          onChange={choose}
          defaults={review ? data.profiles?.roles?.review : task?.profile}
          multiple={!single && !review}
        />
      </div>
      {!review && chosen.length > 0 && (
        <div className="sessionInfo">
          {chosen.map((t, i) => (
            <div key={t.id}>
              <span>
                {t.feature} / {t.id} · {t.module}
              </span>
              <span className="sessionModel">{settingName(actual[i])}</span>
              <b className={hints[i] === 'broken' && !fresh ? 'ink amber' : ''}>
                {fresh ? '새 세션' : sessionLabels[hints[i]]}
              </b>
            </div>
          ))}
        </div>
      )}
      {!review && hasHistory && (
        <label className="checkLine">
          <input type="checkbox" checked={fresh} onChange={(e) => renew(e.target.checked)} />
          <span>기존 세션 대신 새 세션에서 인수인계로 시작</span>
        </label>
      )}
      {!review && chosen.some((t) => t.edited?.length > 0) && (
        <p className="notice amber">
          직접 변경한 현재 파일을 기준으로 실행해요. 수정본만 확정하려면 모듈 상세에서 진행하세요.
        </p>
      )}
      {d.paused && <p className="notice amber">대기열이 멈춰 있어요. 재개 후 실행돼요.</p>}
    </Modal>
  );
}
function Decide({ m }) {
  const { send, close } = useApp(),
    data = m.data;
  const [keys, choose] = useState(m.ids);
  const [answer, type] = useState('');
  const [source, edit] = useState('');
  const targets = data.tasks.filter((t) => keys.includes(t.id));
  const ask = data.tasks.find((t) => t.id === m.ids[0] && t.state === 'question');
  const submit = async () => {
    if (
      await send({
        action: 'decide',
        tasks: keys,
        stamps: stamp(targets),
        answer,
        source,
        replaces: m.replaces?.id,
      })
    )
      close();
  };
  return (
    <Modal
      title={m.replaces ? '결정 변경' : ask ? '담당자 답변 등록' : '결정 추가'}
      sub={m.replaces?.id || ask?.module}
      foot={
        <ConfirmButtons
          title={ask ? '답변 확정' : '결정 저장'}
          icon={Check}
          disabled={!keys.length || !answer.trim() || !source.trim()}
          submit={submit}
        />
      }
    >
      {ask && (
        <div className="quote">
          <b>{ask.question}</b>
          <p>{ask.source}</p>
        </div>
      )}
      {m.replaces && (
        <div className="quote">
          <b>{m.replaces.answer}</b>
          <p>{m.replaces.source}</p>
        </div>
      )}
      <label className="field">
        <span>{ask ? '담당자 답변' : '확정 내용'}</span>
        <textarea
          rows={3}
          value={answer}
          onChange={(e) => type(e.target.value)}
          data-focus
          maxLength={3000}
          placeholder="확인한 내용을 입력하세요."
        />
      </label>
      <label className="field">
        <span>근거</span>
        <input
          type="text"
          value={source}
          onChange={(e) => edit(e.target.value)}
          maxLength={3000}
          placeholder="문서 버전·페이지 또는 담당자 확인 기록"
        />
      </label>
      <div className="field">
        <b>적용할 작업 {keys.length || ''}</b>
        <Modules
          data={data}
          chosen={keys}
          onChange={choose}
          held={m.replaces?.tasks || (ask ? [ask.id] : [])}
        />
        <p className="hint">선택한 완료 작업은 재검토로 표시돼요.</p>
      </div>
    </Modal>
  );
}
function RunHistory({ r, first }) {
  const rep = r.report;
  const { open, interactive } = useApp();
  const progress = {
    applying: '적용 중',
    applied: '적용 완료',
    unchanged: '적용 안 됨',
    partial: '일부 적용',
    conflict: '파일 충돌',
    unknown: '적용 여부 확인 필요',
  };
  return (
    <details className="runDetail" open={first || undefined}>
      <summary>
        <span className="mono">{r.id}</span>
        <Status state={r.state} />
        <span>
          {r.draft_from ? '변경본 적용' : r.manual ? '직접 수정' : r.resumed ? '세션 재개' : '새 세션'}
        </span>
        <time>{date(r.started)}</time>
      </summary>
      <div className="historyBody">
        {r.error && <p className="notice red">{r.error}</p>}
        {r.stage_retained && (
          <div className="notice amber planNotice">
            <span>임시 폴더를 보존했어요. 남은 프로세스와 파일 점유를 확인하세요.</span>
            {r.stage_id && (
              <code>
                .staging/{r.stage_id}/work/{r.module}/
              </code>
            )}
          </div>
        )}
        {r.draft_incomplete && (
          <p className="notice amber">일부 변경본을 보관하지 못했어요. 임시 폴더를 확인하세요.</p>
        )}
        {r.draft?.state === 'available' && r.state !== 'running' && (
          <div className="draftAction">
            <div>
              <b>보관한 변경본 {Object.keys(r.draft.files).length}개</b>
              <br />
              <code>results/{r.id}/draft/work/</code>
            </div>
            {interactive && (
              <Button onClick={() => open('draft', { run: r.id, id: r.task })}>변경본 비교</Button>
            )}
          </div>
        )}
        {r.draft?.state === 'discarded' && <p className="hint">보관본 삭제됨</p>}
        {r.draft?.state === 'applied' && r.draft.by !== r.id && (
          <p className="hint">{r.draft.by}에서 변경본 적용</p>
        )}
        {rep && (
          <>
            <strong>{rep.summary}</strong>
            <dl>
              <dt>검증</dt>
              <dd>
                {r.verification === 'unverified'
                  ? '미검증'
                  : r.verification === 'passed'
                    ? '에이전트 보고 · 통과'
                    : '에이전트 보고 · 실패'}
              </dd>
              <dt>근거</dt>
              <dd>{rep.evidence}</dd>
              {rep.remaining !== '없음' && (
                <>
                  <dt>남은 일</dt>
                  <dd>{rep.remaining}</dd>
                </>
              )}
              {rep.attempts !== '없음' && (
                <>
                  <dt>시도한 방법</dt>
                  <dd>{rep.attempts}</dd>
                </>
              )}
            </dl>
          </>
        )}
        <dl>
          {r.instruction && (
            <>
              <dt>이번 지시</dt>
              <dd>{r.instruction}</dd>
            </>
          )}
          {!r.manual && (
            <>
              <dt>요청 설정</dt>
              <dd>
                {r.requested.model} · {r.requested.effort}
              </dd>
              <dt>CLI 보고</dt>
              <dd>
                {r.observed?.model || '모델 미확인'} · {r.observed?.effort || '강도 미확인'}
              </dd>
            </>
          )}
          {r.draft_from && (
            <>
              <dt>원본 실행</dt>
              <dd>{r.draft_from}</dd>
            </>
          )}
          {r.publication && (r.recovered || r.state === 'failed' || r.changed?.length > 0) && (
            <>
              <dt>파일 적용</dt>
              <dd>
                {progress[r.publication]}
                {r.recovered ? ' · 중단 후 대조' : ''}
              </dd>
            </>
          )}
          {r.extras?.length > 0 && (
            <>
              <dt>제외한 파일</dt>
              <dd>{r.extras.join(', ')}</dd>
            </>
          )}
          {r.session_notice === 'legacy' && (
            <>
              <dt>세션</dt>
              <dd>이전 형식을 보존하고 새로 시작</dd>
            </>
          )}
          {r.session_notice === 'isolated' && (
            <>
              <dt>세션</dt>
              <dd>남은 폴더를 격리하고 새로 시작</dd>
            </>
          )}
          <dt>변경 파일</dt>
          <dd>{r.publication === 'unknown' ? '확인 필요' : r.changed?.join(', ') || '없음'}</dd>
          {r.backup && (
            <>
              <dt>백업 위치</dt>
              <dd>
                <code>results/{r.id}/before/</code>
              </dd>
            </>
          )}
          <dt>적용 결정</dt>
          <dd>{r.decisions?.join(', ') || '없음'}</dd>
        </dl>
      </div>
    </details>
  );
}
function Task({ m }) {
  const { d, open, interactive, close, nav, ask } = useApp();
  const t = d.tasks.find((t) => t.id === m.id),
    state = current(d, t);
  const manual = state === 'changed' && !t.decisionChanged && t.role === 'implementation';
  const last = t.history[0];
  const rev = d.reviews.find((r) => coversTask(r, t));
  const decisions = d.decisions.filter((x) => t.decisions.includes(x.id));
  const foot = interactive ? (
    <>
      <Button
        icon={MessageSquareText}
        kind="quiet"
        onClick={() => {
          close();
          ask([t.id]);
        }}
      >
        모듈 대화
      </Button>
      <span className="spacer" />
      {manual && (
        <Button icon={Check} onClick={() => open('ack', { ids: [t.id] })}>
          수정본 확정
        </Button>
      )}
      {['running', 'question', 'queued'].includes(state) ? (
        <Action t={t} />
      ) : (
        <Button
          icon={Play}
          kind="primary"
          disabled={!canRun(d, t)}
          onClick={() => open('run', { ids: [t.id] })}
        >
          {['stopped', 'blocked', 'interrupted'].includes(state)
            ? '이어서 실행'
            : state === 'failed' || state === 'test_failed'
              ? '재시도'
              : last
                ? '다시 실행'
                : '작업 실행'}
        </Button>
      )}
    </>
  ) : (
    <Button onClick={close}>닫기</Button>
  );
  return (
    <Modal
      title={t.module}
      sub={t.feature + ' / ' + t.id + ' · ' + roles[t.role] + ' / ' + d.stages[t.stage - 1]}
      wide
      foot={foot}
    >
      <div className="goal">
        <b>{t.goal}</b>
        <Status state={state} />
      </div>
      {t.missing?.length > 0 && (
        <div className="notice amber planNotice">
          <b>파일 없음 · 아래 위치에 파일을 준비하세요.</b>
          {t.missing.map((p) => (
            <code key={p}>work/{p}</code>
          ))}
        </div>
      )}
      {t.problem && <p className="notice red">{t.problem}</p>}
      {t.decisionChanged && (
        <p className="notice amber">
          {t.state === 'running'
            ? '실행 중 결정이 변경됐어요.'
            : '최근 실행 이후 결정이 변경됐어요. 적용 내용을 다시 확인하세요.'}
        </p>
      )}
      {!!t.edited?.length && (
        <p className="notice amber">
          <PencilLine size={16} />
          {t.edited.join(', ')} 파일이 변경됐어요.
        </p>
      )}
      {t.question && state === 'question' && (
        <div className="quote">
          <b>{t.question}</b>
        </div>
      )}
      <dl className="spec">
        <dt>기능</dt>
        <dd>{d.features.find((f) => f.id === t.feature)?.title}</dd>
        <dt>사양 근거</dt>
        <dd>{t.source}</dd>
        <dt>완료 조건</dt>
        <dd>{t.accept}</dd>
        <dt>대상 파일</dt>
        <dd>
          {t.files.map((f) => (
            <code key={f}>
              {t.module}/{f}
            </code>
          ))}
        </dd>
        {t.context.length > 0 && (
          <>
            <dt>참고 파일</dt>
            <dd>{t.context.join(', ')}</dd>
          </>
        )}
        {t.profile && (
          <>
            <dt>기본 설정</dt>
            <dd>{settingName(t.profile)}</dd>
          </>
        )}
      </dl>
      <div className="field">
        <div className="labelBar">
          <b>적용 결정</b>
          {interactive && (
            <Button icon={Plus} kind="quiet" onClick={() => open('decide', { ids: [t.id] })}>
              결정 추가
            </Button>
          )}
        </div>
        {!decisions.length && <span className="hint">아직 확정된 결정이 없어요.</span>}
        {decisions.map((dec) => (
          <div key={dec.id} className="quote">
            <b>
              {dec.id} · {dec.answer}
            </b>
            <p>{dec.source}</p>
          </div>
        ))}
      </div>
      {t.role === 'implementation' && (
        <div className="labelBar">
          <b>독립 코드 리뷰</b>
          <div className="toolbar">
            {rev && (
              <Button
                kind="quiet"
                onClick={() => {
                  close();
                  nav('reviews', rev.id);
                }}
              >
                {rev.id}
                {rev.stale ? ' · 이전 버전' : ''} 보기
                <ChevronRight size={13} />
              </Button>
            )}
            {interactive && (
              <Button icon={FileCode2} onClick={() => open('review', { ids: [t.id] })}>
                리뷰 요청
              </Button>
            )}
          </div>
        </div>
      )}
      {jobOf(d, t) && (
        <div className="quote">
          대기 중 · {settingName(jobOf(d, t).requested)}
          <p>{jobOf(d, t).instruction}</p>
        </div>
      )}
      {t.history.length > 0 && (
        <div className="field">
          <b>실행 이력 {t.history.length}</b>
          {t.history.map((r, i) => (
            <RunHistory r={r} key={r.id} first={!i} />
          ))}
        </div>
      )}
    </Modal>
  );
}
function Scope({ m }) {
  const { close, setScope } = useApp();
  const [keys, change] = useState(m.ids);
  return (
    <Modal
      title="대화 대상"
      foot={
        <ConfirmButtons
          title="대상 적용"
          submit={() => {
            setScope(keys);
            close();
          }}
        />
      }
    >
      <Button kind={!keys.length ? 'soft' : 'outline'} onClick={() => change([])}>
        전체 프로젝트
      </Button>
      <Modules data={m.data} chosen={keys} onChange={change} />
    </Modal>
  );
}
function Confirm({ m }) {
  const { send, close, afterQueue } = useApp(),
    t = m.data.tasks.find((x) => x.id === m.ids?.[0]);
  const [title, detail, label, body] =
    m.type === 'stop'
      ? [
          '작업 중지',
          m.run.module + '의 ' + m.run.id + ' 실행만 중지해요. 다른 작업은 계속 진행돼요.',
          '중지',
          { action: 'stop', run: m.run.id },
        ]
      : m.type === 'ack'
        ? [
            '수정본 확정',
            t.module +
              '의 현재 파일을 작업 결과로 기록해요. 검증은 미실행으로 남고 구현이 끝나면 새 버전의 독립 리뷰를 요청해요.',
            '수정본 확정',
            { action: 'ack', tasks: [t.id], stamps: stamp([t]) },
          ]
        : [
            '로컬 서버 종료',
            '이 화면에서 시작한 작업과 대화를 중지하고 대기열을 보관해요. 다음에 열 때 대기열을 직접 재개할 수 있어요.',
            '서버 종료',
            { action: 'shutdown' },
          ];
  return (
    <Modal
      title={title}
      foot={
        <ConfirmButtons
          kind={m.type === 'ack' ? 'primary' : 'danger'}
          title={label}
          submit={async () => {
            if (await send(body)) {
              if (m.type === 'ack') afterQueue([t.id]);
              close();
            }
          }}
        />
      }
    >
      <p>{detail}</p>
      {t?.edited?.length > 0 && (
        <div className="quote">
          {t.edited.map((f) => (
            <code key={f}>{f}</code>
          ))}
        </div>
      )}
    </Modal>
  );
}
export default function Dialogs() {
  const { modal: m } = useApp();
  if (!m) return null;
  switch (m.type) {
    case 'plan':
      return <Plan m={m} />;
    case 'discardPlan':
      return <DiscardPlan m={m} />;
    case 'draft':
      return <Draft m={m} />;
    case 'run':
      return <Execution m={m} />;
    case 'review':
      return <Execution m={m} review />;
    case 'scope':
      return <Scope m={m} />;
    case 'decide':
      return <Decide m={m} />;
    case 'task':
      return <Task m={m} />;
    default:
      return <Confirm m={m} />;
  }
}
