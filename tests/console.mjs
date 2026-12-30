import assert from 'node:assert/strict';
import { readFile, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { scene, start, axe } from './browser.mjs';

await scene(async ({ p, root, server, errors, shot }) => {
  const audits = [];
  const loc = (role, name, zone = p) => zone.getByRole(role, { name, exact: true });
  const click = (name, zone = p) => loc('button', name, zone).click();
  const nav = async (name) => {
    await loc('link', name).click();
    await loc('heading', name).waitFor();
  };
  const dialog = p.locator('dialog[open]');
  const row = (name) => p.locator('tr[data-module="' + name + '"]');
  const expect = async (locator, text, timeout = 15500) => {
    await locator.getByText(text, { exact: true }).first().waitFor({ timeout });
  };
  const dismiss = async () => {
    await dialog.waitFor({ state: 'hidden' });
  };
  const checked = async (name, zone = p) => {
    await loc('checkbox', name, zone).check();
  };
  const textbox = loc('textbox', '코디네이터 메시지');
  const main = p.locator('main');
  const rail = p.locator('aside');
  const board = async () =>
    JSON.parse((await readFile(join(root, 'BOARD.md'), 'utf8')).split('```json')[1].split('```')[0]);
  const inspect = async (name) => {
    await shot(name);
    if (!(await p.evaluate(() => !!window.axe))) await p.evaluate(axe);
    const problems = await p.evaluate(async () =>
      (await window.axe.run({ runOnly: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'] })).violations.map(
        (v) => [
          v.id,
          v.nodes.slice(0, 3).map((n) => [n.html.slice(0, 125), n.failureSummary.slice(0, 130)]),
        ],
      ),
    );
    if (problems.length) audits.push([name, problems]);
    console.log(name, problems.length ? 'AXE ' + JSON.stringify(problems) : 'ok');
  };
  try {
    assert.equal(await p.locator('tbody tr').count(), 5);
    await inspect('01-overview');
    await click('단계 표 보기');
    await inspect('02-stages');
    await click('SignalRx 구현 완료');
    await inspect('03-module');
    await p.keyboard.press('Escape');
    await dismiss();
    await click('목록 보기');
    await textbox.fill('작성 중인 질문 유지');
    await click('답변 등록', main);
    await dialog.getByPlaceholder('확인한 내용을 입력하세요.').fill('유효 명령 전에는 출력 OFF');
    await dialog
      .getByPlaceholder('문서 버전·페이지 또는 담당자 확인 기록')
      .fill('합성 사양 담당자 · 41쪽');
    await checked('DoorLock 대상', dialog);
    await inspect('04-answer');
    await click('답변 확정', dialog);
    await dismiss();
    await expect(row('MirrorCtrl'), '실행 가능');
    await expect(row('DoorLock'), '재검토');
    await expect(row('LightCtrl'), '완료');
    await expect(row('SignalRx'), '완료');
    assert.equal(await textbox.inputValue(), '작성 중인 질문 유지');
    await nav('결정 기록');
    await inspect('05-decisions');
    await nav('작업 현황');
    await nav('설정');
    const effort = loc('combobox', '설계 및 구현 추론 강도', main);
    await effort.selectOption('low');
    await click('변경 저장', main);
    await expect(p.locator('[role="status"]'), '역할별 기본값을 저장했어요.');
    await inspect('06-settings');
    await nav('작업 현황');
    await textbox.fill('MirrorCtrl 실행해줘');
    await textbox.press('Enter');
    await expect(rail, '실행 대상 확인');
    assert.equal((await board()).runs.length, 4, 'coordinator never applies a proposal alone');
    await click('실행 대상 확인', rail);
    assert.equal(await dialog.locator('textarea').inputValue(), 'MirrorCtrl 실행해줘');
    await inspect('07-proposal');
    await click('취소', dialog);
    for (const name of ['SignalRx', 'LightCtrl', 'WiperCtrl']) await checked(name + ' 선택');
    await click('선택 실행');
    await loc('combobox', '설계 및 구현 추론 강도', dialog).selectOption('high');
    await dialog.locator('textarea').fill('현재 조건으로 상태 전이 다시 확인');
    await inspect('08-instruction');
    await click('3개 작업 실행', dialog);
    await dismiss();
    await expect(row('SignalRx'), '실행 중');
    await expect(row('LightCtrl'), '실행 중');
    await expect(row('WiperCtrl'), '대기 중');
    await shot('09-queue');
    await click('대화', rail);
    await textbox.fill('진행 상황 알려줘');
    await textbox.press('Enter');
    await rail
      .getByText(/SignalRx · 실행 중[\s\S]+WiperCtrl · 대기 중/)
      .first()
      .waitFor();
    await shot('10-concurrent-chat');
    await row('LightCtrl').locator('.moduleName').click();
    await click('중지', dialog);
    await click('중지', dialog);
    await dismiss();
    await expect(row('LightCtrl'), '중지됨');
    await expect(row('WiperCtrl'), '실행 중');
    await expect(row('SignalRx'), '실행 중');
    await shot('11-after-stop');
    await row('LightCtrl').locator('.moduleName').click();
    await click('이어서 실행', dialog);
    assert.equal(await dialog.locator('textarea').inputValue(), '현재 조건으로 상태 전이 다시 확인');
    assert.equal(await loc('combobox', '설계 및 구현 추론 강도', dialog).inputValue(), '');
    assert.match(
      await loc('combobox', '설계 및 구현 추론 강도', dialog).locator('option:checked').innerText(),
      /낮음/,
    );
    await click('작업 실행', dialog);
    await dismiss();
    await expect(row('SignalRx'), '완료');
    await expect(row('WiperCtrl'), '완료');
    await expect(row('LightCtrl'), '완료', 20000);
    let b = await board();
    const resumed = b.runs.filter((r) => r.task === 'T02').at(-1);
    assert.equal(resumed.resumed, true);
    assert.equal(resumed.requested.effort, 'low');
    assert.equal(b.runs.filter((r) => r.task === 'T01').at(-1).requested.effort, 'high');
    assert.equal(b.runs.filter((r) => r.role === 'review').length, 1);
    await nav('코드 리뷰');
    await inspect('12-review');
    await click('수정 요청', p.locator('.finding').filter({ hasText: 'User Code' }));
    await expect(dialog, 'LightCtrl');
    await inspect('13-fix');
    await click('수정 요청 보내기', dialog);
    await dismiss();
    await nav('작업 현황');
    await expect(row('LightCtrl'), '실행 중');
    await expect(row('LightCtrl'), '완료');
    assert.match(
      await readFile(join(root, 'work', 'LightCtrl', 'LightCtrl.c'), 'utf8'),
      /MODE_AUTO_LIGHT/,
    );
    await nav('코드 리뷰');
    await main.getByText('Major', { exact: true }).first().waitFor({ timeout: 15500 });
    await inspect('14-revised');
    assert.equal(await main.locator('.finding').count(), 1);
    const file = join(root, 'work', 'SignalRx', 'SignalRx.c');
    const original = await readFile(file, 'utf8');
    await writeFile(file, original.replace('> 500U', '>= 500U'));
    await nav('작업 현황');
    await expect(row('SignalRx'), '재검토');
    await row('SignalRx').locator('.moduleName').click();
    await inspect('15-edited');
    await click('수정본 확정', dialog);
    await click('수정본 확정', dialog);
    await dismiss();
    await expect(row('SignalRx'), '완료');
    await nav('코드 리뷰');
    await expect(main, '이 버전에서 지적 사항을 찾지 못했어요.');
    b = await board();
    assert.equal(b.runs.filter((r) => r.role === 'review').length, 3);
    assert.equal(b.runs.filter((r) => r.task === 'T01').at(-1).manual, true);
    assert.equal(b.runs.filter((r) => r.task === 'T01').at(-1).verification, 'unverified');
    await click('새 리뷰', main);
    await checked('LightCtrl 대상', dialog);
    await inspect('16-selected-review');
    await click('리뷰 요청', dialog);
    await dismiss();
    await p
      .locator('.review')
      .filter({ hasText: '수동 리뷰' })
      .filter({ hasText: '완료' })
      .waitFor({ timeout: 15000 });
    assert.deepEqual((await board()).runs.at(-1).files, ['LightCtrl/LightCtrl.c']);
    await nav('작업 현황');
    await click('대화', rail);
    await click('전체 프로젝트', rail);
    await checked('DoorLock 대상', dialog);
    await click('대상 적용', dialog);
    await textbox.fill('브라우저를 다시 열어도 유지되는 초안');
    await p.reload();
    await textbox.waitFor();
    assert.equal(await textbox.inputValue(), '브라우저를 다시 열어도 유지되는 초안');
    assert.equal(await rail.locator('.scope').innerText(), 'DoorLock');
    await nav('설정');
    assert.equal(await effort.inputValue(), 'low');
    await nav('작업 현황');
    await click('작업 지시', main);
    for (const name of ['MirrorCtrl', 'DoorLock', 'WiperCtrl']) await checked(name + ' 대상', dialog);
    await click('3개 작업 실행', dialog);
    await dismiss();
    await expect(row('DoorLock'), '실행 중');
    await expect(row('WiperCtrl'), '대기 중');
    await click('서버 종료');
    await click('서버 종료', dialog);
    await expect(p, '로컬 서버를 종료했어요.');
    await server.done;
    b = await board();
    assert.equal(b.runs.filter((r) => r.state === 'running').length, 0);
    assert.equal(b.desk.jobs.filter((j) => j.state === 'queued').length, 1);
    const next = await start(root);
    try {
      await p.goto(next.url);
      await expect(row('WiperCtrl'), '대기 중');
      assert.ok((await board()).desk.paused);
      await inspect('17-restored');
      assert.match(await rail.innerText(), /진행 상황 알려줘/);
      await click('대기열 재개', main);
      await expect(row('WiperCtrl'), '실행 중');
      await expect(row('WiperCtrl'), '완료');
      assert.equal((await board()).runs.length, b.runs.length + 1);
      await click('서버 종료');
      await click('서버 종료', dialog);
      await next.done;
    } finally {
      await next.stop();
    }
    assert.deepEqual(audits, []);
    console.log(
      'PASS: loopback, scoped decisions, chat, queue, cancel/resume, defaults, review, manual revision, restoration',
    );
  } catch (err) {
    console.log(
      'Last screen',
      await p
        .locator('body')
        .innerText()
        .then((t) => t.slice(-1300)),
      errors,
    );
    if (!p.isClosed()) await shot('console-failure');
    throw err;
  }
});
