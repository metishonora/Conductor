// No network. Exercise stdin, provider envelopes, and a schema separate from worker/review output.
import { readFileSync } from 'node:fs';
import assert from 'node:assert/strict';
const args = process.argv.slice(2);
const input = readFileSync(0, 'utf8');
const opts = (key) => args[args.indexOf(key) + 1];
const driver = args.includes('exec') ? 'codex' : args.includes('--input-format') ? 'agy' : 'claude';
const emit = (data) => process.stdout.write(JSON.stringify(data) + '\n');
assert(input.includes('TempSensor') && input.includes('온도 상한'));
assert(!input.includes('PRIVATE-WORKSPACE-DATA'));
assert(!args.includes('resume') && !args.includes('--resume') && !args.includes('--conversation'));
const schema =
  driver === 'claude'
    ? JSON.parse(opts('--json-schema'))
    : JSON.parse(readFileSync(opts(driver === 'codex' ? '--output-schema' : '--json-schema'), 'utf8'));
assert.deepEqual(schema.required, ['prior', 'facts', 'questions']);
const answer = {
  prior: [],
  facts: [
    {
      module: 'TempSensor',
      kind: 'rule',
      lines: [2],
      signal: '',
      summary: '온도 상한을 확정해야 합니다.',
    },
  ],
  questions: [
    { lines: [2], question: '적용할 상한은 몇 도인가요?', reason: '냉각 개시 시점', required: true },
  ],
};
const id = 'synthetic-private-study-session';
if (driver === 'codex') {
  assert(args.includes('--ephemeral') && opts('--sandbox') === 'read-only');
  emit({ type: 'thread.started', thread_id: id });
  emit({ type: 'turn.started' });
  emit({ type: 'item.completed', item: { type: 'agent_message', text: JSON.stringify(answer) } });
  emit({ type: 'turn.completed' });
} else if (driver === 'claude') {
  assert(opts('--tools') === '' && args.includes('--no-session-persistence'));
  emit({ type: 'result', session_id: id, is_error: false, structured_output: answer });
} else {
  assert(opts('--mode') === 'plan');
  emit({
    event: 'result',
    result: { status: 'SUCCESS', conversation_id: id, response: JSON.stringify(answer) },
  });
}
