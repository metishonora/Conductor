// Simulates only the wire protocol. No shell or API calls.
import { readFileSync, writeFileSync, readdirSync } from 'node:fs';
import { basename } from 'node:path';
import { randomUUID } from 'node:crypto';
import assert from 'node:assert/strict';
const args = process.argv.slice(2);
const value = (flag) => args[args.indexOf(flag) + 1];
const driver = args[0] === 'exec' ? 'codex' : args.includes('--input-format') ? 'antigravity' : 'claude';
assert.equal(value('--model'), 'fixture-' + driver);
const legacy = driver === 'codex' && process.env.CONDUCTOR_TEST_CODEX === 'config';
const overrides = args.flatMap((flag, i) => (flag === '-c' ? [args[i + 1]] : []));
if (legacy) {
  assert.ok(!args.includes('--effort'));
  assert.match(overrides[0], /^model_reasoning_effort="(low|medium|high)"$/);
  assert.equal(JSON.parse(readFileSync(value('--output-schema'), 'utf8')).type, 'object');
} else {
  assert.ok(args.includes('--effort'));
}
assert.ok(!args.includes('--last'));
if (driver === 'claude' && !args.includes('-p')) {
  assert.equal(value('--effort'), 'medium');
  assert.equal(value('--disallowedTools'), 'Edit(/work/**)');
  process.exit(0);
}
const input = readFileSync(0, 'utf8');
let prompt = input;
if (driver === 'antigravity') {
  assert.equal(value('--input-format'), 'stream-json');
  assert.equal(value('--output-format'), 'stream-json');
  assert.ok(args.includes('--disable-slash-commands'));
  assert.equal(input.split('\n').length, 2);
  assert.ok(!args.includes('--continue') && !args.includes('-p'));
  const item = JSON.parse(input);
  assert.equal(item.event, 'user');
  prompt = item.message.content;
  assert.equal(JSON.parse(readFileSync(value('--json-schema'), 'utf8')).type, 'object');
}
const packet = JSON.parse(prompt.trim().split('\n').at(-1));
const resume =
  driver === 'codex'
    ? args[1] === 'resume'
    : args.includes(driver === 'antigravity' ? '--conversation' : '--resume');
const session = resume
  ? driver === 'codex'
    ? args.at(-2)
    : value(driver === 'antigravity' ? '--conversation' : '--resume')
  : randomUUID();
