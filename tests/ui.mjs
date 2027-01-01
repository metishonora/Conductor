/* The interactive screen, driven the way a person uses it, against the demo workspace. */
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { readFile, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { scene, home, axe, start } from './browser.mjs';

// A finished run that also left an undeclared file, so its edit is kept as a draft instead of applied.
const makeDraft = String.raw`
import sys
from pathlib import Path
from unittest.mock import patch
from engine import runner,agents
def foreign(root,settings,mode,run,packet,previous,simulation):
    stage=run["_cwd"]
    (stage/"SignalRx.c").write_bytes(b"/* PRIVATE DRAFT */\r\nint rx_ok = 1;\r\n")
    (stage/"SignalRx.o").write_bytes(b"synthetic")
    return previous or "fixture-id",dict(state="done",summary="work",verification="unverified",evidence="local",remaining="na",attempts="no"),{"model":None,"effort":None}
with patch.object(agents,"call",side_effect=foreign):
    row=runner.run_one(Path(sys.argv[1]).resolve(),"T01",redo=True,simulation={"fix":"fixture"})
assert row["state"]=="failed",row
`;
// An answer that never came. The board keeps a safe code, not the cause.
const unanswered = String.raw`
import sys
from pathlib import Path
from engine import records
root=Path(sys.argv[1]).resolve()
with records.transaction(root) as (b,_):
    m=[x for x in b["desk"]["messages"] if x["role"]=="coordinator"][-1]
    m.update(state="failed",text="코디네이터 요청 실패 · CHAT312-TYPE",proposal=None)
    records.save(root,b)
`;
const sizes = [
  [320, 710],
  [390, 844],
  [768, 1024],
  [1024, 768],
  [1280, 720],
  [1920, 1080],
];
let audits = 0;

function tools(p, shot) {
  const dialog = p.locator('dialog[open]');
  const button = (name, zone = p) => zone.getByRole('button', { name, exact: true });
  const click = (name, zone) => button(name, zone).click();
  const side = p.locator('.side');
  const group = (title) =>
    side.locator('nav section').filter({ has: p.getByRole('heading', { name: title, exact: true }) });
  const task = (name) => side.locator('nav button').filter({ hasText: name });
  const say = async (text) => {
    const box = p.getByRole('textbox', { name: '코디네이터에게 보낼 메시지' });
    await box.fill(text);
    await box.press('Enter');
  };
  const check = async (label) => {
    audits += 1;
    if (!(await p.evaluate(() => !!window.axe))) await p.evaluate(axe);
    const result = await p.evaluate(async () => {
      await document.fonts.ready;
      const report = await window.axe.run({ runOnly: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'] });
      return {
        violations: report.violations.map((v) => [v.id, v.nodes[0]?.html.slice(0, 160)]),
        overflow: [
          ...document.querySelectorAll(
            'body,main,dialog[open],.modalBody,.scroll,.dock,.composer,.side',
          ),
        ]
          .filter((n) => n.clientWidth && n.scrollWidth > n.clientWidth + 1)
          .map((n) => n.className || n.tagName),
      };
    });
    assert.deepEqual(result, { violations: [], overflow: [] }, label + ' ' + JSON.stringify(result));
    await shot(label);
  };
  return { dialog, button, click, side, group, task, say, check };
}

// Phase 2.3: exercise navigation, persistence and the exact registered scope.
await scene(
  async ({ p, shot }) => {
    const { dialog, click, button, side, group, task, say, check } = tools(p, shot);
    const home = () => side.locator('.home').click();
    const field = (name) => p.getByRole('textbox', { name, exact: true });
    const answer = field('답변');
    const reach = p.getByRole('checkbox', { name: 'WiperCtrl' });
    await answer.fill('500ms');
    await reach.check();
    for (let i = 0; i < 4; i++) await p.locator('.later').click();
    assert.equal(await answer.inputValue(), '500ms');
    await task('WiperCtrl').click();
    await field('WiperCtrl에 보낼 지시').fill('와이퍼 확인');
    await task('LightCtrl').click();
    assert.equal(await field('LightCtrl에 보낼 지시').inputValue(), '');
    await task('MirrorCtrl').click();
    await p.reload();
    assert.equal(await answer.inputValue(), '500ms');
    assert.ok(await reach.isChecked());
    await click('답만 저장');
    await answer.waitFor({ state: 'hidden' });
    await task('WiperCtrl').click();
    assert.equal(await field('WiperCtrl에 보낼 지시').inputValue(), '와이퍼 확인');
    await task('LightCtrl').click();
    await click('넘어가기');
    await group('끝남').getByText('LightCtrl').waitFor();
    await p.reload();
    await p.getByText('넘어간 지적 1건').click();
    assert.match(await p.locator('details[open]').innerText(), /LightCtrl.c:6/);
    await check('review-history');
    await p.setViewportSize({ width: 320, height: 710 });
    await check('review-history-mobile');
    await click('내 차례로 복원');
    await button('고치게 하기').waitFor();
    await p.setViewportSize({ width: 1440, height: 900 });
    await p.reload();
    await group('내 차례').getByText('LightCtrl').waitFor();
    await home();
    await say('SignalRx와 LightCtrl 타임아웃 점검 작업을 등록해줘');
    await click('고치기');
    await field('기능 이름').fill('통신 진단');
    await field('목표').fill('경계값 501ms 확인');
    await click('2개 작업 추가', dialog);
    await button('2개 실행').waitFor();
    await p.reload();
    const proposal = p.locator('.proposal');
    await proposal.getByText('통신 진단', { exact: true }).waitFor();
    assert.match(await proposal.innerText(), /경계값 501ms 확인/);
    assert.equal(await group('시작 전').locator('button').filter({ hasText: '통신 진단' }).count(), 2);
    await check('registered-plan');
    await proposal.locator('li').filter({ hasText: '501ms' }).getByRole('button').click();
    assert.equal(await p.locator('.goal').innerText(), '경계값 501ms 확인');
  },
  { one: true },
);

await scene(
  async ({ p, shot, root, server }) => {
    const { dialog, button, click, side, group, task, say, check } = tools(p, shot);
    for (const [width, height] of sizes) {
      await p.setViewportSize({ width, height });
      await check('home-' + width);
    }
    await p.setViewportSize({ width: 390, height: 844 });
    await click('작업 목록');
    await check('menu-390');
    await task('DoorLock').click();
    await check('task-390');
    await p.setViewportSize({ width: 1440, height: 900 });
    await side.locator('.home').click();

    // Enter while composing Hangul must not send.
    const box = p.getByRole('textbox', { name: '코디네이터에게 보낼 메시지' });
    await box.fill('조합 중');
    await box.evaluate((el) =>
      el.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', isComposing: true, bubbles: true })),
    );
    assert.equal(await box.inputValue(), '조합 중');

    // One answer reaches two tasks and starts both.
    assert.equal(await group('내 차례').locator('button').count(), 4);
    await p.getByRole('textbox', { name: '답변', exact: true }).fill('OFF로 둔다');
    await p.getByRole('checkbox', { name: 'WiperCtrl' }).check();
    await click('답하고 2개 실행');
    await group('진행 중').getByText('WiperCtrl').waitFor();
    await task('MirrorCtrl').click();
    await click('멈추기');
    await group('멈춤').getByText('MirrorCtrl').waitFor({ timeout: 12000 });
    await p.getByText('전달되는 내용').click();
    await p.getByText('OFF로 둔다').first().waitFor();

    // A finding is fixed or skipped; skipping survives a reload.
    await task('LightCtrl').click();
    await click('넘어가기');
    await group('끝남').getByText('LightCtrl').waitFor();
    await p.reload();
    await group('끝남').getByText('LightCtrl').waitFor();
    await task('SignalRx').click();
    await click('고치게 하기');
    await group('진행 중').getByText('SignalRx').waitFor();
    await p
      .locator('.turn')
      .getByText('생성 영역이라 경계 조건을 직접 수정할 수 없어요.')
      .waitFor({ timeout: 12000 });
    await p.locator('.turn .basis').filter({ hasText: '생성 원본의 조건' }).waitFor();

    // A proposal adds tasks without running them.
    await side.locator('.home').click();
    await say('SignalRx와 LightCtrl 타임아웃 점검 작업을 등록해줘');
    await click('고치기');
    await check('proposal');
    await p.keyboard.press('Escape');
    await click('2개 작업 추가');
    await button('2개 실행').waitFor();
    assert.equal(await group('시작 전').locator('button').count(), 2);
    await click('2개 실행');
    await group('진행 중').locator('button').nth(1).waitFor();
    for (const name of ['작업 직접 추가', '결정']) {
      await click(name, side);
      await dialog.waitFor();
      await check(name);
      await p.keyboard.press('Escape');
    }

    // The board shows the same threads hanging from the coordinator.
    await click('현황', side);
    assert.equal(await p.locator('.map li').count(), 7);
    await check('board');
    await p.setViewportSize({ width: 390, height: 844 });
    await check('board-390');
    await p.setViewportSize({ width: 1440, height: 900 });

    // A guide is edited, kept while moving around, saved, seen on disk and restored.
    await click('역할과 지침', side);
    await click('설계 및 구현');
    const guide = p.getByRole('textbox', { name: '설계 및 구현 지침' });
    const original = await guide.inputValue();
    assert.match(original, /이름 있는 상수/);
    await guide.fill('빌드는 make sil 로 한다.');
    await click('현황', side);
    await click('역할과 지침', side);
    await p.getByRole('button', { name: /설계 및 구현/ }).click();
    assert.equal(await guide.inputValue(), '빌드는 make sil 로 한다.');
    await check('roles');
    await click('저장');
    await button('기본으로 되돌리기').waitFor();
    assert.match(await readFile(join(root, 'guides', 'implementation.md'), 'utf8'), /make sil/);
    await click('기본으로 되돌리기');
    await button('기본으로 되돌리기').waitFor({ state: 'hidden' });
    assert.equal(await guide.inputValue(), original);
    await click('코드 리뷰');
    await p.getByLabel('코드 리뷰 추론 강도').selectOption('medium');
    await p.locator('.toastArea').getByText('저장').waitFor();
    await p.setViewportSize({ width: 390, height: 844 });
    await check('roles-390');
    await p.setViewportSize({ width: 1440, height: 900 });
    await side.locator('.home').click();

    // Each thread gets its own words, which can be changed before they are sent.
    await group('진행 중').waitFor({ state: 'hidden', timeout: 20000 });
    await say('DoorLock이랑 WiperCtrl 실행해줘');
    await click('지시 고치기');
    await p.getByRole('textbox', { name: 'WiperCtrl에 전달할 지시' }).fill('주차 위치만 확인');
    await click('2개 스레드에 맡기기');
    await p.locator('.handed').last().getByText('주차 위치만 확인').waitFor();
    await check('handed');
    await task('WiperCtrl').click();
    await p.locator('.mine').getByText('주차 위치만 확인').waitFor({ timeout: 20000 });
    await side.locator('.home').click();

    // Quitting keeps the queue, and nothing resumes until asked.
    // Both use a model that is limited to one run, so the second has to wait.
    await group('진행 중').waitFor({ state: 'hidden', timeout: 20000 });
    await say('DoorLock이랑 WiperCtrl 실행해줘');
    await click('2개 스레드에 맡기기');
    await group('진행 중').getByText('차례 기다림').first().waitFor();
    await click('끄기', side);
    await click('끄기', dialog);
    await p.getByRole('heading', { name: 'Conductor를 껐어요.' }).waitFor();
    await server.done;
    const again = await start(root);
    try {
      await p.goto(again.url);
      await check('held');
      await click('이어서 진행');
      await button('이어서 진행').waitFor({ state: 'hidden' });
    } finally {
      await again.stop();
    }
  },
  { one: true },
);

await scene(
  async ({ p, shot, root }) => {
    const { dialog, button, click, side, group, task, check } = tools(p, shot);
    const file = join(root, 'work', 'SignalRx', 'SignalRx.c');
    const original = await readFile(file);
    const seed = () => {
      const made = spawnSync(process.env.PYTHON || 'python3', ['-BS', '-c', makeDraft, root], {
        cwd: home,
        encoding: 'utf8',
      });
      assert.equal(made.status, 0, made.stderr);
    };
    await task('SignalRx').click();
    seed();
    await button('바뀐 부분 보기').first().click();
    await dialog.locator('.diffFile').waitFor();
    await check('draft');
    await click('버리기', dialog);
    await click('버리기 확인', dialog);
    await dialog.waitFor({ state: 'hidden' });
    assert.deepEqual(await readFile(file), original);
    seed();
    await button('바뀐 부분 보기').first().click();
    await click('변경본 적용', dialog);
    await click('적용 확인', dialog);
    await dialog.waitFor({ state: 'hidden' });
    assert.match(await readFile(file, 'utf8'), /PRIVATE DRAFT/);

    // A manual edit can be confirmed once the review holding the file has ended.
    await p.getByText('새 세션에서 코드를 읽고 있어요').waitFor();
    await writeFile(file, '/* direct revision */\n');
    await button('이대로 확정').waitFor();
    assert.ok(await button('이대로 확정').isDisabled());
    await button('이대로 확정').click({ timeout: 15000 });
    await button('이대로 확정').waitFor({ state: 'hidden' });
    assert.match(await readFile(file, 'utf8'), /direct revision/);

    // A new module waits for its file.
    await click('작업 직접 추가', side);
    await dialog.getByRole('combobox', { name: '모듈', exact: true }).fill('CabinLamp');
    for (const [name, text] of [
      ['기능 이름', '실내등'],
      ['목표', '해제 구현'],
      ['대상 파일', 'Lamp.c'],
      ['완료 조건', '소등'],
    ])
      await dialog.getByRole('textbox', { name, exact: true }).fill(text);
    await click('1개 작업 추가', dialog);
    await dialog.waitFor({ state: 'hidden' });
    await task('CabinLamp').click();
    await p.getByText('work/CabinLamp/Lamp.c').waitFor();
    await writeFile(join(root, 'work', 'CabinLamp', 'Lamp.c'), '/* ready */');
    await group('시작 전').getByText('CabinLamp').waitFor();
  },
  { one: true },
);
// One coordinator per specification, one version for all of them.
await scene(async ({ p, shot, root }) => {
  const { dialog, button, click, side, task, check } = tools(p, shot);
  const lead = (name) => side.locator('.home').filter({ hasText: name });
  const tell = async (name, text) => {
    const box = p.getByRole('textbox', { name: name + ' 코디네이터에게 보낼 메시지' });
    await box.fill(text);
    return box;
  };
  await p.getByRole('heading', { name: /내 답을 기다려요/ }).waitFor();
  assert.equal(await p.locator('.map').count(), 2);
  await check('areas-board');
  await lead('Light').click();
  await task('SignalRx').waitFor();
  assert.equal(await side.locator('.tree button').count(), 2);
  await tell('Light', 'Light에만 쓰던 말');
  await lead('Body').click();
  await side.locator('.tree button').nth(2).waitFor();
  assert.equal(await side.locator('.tree button').count(), 3);
  await (await tell('Body', '진행 상황 알려줘')).press('Enter');
  await p.locator('.theirs').getByText('DoorLock').waitFor();
  assert.doesNotMatch(await p.locator('.theirs').innerText(), /SignalRx/);
  const broken = spawnSync('python3', ['-BS', '-c', unanswered, root], { cwd: home, encoding: 'utf8' });
  assert.equal(broken.status, 0, broken.stderr);
  await p.locator('.theirs code').getByText('CHAT312-TYPE').waitFor();
  await check('unanswered');
  await click('다시 보내기');
  await p.locator('.theirs').nth(1).getByText('DoorLock').waitFor();
  assert.equal(await button('다시 보내기').count(), 0);
  await lead('Light').click();
  assert.equal(await p.locator('.mine, .theirs').count(), 0);
  assert.equal(await p.locator('.composer textarea').inputValue(), 'Light에만 쓰던 말');

  // One answer can still cross to another coordinator.
  await lead('Body').click();
  await p.getByRole('textbox', { name: '답변', exact: true }).fill('OFF');
  await p.getByText('다른 코디네이터의 스레드').click();
  await p.getByRole('checkbox', { name: 'SignalRx' }).check();
  await check('areas-reach');
  await click('답만 저장');
  await lead('Light').click();
  await p
    .getByText('결정을 SignalRx, MirrorCtrl에 전달했어요.')
    .or(p.getByText('결정을 MirrorCtrl, SignalRx에 전달했어요.'))
    .waitFor();

  // A new coordinator, its first thread and its own guide.
  await click('코디네이터 추가', side);
  await dialog.getByRole('textbox', { name: '이름' }).fill('Charge');
  await click('추가', dialog);
  await p.getByRole('heading', { name: 'Charge에서 무엇을 할까요?' }).waitFor();
  await click('작업 직접 추가', side);
  await dialog.getByRole('combobox', { name: '모듈', exact: true }).fill('ChargePortLamp');
  for (const [name, text] of [
    ['기능 이름', '충전구 램프'],
    ['목표', '점등 조건 확인'],
    ['대상 파일', 'Lamp.c'],
    ['완료 조건', '점등'],
  ])
    await dialog.getByRole('textbox', { name, exact: true }).fill(text);
  await click('1개 작업 추가', dialog);
  await dialog.waitFor({ state: 'hidden' });
  await task('ChargePortLamp').waitFor();
  await click('역할과 지침', side);
  await click('Charge', p.locator('.tabs'));
  await p.getByRole('textbox', { name: 'Charge 지침' }).fill('충전 상태 이름은 사양 표기를 따른다.');
  await click('저장');
  await button('비우기').waitFor();
  assert.match(await readFile(join(root, 'guides', 'A03.md'), 'utf8'), /충전 상태/);
  await check('areas-guide');

  // The version moves for everyone; finished work of the old one is folded away.
  await lead('Light').click();
  await task('LightCtrl').click();
  await click('넘어가기');
  await click('현황', side);
  await click('버전 바꾸기');
  await dialog.getByRole('textbox', { name: '사양 버전' }).fill('2.4');
  await click('저장', dialog);
  await p.getByText('사양 2.4').waitFor();
  await p.getByText('이전 버전에서 끝난 스레드 1개').waitFor();
  await p.getByText('2.3 버전.').first().waitFor();
  await check('areas-version');
  await p.setViewportSize({ width: 390, height: 844 });
  await check('areas-board-390');
  await click('작업 목록');
  await check('areas-menu-390');
});
// The two documents are compared without a model, and every change ends up somewhere.
await scene(async ({ p, shot }) => {
  const { dialog, button, click, side, check } = tools(p, shot);
  await click('버전 바꾸기');
  await dialog.getByRole('textbox', { name: '사양 버전' }).fill('2.4');
  await click('저장', dialog);
  await p.locator('.specLink').first().click();
  await p.locator('.modules ins').getByText('400ms').waitFor();
  await p.locator('.modules ins s').getByText('500ms').waitFor();
  assert.equal(await p.locator('.modules > li').count(), 2);
  await check('changes');
  await button('그 밖의 변경 2').click();
  assert.equal(await p.locator('.changes ins').getByText('400ms').count(), 0);
  await p.locator('.changes ins').getByText('60%').waitFor();
  await p.getByRole('checkbox', { name: /변경 4/ }).check();
  await click('작업 필요 없음');
  await button('제외한 것 1').click();
  await click('남은 것으로 되돌리기');
  await button('그 밖의 변경 2').click();
  await p.getByRole('checkbox', { name: /변경 4/ }).check();
  await click('작업 필요 없음');
  await p.getByRole('checkbox', { name: /변경 2/ }).check();
  await click('작업으로 나누기');
  await p
    .locator('.proposal')
    .getByText(/변경 2 · p\.4/)
    .waitFor();
  await click('1개 작업 추가');
  await p.getByRole('button', { name: '맡길 것 2건 남음' }).click();
  await button('맡긴 것 1').click();
  assert.equal(await p.locator('.takers').count(), 1);
  await p.setViewportSize({ width: 390, height: 844 });
  await check('changes-390');
  await p.locator('.takers .link').first().click();
  await p.locator('h1').getByText('LightCtrl').waitFor();
  await p.setViewportSize({ width: 1440, height: 900 });
  await side.getByRole('button', { name: /^Body/ }).click();
  await click('변경점 찾기');
  await p.locator('.modules ins').getByText('OFF로 둔다').waitFor();
});
// A file name opens the editor at its line. The stand-in only writes down what it was asked.
await scene(async ({ p, shot, root }) => {
  const app = join(root, 'editor.mjs');
  await writeFile(
    app,
    '#!/usr/bin/env node\nimport { writeFileSync } from "node:fs";\nwriteFileSync(import.meta.dirname + "/asked.json", JSON.stringify(process.argv.slice(2)));\n',
    { mode: 0o755 },
  );
  const config = join(root, 'config.toml');
  await writeFile(config, (await readFile(config, 'utf8')).replace("app = ''", `app = '${app}'`));
  await p
    .locator('.side, nav')
    .getByRole('button', { name: /^Light/ })
    .first()
    .click();
  await p.locator('.tree button', { hasText: 'LightCtrl' }).click();
  assert.equal(await p.getByText('지적 보기').count(), 0); // It is already waiting for an answer.
  await shot('file-link');
  await p.locator('.turn').getByRole('button', { name: 'LightCtrl/LightCtrl.c:6' }).click();
  await p.getByText('LightCtrl.c를 열었어요.').waitFor();
  let asked;
  for (let i = 0; i < 40 && !asked; i++) {
    asked = await readFile(join(root, 'asked.json'), 'utf8').then(JSON.parse, () => null);
    await p.waitForTimeout(100);
  }
  assert.deepEqual(asked, [
    join(root, 'work'),
    '--goto',
    join(root, 'work', 'LightCtrl', 'LightCtrl.c') + ':6',
  ]);
});

// A live run tells what it is doing, how long, and when it has gone quiet.
await scene(async ({ p, errors }) => {
  let still = 5;
  await p.route('**/api/state', async (route) => {
    const headers = { ...route.request().headers() };
    delete headers['if-none-match'];
    const res = await route.fetch({ headers });
    const d = await res.json();
    const ago = (m) => new Date(Date.now() - m * 60000).toISOString();
    const t = d.tasks.find((x) => x.module === 'DoorLock');
    t.state = 'running';
    Object.assign(t.history[0], {
      state: 'running',
      report: null,
      ended: null,
      started: ago(12.5),
      events: [{ seq: 1, kind: 'command_started', time: ago(still) }],
    });
    await route.fulfill({ response: res, json: d });
  });
  await p.reload();
  await p
    .locator('.side .tree button', { hasText: 'DoorLock' })
    .or(p.getByRole('button', { name: 'Body' }))
    .first()
    .click();
  await p.locator('.tree button', { hasText: 'DoorLock' }).click();
  const line = p.locator('.working');
  await line.getByText('5분 동안 새 움직임이 없어요.').waitFor();
  assert.match(await line.innerText(), /명령을 실행하고 있어요\. 12분째/);
  await p.screenshot({ path: join(home, 'test-results', 'working.png') });
  still = 0;
  await line.getByText('새 움직임이 없어요.').waitFor({ state: 'hidden' });
  assert.deepEqual(errors, []);
});

console.log(
  'PASS: answer, stop, fix, skip, propose, guides, briefs, board, restart, draft, manual edit, new module, several coordinators, changes, ' +
    audits +
    ' audits',
);
