import React from 'react';
import { ChevronRight } from 'lucide-react';
import { useApp, Button, covers, filesOf, freshReviews, day, time } from './common.jsx';

export function ReviewHistory({ task }) {
  const { d, interactive, skipped, restore } = useApp();
  const reviews = d.reviews.filter((r) => covers(r, task));
  if (!reviews.length) return null;
  const current = freshReviews(d);
  const files = filesOf(task);
  return (
    <section>
      <h2>리뷰 이력</h2>
      {reviews.map((r) => {
        const findings = (r.report?.findings || [])
          .map((f, i) => ({ ...f, key: r.id + '#' + i }))
          .filter((f) => files.includes(f.file));
        const latest = current.includes(r);
        const hidden = findings.filter((f) => skipped.includes(f.key)).length;
        const status =
          r.state === 'running'
            ? '진행 중'
            : !r.report
              ? '미완료'
              : !latest
                ? '이전 리뷰'
                : hidden
                  ? '넘어간 지적 ' + hidden + '건'
                  : '현재 리뷰';
        return (
          <details key={r.id} className="run">
            <summary>
              <time title={day(r.started)}>{time(r.started)}</time>
              <span>
                {r.report ? '이 작업의 지적 ' + findings.length + '건' : r.error || '코드 리뷰'}
              </span>
              <em>{status}</em>
              <ChevronRight size={15} aria-hidden="true" />
            </summary>
            <dl>
              <dt>리뷰</dt>
              <dd>
                {day(r.started)} · {r.id}
              </dd>
              {r.error && (
                <>
                  <dt>오류</dt>
                  <dd>{r.error}</dd>
                </>
              )}
              {findings.map((f) => (
                <React.Fragment key={f.key}>
                  <dt>{f.severity}</dt>
                  <dd>
                    <b>{f.issue}</b>
                    <p>
                      <code>
                        {f.file}:{f.line}
                      </code>
                    </p>
                    <p>{f.impact}</p>
                    <p>{f.recommendation}</p>
                    {interactive && latest && task.state === 'done' && skipped.includes(f.key) && (
                      <Button onClick={() => restore(f.key)}>내 차례로 복원</Button>
                    )}
                  </dd>
                </React.Fragment>
              ))}
            </dl>
          </details>
        );
      })}
    </section>
  );
}
