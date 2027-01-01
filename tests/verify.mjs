// From a finished result to test cases, a build, SIL and the board. Practice scripts, no equipment.
import assert from 'node:assert/strict';
import { readFile, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { scene, axe } from './browser.mjs';

await scene(async ({ p, shot, root }) => {
  await p.context().grantPermissions(['clipboard-read', 'clipboard-write']);
  const dialog = p.locator('dialog');
  const main = p.locator('main');
  const button = (name, from = p) => from.getByRole('button', { name, exact: true });
  const task = (name) => p.locator('.tree button').filter({ hasText: name }).click();
  const turn = (label) => main.locator('.turn').filter({ hasText: label });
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
    assert.deepEqual(report, { issues: [], overflow: false }, name);
    await shot(name);
  };
  const allow = async (name) => {
    await turn('스크립트 확인')
      .filter({ hasText: name + ' 스크립트' })
      .getByRole('button', { name: '내용 보고 허용하기' })
      .click({ timeout: 20000 });
    await dialog.locator('pre').waitFor();
    await button('실행 허용', dialog).click();
    await dialog.waitFor({ state: 'detached' });
  };

  // What is connected on this computer.
  await button('사내 환경 연결').click();
  await main.locator('.wired').waitFor();
  const rows = await main.locator('.wired li').allInnerTexts();
  assert.deepEqual(
    rows.map((x) => x.split('\n')[0]),
    ['사양', 'SIL TC', '빌드', 'SIL', 'T32'],
  );
  await button('사내 AI에게 맡길 말 복사').click();
  assert.match(await p.evaluate(() => navigator.clipboard.readText()), /connect\n2\. .*CONNECT\.md/);
  await check('links');

  // A failure in SIL is shown with its case, and the person picks the side to mend.
  await p.locator('.side .home').filter({ hasText: 'Light' }).click();
  await task('SignalRx');
  await button('TC 작성과 검증 시작').click();
  await allow('빌드');
  await allow('SIL');
  const failed = turn('SIL 실패');
  await failed.waitFor({ timeout: 20000 });
  assert.match(await failed.innerText(), /TC 2건 중 1건이 실패했어요[^]*500 ms에 만료[^]*501 ms에 만료/);
  await main.locator('.report').getByRole('button', { name: 'TC 보기' }).click();
  await dialog.locator('.cases li').nth(1).waitFor();
  await check('verify-cases');
  await button('닫기', dialog).click();
  await main.locator('.ran').getByRole('button', { name: '기록' }).last().click();
  assert.match(await dialog.locator('.cases li').first().innerText(), /실패/);
  await button('닫기', dialog).click();
  await check('verify-failed');
  await button('TC 고치게 하기', failed).click();
  await button('맡기기', dialog).click();
  const kept = turn('TC 확인 필요');
  await kept.waitFor({ timeout: 20000 });
  await button('코드 고치게 하기', kept).click();
  await dialog.getByRole('textbox').fill('경계 조건만 고쳐 주세요.');
  await button('맡기기', dialog).click();
  await main.locator('.mine').filter({ hasText: '경계 조건만' }).waitFor({ timeout: 20000 });
  const file = join(root, 'work/SignalRx/SignalRx.c');
  await turn('SIL 실패').waitFor({ timeout: 20000 });
  await writeFile(file, (await readFile(file, 'utf8')).replace('> 500U', '>= 500U'));
  await button('이대로 확정').click();
  await main.locator('.ran').filter({ hasText: '모두 통과' }).waitFor({ timeout: 20000 });

  // What SIL cannot tell waits for the person beside the equipment.
  await task('LightCtrl');
  await button('TC 작성과 검증 시작').click();
  await allow('T32');
  const equip = turn('장비 연결 필요');
  await equip.waitFor({ timeout: 20000 });
  await button('시나리오 고치게 하기', equip).click();
  assert.ok(await button('맡기기', dialog).isDisabled());
  await button('취소', dialog).click();
  await check('verify-equip');
  await p.setViewportSize({ width: 390, height: 844 });
  await check('verify-phone');
  await p.setViewportSize({ width: 1440, height: 900 });
  await p.goto(p.url().split('#')[0] + '#~board');
  await p.locator('.steps').filter({ hasText: 'T32' }).waitFor();
  await check('verify-board');
  await task('LightCtrl');
  await button('장비를 연결했어요, 시험 시작').click();
  await main.locator('.ran').filter({ hasText: 'TC 1건 모두 통과' }).waitFor({ timeout: 20000 });
});
console.log('PASS: test cases, build and SIL after a result, and the board only on request');
