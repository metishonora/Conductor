// From a new specification to changed code, through the screen only. Synthetic documents, no model.
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdir, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { scene, home, axe } from './browser.mjs';

const names = ['SignalRx', 'LightCtrl', 'Dimmer', 'DoorLock', 'MirrorCtrl'];
async function setup(root) {
  const made = spawnSync(
    process.env.PYTHON || 'python3',
    [
      '-BS',
      '-c',
      'import sys; from pathlib import Path; from engine import study; study.sample(Path(sys.argv[1]).resolve())',
      root,
    ],
    { cwd: home, encoding: 'utf8' },
  );
  assert.equal(made.status, 0, made.stderr);
  for (const name of names) {
    await mkdir(join(root, 'work', name), { recursive: true });
    await writeFile(join(root, 'work', name, name + '.c'), '/* Synthetic fixture only. */\n');
  }
  await writeFile(join(root, 'work', 'Dimmer', 'Dimmer.h'), '/* Synthetic fixture only. */\n');
}
const flow = scene(
  async ({ p, shot }) => {
    await p.context().grantPermissions(['clipboard-read', 'clipboard-write']);
    const dialog = p.locator('dialog');
    const button = (name, from = p) => from.getByRole('button', { name, exact: true });
    const module = (name) =>
      p
        .locator('.modules > li')
        .filter({ hasText: name + ' ' })
        .first();
    const pick = (name) => p.getByRole('checkbox', { name: name + ' 고르기' });
    const clip = () => p.evaluate(() => navigator.clipboard.readText());
    const task = (name) => p.locator('.tree button').filter({ hasText: name });
    const check = async (name) => {
      if (!(await p.evaluate(() => !!window.axe))) await p.evaluate(axe);
      const report = await p.evaluate(async () => {
        await document.fonts.ready;
        const { violations } = await window.axe.run({
          runOnly: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'],
        });
        return {
          issues: violations.map((v) => v.id + ' ' + v.nodes[0]?.html.slice(0, 120)),
          overflow: document.documentElement.scrollWidth > innerWidth,
        };
      });
      await shot(name);
      assert.deepEqual(report, { issues: [], overflow: false });
    };

    // Changes are grouped by module, and each appears once.
    await p.locator('.side .home').filter({ hasText: 'Beacon' }).click();
    await button('변경점 찾기').click();
    await p.getByText('모듈 4개에 맡길 일이 남았어요.').waitFor();
    assert.equal(await p.locator('.tabs').count(), 0);
    await module('SignalRx').locator('ins').getByText('400 ms').waitFor();
    await module('SignalRx').locator('.struck').getByText('debug flag').waitFor();
    await module('LightCtrl')
      .getByText(/SignalRx에서 받는 RxValid의 조건이 바뀌었어요.*RX-030/)
      .waitFor();
    await button('담당자에게 물어볼 것 4건 복사').click();
    await p.getByText('복사했어요').waitFor();
    assert.match(
      await clip(),
      /^Beacon 2\.0 사양 확인 요청\n\n1\. .*RX-030[^]*2쪽: RX-030 Rule Clear[^]*\n\n4\. /,
    );
    await check('spec-modules');
    await p.setViewportSize({ width: 390, height: 844 });
    await check('spec-modules-390');
    await p.setViewportSize({ width: 1440, height: 900 });

    // A module can be set aside and brought back.
    await pick('MirrorCtrl').check();
    await button('작업 필요 없음').click();
    await p.getByText('모듈 3개에 맡길 일이 남았어요.').waitFor();
    await p.getByText('작업이 필요 없다고 한 모듈 1개').click();
    await button('되돌리기').click();
    await p.getByText('모듈 4개에 맡길 일이 남았어요.').waitFor();

    // Answer an optional question before its module is assigned.
    await button('답하기', module('MirrorCtrl')).last().click();
    await p.getByText('모듈을 배정하면 이 답이 함께 전달돼요.').waitFor();
    await dialog.getByRole('textbox', { name: '답변' }).fill('FOLD로 표시');
    await button('답만 저장', dialog).click();
    await dialog.waitFor({ state: 'hidden' });
    await module('MirrorCtrl').getByText('FOLD로 표시').waitFor();
    await button('담당자에게 물어볼 것 3건 복사').waitFor();

    // Assign three modules. Only the one without a question can start.
    for (const name of ['SignalRx', 'LightCtrl', 'Dimmer']) await pick(name).check();
    await button('모듈 3개 배정').click();
    await dialog.getByText('SignalRx와 같은 질문').waitFor();
    await check('spec-assign');
    await button('바꾸기', dialog.locator('li').filter({ hasText: 'Dimmer' })).click();
    await dialog.getByRole('checkbox', { name: 'Dimmer/Dimmer.h 읽기만' }).check();
    await check('spec-assign-files');
    await button('만들고 1개 실행', dialog).click();
    await dialog.waitFor({ state: 'hidden' });
    await task('Dimmer').getByText('검증 전').waitFor({ timeout: 15000 });
    await button('맡길 것 1건 남음').waitFor();

    // The question card says who hears the answer and copies the question.
    await p.getByText('SignalRx, LightCtrl에 전달돼요.').waitFor({ state: 'detached' });
    const answer = p.getByRole('textbox', { name: '답변', exact: true });
    await p.locator('.turn .quote').first().waitFor();
    await button('질문 복사').click();
    assert.match(await clip(), /RX-030에 적용할 기준[^]*2쪽/);
    await answer.fill('400 ms');
    await p.getByText('SignalRx, LightCtrl에 전달돼요.').waitFor();
    await check('spec-question');
    await button('답하고 2개 실행').click();
    await task('LightCtrl').getByText('검증 전').waitFor({ timeout: 20000 });
    await task('SignalRx').getByText('검증 전').waitFor({ timeout: 20000 });

    // One requirement from the document to the work, and a different answer with its effect.
    await task('SignalRx').click();
    await p.getByText('전달되는 내용').click();
    await button('RX-030').click();
    await dialog
      .locator('.trail p')
      .getByText(/^400 ms/)
      .waitFor();
    await dialog.locator('.trailTask').nth(1).waitFor();
    await check('spec-requirement');
    await button('답 바꾸기', dialog).click();
    await dialog.getByText('SignalRx, LightCtrl의 결과는 다시 실행해야 맞아요.').waitFor();
    await dialog.getByRole('textbox', { name: '답변' }).fill('500 ms');
    await check('spec-change');
    await button('답만 저장', dialog).click();
    await dialog.waitFor({ state: 'hidden' });
    await task('SignalRx').getByText('다시 확인').waitFor();
    await task('LightCtrl').getByText('다시 확인').waitFor();
    assert.equal(await p.locator('.side .home .note').count(), 0);
  },
  { setup },
);