let content;
if (driver === 'codex') {
  assert.ok(args.includes('--json') && args.includes('--skip-git-repo-check'));
  assert.equal(args.at(-1), '-');
} else if (driver === 'claude') {
  assert.equal(value('--output-format'), 'json');
  assert.ok(args.includes('--strict-mcp-config'));
  if (args.includes('--json-schema'))
    assert.equal(JSON.parse(value('--json-schema')).additionalProperties, false);
}
if (packet.request) {
  assert.equal(driver, 'claude');
  assert.equal(value('--tools'), '');
  assert.deepEqual(readdirSync('.'), []);
  assert.ok(args.includes('--no-session-persistence') && args.includes('--disable-slash-commands'));
  const both = packet.request.includes('SignalRx와 LightCtrl');
  assert.deepEqual(
    packet.tasks.map((t) => t.id),
    both ? ['T01', 'T02'] : ['T01'],
  );
  assert.equal(prompt.includes('LightCtrl.c'), both);
  assert.ok(!prompt.includes('session_id'));
  const reject = packet.request.includes('범위 밖');
  content = { reply: 'SignalRx 실행 제안', action: 'run', tasks: reject ? ['T02'] : ['T01'] };
  if (both) {
    assert.deepEqual(packet.catalog.modules, { SignalRx: ['SignalRx.c'], LightCtrl: ['LightCtrl.c'] });
    content = {
      reply: '작업 초안을 확인하세요.',
      action: 'plan',
      tasks: [],
      plan: {
        title: '경계값 점검',
        tasks: ['SignalRx', 'LightCtrl'].map((module) => ({
          module,
          role: 'implementation',
          stage: 5,
          goal: '점검',
          accept: '결과',
          source: '대화',
          files: ['.\\' + module + '\\' + module + '.c'],
          context: [],
          question: '',
        })),
      },
    };
  } else if (packet.request.includes('작업 등록')) {
    assert.deepEqual(packet.catalog.modules, { SignalRx: ['SignalRx.c'] });
    assert.ok(!prompt.includes('bool signal_expired'));
    if (args.includes('--json-schema')) assert.ok(JSON.parse(value('--json-schema')).properties.plan);
    content = {
      reply: '작업 초안을 확인하세요.',
      action: 'plan',
      tasks: [],
      plan: {
        title: '경계 점검',
        tasks: [
          {
            module: 'SignalRx',
            role: 'implementation',
            stage: 5,
            goal: '점검',
            accept: '결과',
            source: '대화',
            files: ['SignalRx.c'],
            context: [],
            question: '',
          },
        ],
      },
    };
  }
} else if (packet.files) {
  assert.equal(resume, false);
  assert.deepEqual(Object.keys(packet).sort(), ['files', 'output']);
  assert.deepEqual(readdirSync('.'), []);
  if (driver === 'codex') {
    assert.equal(value('--sandbox'), 'read-only');
    assert.ok(args.includes('--ephemeral'));
    if (legacy) {
      assert.ok(!args.includes('--no-read-memories') && !args.includes('--web-search'));
      assert.deepEqual(overrides.slice(1), ['memories.use_memories=false', 'web_search="disabled"']);
    } else {
      assert.ok(args.includes('--no-read-memories'));
      assert.equal(value('--web-search'), 'disabled');
    }
  } else if (driver === 'antigravity') {
    assert.equal(value('--mode'), 'plan');
  } else {
    assert.equal(value('--tools'), '');
    assert.ok(args.includes('--no-session-persistence'));
  }
  assert.ok(Object.values(packet.files).every((text) => text.includes('/* fixture result */')));
  content = { summary: '독립 시험', findings: [], unverified: ['SIL'], uncertain: [] };
} else {
  const { task } = packet;
  assert.equal(basename(process.cwd()), task.module);
  if (driver === 'codex' && !resume) assert.equal(value('--sandbox'), 'workspace-write');
  if (driver === 'claude') {
    assert.equal(value('--tools'), 'Read,Edit,Write');
    assert.equal(value('--permission-mode'), 'acceptEdits');
  }
  if (driver === 'antigravity') assert.equal(value('--mode'), 'accept-edits');
  const file = task.files[0];
  assert.equal(packet.decisions[0].id, 'D01');
  assert.equal(packet.decisions[0].tasks, undefined);
  const input = readFileSync(file, 'utf8');
  if (packet.specification) {
    const spec = packet.specification;
    assert.equal(spec.id, task.basis.study);
    assert.equal(spec.version, '2.0');
    assert.equal(spec.questions[0].decision, 'D01');
    assert.equal(packet.decisions[0].answer, '400 ms');
    assert.equal(packet.spec_changes, undefined);
    assert.ok(spec.common.some((r) => r.id === 'SYS-001'));
    const fact = [...spec.requirements, ...spec.dependencies].find((r) => r.id === 'RX-030');
    assert.deepEqual(
      fact.evidence.map((r) => [r.version, r.page]),
      [
        ['2.0', 2],
        ['2.0', 2],
      ],
    );
    assert.doesNotMatch(prompt, /MIR-030|DL-040|DIM-030/);
    if (task.module === 'LightCtrl') {
      assert.doesNotMatch(prompt, /RX-040/);
      assert.equal(spec.interfaces[0].signal, 'RxValid');
    } else {
      assert.equal(task.module, 'SignalRx');
      assert.doesNotMatch(prompt, /LC-030/);
    }
  }
  if (resume || (packet.specification && driver === 'antigravity')) {
    assert.equal(packet.handoff.summary, task.module + ' 완료');
    assert.match(input, /fixture result/);
  } else {
    assert.equal(packet.handoff, null);
    writeFileSync(file, input + '\n/* fixture result */\n');
  }
  content = {
    summary: task.module + ' 완료',
    state: 'done',
    verification: 'unverified',
    evidence: '실행기 모의',
    remaining: '없음',
    attempts: '없음',
  };
}
const output = JSON.stringify(content);
if (driver === 'codex') {
  for (const row of [
    { type: 'thread.started', thread_id: session },
    { type: 'turn.started' },
    { type: 'item.completed', item: { type: 'agent_message', text: output } },
    { type: 'turn.completed' },
  ])
    console.log(JSON.stringify(row));
} else if (driver === 'antigravity') {
  console.log(JSON.stringify({ event: 'init', conversation_id: session, init: { cwd: process.cwd() } }));
  console.log(
    JSON.stringify({
      event: 'result',
      result: { status: 'SUCCESS', response: '', conversation_id: session, structured_output: content },
    }),
  );
} else {
  console.log(
    JSON.stringify({
      type: 'result',
      result: output,
      is_error: false,
      session_id: session,
      modelUsage: { 'fixture-claude': {} },
    }),
  );
}
