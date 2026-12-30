import { useState, useEffect } from 'react';
import { useApp } from './common.jsx';

// Keep drafts above the task/turn navigation. Only this tab and workspace may reuse them.
export function useTaskDrafts(workspace) {
  const key = 'conductor-task-drafts-' + workspace;
  const [drafts, setDrafts] = useState(() => {
    try {
      return (workspace && JSON.parse(sessionStorage.getItem(key))) || {};
    } catch {
      return {};
    }
  });
  useEffect(() => {
    if (!workspace) return;
    try {
      if (Object.keys(drafts).length) sessionStorage.setItem(key, JSON.stringify(drafts));
      else sessionStorage.removeItem(key);
    } catch {
      /* In-memory drafts still work when storage is disabled. */
    }
  }, [drafts, key, workspace]);
  return { drafts, setDrafts };
}

export function useTaskDraft(task, field, fallback) {
  const { drafts, setDrafts } = useApp();
  const key = [task.feature, task.id, field].join(':');
  const saved = drafts[key];
  const update = (value) => setDrafts((prev) => ({ ...prev, [key]: value }));
  // Do not erase edits made while the server was processing a previous submission.
  const clear = () =>
    setDrafts((prev) => {
      if (prev[key] !== saved) return prev;
      const next = { ...prev };
      delete next[key];
      return next;
    });
  return [saved ?? fallback, update, clear];
}