// Code that a run changed can be read afterwards.
const code = scene(async ({ p, shot, root }) => {
  await writeFile(join(root, 'connect.toml'), ''); // Nothing runs by itself, so the person writes it down.
  await p.locator('.side .home').filter({ hasText: 'Light' }).click();
  await p.locator('.tree button').filter({ hasText: 'LightCtrl' }).click();
  await p.getByRole('button', { name: '고치게 하기' }).click();
  const view = p.getByRole('button', { name: '바뀐 코드 보기' });
  await view.first().waitFor({ timeout: 15000 });
  await view.last().click();
  await p.locator('dialog .added').first().waitFor();
  await p.locator('dialog .removed').first().waitFor();
  await shot('spec-code');
  await p.getByRole('button', { name: '닫기' }).click();

  // The person's own build and SIL result, first good and then bad.
  const dialog = p.locator('dialog');
  const row = p.locator('.tree button').filter({ hasText: 'LightCtrl' });
  const pick = (kind, word) =>
    dialog.getByRole('group', { name: kind }).getByRole('radio', { name: word }).check();
  await p.getByRole('button', { name: '빌드, SIL 결과 적기' }).click({ timeout: 15000 });
  await pick('빌드', '통과');
  await dialog.getByRole('button', { name: '저장', exact: true }).click();
  await p.getByText('직접 확인').waitFor();
  await row.getByText('빌드 통과').waitFor();
  await p.getByRole('button', { name: '빌드, SIL 결과 고치기' }).click();
  await pick('SIL', '통과');
  await dialog.getByRole('button', { name: '저장', exact: true }).click();
  await row.getByText('검증 통과').waitFor();
  await p.getByRole('button', { name: '빌드, SIL 결과 고치기' }).click();
  await pick('SIL', '실패');
  await dialog.getByRole('textbox', { name: '메모' }).fill('3번 시험에서 램프가 꺼지지 않음');
  await shot('spec-check');
  await dialog.getByRole('button', { name: '저장', exact: true }).click();
  await row.getByText('검증 실패').waitFor();
  await p.locator('.turn h2').getByText('빌드 통과, SIL 실패').waitFor();
  await shot('spec-checked');
  await p.getByRole('button', { name: '빌드, SIL 결과 고치기' }).click();
  await dialog.getByRole('button', { name: '저장하고 고치게 하기' }).click();
  await p.locator('.mine').getByText('SIL 실패를 고쳐 주세요.').waitFor();
});
// An alert only for something new, only while the person looks elsewhere. The system popup is replaced.
// AlertSwitch reads the initial permission on mount, before the first screen is visible.
function mockNotifications() {
  window.sent = [];
  window.away = false;
  document.hasFocus = () => !window.away;
  window.Notification = class {
    static permission = 'default';
    static async requestPermission() {
      return (this.permission = 'granted');
    }
    constructor(title) {
      window.sent.push(title);
      window.last = this;
    }
    close() {}
  };
}
const alerts = scene(
  async ({ p }) => {
    const sent = () => p.evaluate(() => window.sent);
    await p.getByRole('button', { name: '알림 켜기' }).click();
    await p.getByRole('button', { name: '알림 켜기' }).waitFor({ state: 'detached' });
    assert.deepEqual(await sent(), []);
    await p.locator('.side .home').filter({ hasText: 'Light' }).click();
    await p.locator('.tree button').filter({ hasText: 'SignalRx' }).click();
    await p.evaluate(() => (window.away = true));
    await p.getByRole('button', { name: '고치게 하기' }).click();
    await p.locator('.side').getByRole('button', { name: '현황' }).click();
    await p.waitForFunction(() => window.sent.length, null, { timeout: 15000 });
    assert.deepEqual(await sent(), ['SignalRx 보류됨']);
    await p.evaluate(() => window.last.onclick());
    await p.locator('h1').getByText('SignalRx').waitFor();
  },
  { initScript: mockNotifications },
);
await Promise.all([flow, code, alerts]);
console.log(
  'PASS: changes by module, set aside, answer first, assign, start the free one, shared answer, requirement history, changed answer, copied questions, changed code, own build and SIL result, alerts, 7 audits',
);
