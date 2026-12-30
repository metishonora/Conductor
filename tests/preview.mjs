import { scene, axe } from './browser.mjs';
import { readFile, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import assert from 'node:assert/strict';

await scene(async ({ p, shot, root, errors }) => {
  await p.evaluate(axe);
  const click = (name, zone = p) => zone.getByRole('button', { name, exact: true }).click();
  const dialog = p.locator('dialog[open]');
  const check = async (label) => {
    const result = await p.evaluate(async () => {
      await document.fonts.ready;
      const violations = (
        await window.axe.run({ runOnly: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'] })
      ).violations.map((v) => [v.id, v.nodes[0]?.html.slice(0, 160)]);
      const overflow = [
        ...document.querySelectorAll(
          'body,main,dialog[open],.modalBody,header.topbar,.conversation,.chatScroll,.rail,.compose',
        ),
      ]
        .filter((node) => node.scrollWidth > node.clientWidth + 1)
        .map((n) => n.className || n.tagName);
      return { violations, overflow };
    });
    assert.deepEqual(result, { violations: [], overflow: [] }, label + JSON.stringify(result));
  };
  for (const [width, height] of [
    [320, 710],
    [390, 844],
    [700, 850],
    [768, 1024],
    [1024, 768],
    [1280, 720],
    [1366, 768],
    [1920, 1080],
  ]) {
    await p.setViewportSize({ width, height });
    await check('overview ' + width);
    if ([390, 1024, 1366].includes(width)) await shot('preview-' + width);
    await click('작업 지시');
    await check('instruction ' + width);
    await p.keyboard.press('Escape');
    if (width <= 1000) {
      await click('대화 및 실행 기록 열기');
      await check('chat ' + width);
      await click('패널 닫기');
    }
    if (width >= 1024) {
      const box = await p.locator('tr[data-module=WiperCtrl]').boundingBox();
      if (width >= 1280 && height >= 768)
        assert.ok(box.y + box.height <= height, 'last row not visible ' + width);
    }
  }
  await p.setViewportSize({ width: 1440, height: 900 });
  const text = p.getByRole('textbox', { name: '코디네이터 메시지' });
  await text.fill('초안 대상 고정');
  await text.evaluate((el) =>
    el.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', isComposing: true, bubbles: true })),
  );
  assert.equal(await text.inputValue(), '초안 대상 고정');
  await p.locator('tr[data-module=SignalRx] .moduleName').click();
  await click('모듈 대화', dialog);
  assert.equal(await p.locator('aside .scope').innerText(), '전체 프로젝트');
  assert.equal(await text.inputValue(), '초안 대상 고정');
  await text.fill('');
  await p.locator('tr[data-module=SignalRx] .moduleName').click();
  await click('모듈 대화', dialog);
  assert.equal(await p.locator('aside .scope').innerText(), 'SignalRx');
  await text.fill('진행 상황');
  await text.press('Enter');
  await p
    .locator('.reply')
    .getByText(/SignalRx/)
    .waitFor();
  assert.doesNotMatch(await p.locator('.reply').innerText(), /DoorLock|WiperCtrl|LightCtrl/);
  await click('작업 지시', p.locator('main'));
  for (const name of ['SignalRx', 'LightCtrl', 'WiperCtrl']) {
    await dialog.getByRole('checkbox', { name: name + ' 대상', exact: true }).check();
  }
  await click('3개 작업 실행', dialog);
  const waiting = p.locator('.activityItem').filter({ hasText: 'WiperCtrl' }).first();
  await click('대기 취소', waiting);
  await p
    .locator('.activityItem')
    .filter({ hasText: 'WiperCtrl' })
    .getByText('취소됨', { exact: true })
    .waitFor();
  const file = join(root, 'work', 'SignalRx', 'SignalRx.c');
  const prev = await readFile(file, 'utf8');
  await writeFile(file, prev + '\n/* direct revision */\n');
  const row = p.locator('tr[data-module=SignalRx]');
  await row.getByText('파일 변경', { exact: true }).waitFor();
  await row.getByText('재검토', { exact: true }).waitFor({ timeout: 11000 });
  assert.match(await readFile(file, 'utf8'), /direct revision/);
  await row.locator('.moduleName').click();
  await click('수정본 확정', dialog);
  await writeFile(file, prev + '\n/* second revision */\n');
  await click('수정본 확정', dialog);
  await dialog.getByRole('alert').waitFor();
  assert.match(await dialog.getByRole('alert').innerText(), /변경/);
  assert.match(await readFile(file, 'utf8'), /second revision/);
  const expected = errors.findIndex((e) => e.includes('409'));
  if (expected >= 0) errors.splice(expected, 1);
  await p.keyboard.press('Escape');
  await click('서버 종료');
  await click('서버 종료', dialog);
  await p.getByText('로컬 서버를 종료했어요.').waitFor();
  console.log(
    'PASS: 8 sizes, 20 accessibility checks, IME, draft scope, cancel, manual edit, stale confirmation',
  );
});
