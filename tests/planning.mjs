import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { join } from 'node:path';
import { readFile, writeFile } from 'node:fs/promises';
import { scene, home, axe } from './browser.mjs';

const makeDraft = String.raw`
import sys
from pathlib import Path
from unittest.mock import patch
from engine import runner,agents
root=Path(sys.argv[1]).resolve()
def foreign(root,settings,mode,run,packet,previous,simulation):
    stage=run["_cwd"]
    (stage/"SignalRx.c").write_bytes(b"/* PRIVATE DRAFT */\r\nint rx_ok = 1;\r\n")
    (stage/"SignalRx.o").write_bytes(b"synthetic")
    return previous or "fixture-id",dict(state="done",summary="work",verification="unverified",evidence="local",remaining="na",attempts="no"),{"model":None,"effort":None}
with patch.object(agents,"call",side_effect=foreign):
    row=runner.run_one(root,"T01",redo=True,simulation={"fix":"fixture"})
assert row["state"]=="failed",row
`;

await scene(async ({ p, root, shot, errors }) => {
  const modal = p.locator('dialog[open]');
  const button = (name, zone = p) => zone.getByRole('button', { name, exact: true });
  const click = (name, zone = p) => button(name, zone).click();
  const input = (name) =>
    modal.getByRole(name === '모듈' ? 'combobox' : 'textbox', { name, exact: true });
  const ask = async (text) => {
    const box = p.getByRole('textbox', { name: '코디네이터 메시지' });
    await box.fill(text);
    await box.press('Enter');
  };
  const dismiss = async () => modal.waitFor({ state: 'hidden' });
  const row = (name, i = 0) => p.locator('tr[data-module="' + name + '"]').nth(i);
  const board = async () =>
    JSON.parse((await readFile(join(root, 'BOARD.md'), 'utf8')).split('```json')[1].split('```')[0]);
  const inspect = async (name) => {
    await shot(name);
    const problems = await p.evaluate(async () => {
      const report = await window.axe.run({ runOnly: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'] });
      const overflow = [
        ...document.querySelectorAll(
          'body, main, dialog[open], .modalBody, .planForm, .taskForm, .sessionInfo, .diffFile, .taskSteps, .rail',
        ),
      ]
        .filter((n) => n.clientWidth && n.scrollWidth > n.clientWidth + 1)
        .map((n) => [n.className, n.scrollWidth, n.clientWidth]);
      return {
        overflow,
        violations: report.violations.map((v) => [v.id, v.nodes.slice(0, 2).map((n) => n.html)]),
      };
    });
    console.log(name, JSON.stringify(problems));
    assert.deepEqual(problems, { overflow: [], violations: [] });
  };
  const seed = async () => {
    const result = spawnSync(process.env.PYTHON || 'python3', ['-BS', '-c', makeDraft, root], {
      cwd: process.env.CONDUCTOR_RUNTIME || home,
      encoding: 'utf8',
      timeout: 12000,
    });
    assert.equal(result.status, 0, result.stderr);
    await row('SignalRx').getByText('실행 실패', { exact: true }).waitFor();
    await row('SignalRx').locator('.moduleName').click();
    const detail = modal.locator('.runDetail').first();
    await detail.getByText('SignalRx.o', { exact: true }).waitFor();
    await click('변경본 비교', detail);
    await modal.locator('.diffFile').filter({ hasText: 'PRIVATE DRAFT' }).waitFor();
  };
  try {
    await p.evaluate(axe);
    const before = await board();
    await ask('SignalRx와 LightCtrl 타임아웃 점검 작업을 등록해줘');
    await button('제안 검토').waitFor();
    assert.equal((await board()).tasks.length, 5);
    await inspect('22-proposal');
    await p.getByRole('combobox', { name: '작업 필터' }).selectOption('active');
    await click('제안 검토');
    await input('기능 이름').fill('신호 만료 조건 변경');
    await input('목표').fill('자동 조명 해제 조건 확인');
    await input('완료 조건').fill('유효한 마지막 프레임 이후 500ms에 조명이 꺼진다.');
    await input('근거').fill('합성 사양 · BCM-031');
    await inspect('23-plan');
    await click('작업 추가', modal);
    await input('모듈').fill('CabinLamp');
    await input('대상 파일').fill('Lamp.c');
    await modal.getByText(/새 모듈 · 파일 없음/).waitFor();
    await click('이 작업 제외', modal);
    await modal.locator('.taskSteps button').filter({ hasText: 'SignalRx' }).click();
    await input('목표').fill('타임아웃 진입 경계값 확인');
    await modal.locator('summary').click();
    await input('담당자 질문').fill('경계값은 500ms가 맞나요?');
    await p.setViewportSize({ width: 320, height: 710 });
    await inspect('24-plan-mobile');
    await p.setViewportSize({ width: 1440, height: 900 });
    await click('2개 작업 등록', modal);
    await dismiss();
    await row('SignalRx', 1).getByText('답변 필요', { exact: true }).waitFor();
    const registered = await board();
    assert.equal(registered.tasks.length, 7);
    assert.equal(registered.runs.length, before.runs.length);
    assert.equal(registered.desk.jobs.length, 0);
    assert.equal(registered.tasks[5].feature, 'F04');
    assert.equal(registered.tasks[6].question, '경계값은 500ms가 맞나요?');
    assert.equal(await button('제안 검토').count(), 0);
    await p.locator('#task-T06 .moduleName:focus').waitFor();
    const added = await row('LightCtrl', 1).boundingBox();
    assert.ok(added.y >= 0 && added.y + added.height <= 900);
    await p.locator('.planSummary').getByText('신호 만료 조건 변경', { exact: true }).waitFor();
    await inspect('25-registered');
    await click('T06 · LightCtrl', p.locator('.planSummary'));
    await click('작업 실행', modal);
    await modal.locator('.sessionInfo').getByText('새 세션', { exact: true }).waitFor();
    await inspect('26-new-session');
    await click('작업 실행', modal);
    await dismiss();
    await row('LightCtrl', 1).getByText('완료', { exact: true }).waitFor({ timeout: 16000 });
    const last = (await board()).runs.at(-1);
    assert.equal(last.task, 'T06');
    assert.equal(last.resumed, false);
    await row('LightCtrl', 1).locator('.moduleName').click();
    await click('다시 실행', modal);
    await modal.locator('.sessionInfo').getByText('이어서 실행', { exact: true }).waitFor();
    await modal.getByRole('checkbox', { name: /기존 세션 대신/ }).check();
    await modal.locator('.sessionInfo').getByText('새 세션', { exact: true }).waitFor();
    await click('취소', modal);
    await dismiss();
    await click('대화', p.locator('aside'));
    await ask('SignalRx 상태 전이 작업을 등록해줘');
    await click('버리기', p.locator('.planSummary').last());
    await click('제안 버리기', modal);
    await dismiss();
    assert.equal((await board()).tasks.length, 7);
    await click('새 작업');
    await input('기능 이름').fill('실내등');
    await input('모듈').fill('CabinLamp');
    await input('목표').fill('실내등 해제 구현');
    await input('대상 파일').fill('Lamp.c');
    await input('완료 조건').fill('조건 해제 시 소등');
    await input('근거').fill('합성 사양');
    await modal.getByText(/새 모듈 · 파일 없음/).waitFor();
    await inspect('27-new-module');
    await click('1개 작업 등록', modal);
    await dismiss();
    await row('CabinLamp').getByText('파일 없음', { exact: true }).waitFor();
    assert.ok(await row('CabinLamp').getByRole('checkbox').isDisabled());
    await writeFile(join(root, 'work', 'CabinLamp', 'Lamp.c'), '/* ready */');
    await row('CabinLamp').getByText('실행 가능', { exact: true }).waitFor();
    const original = join(root, 'work', 'SignalRx', 'SignalRx.c');
    const bytes = await readFile(original);
    await seed();
    await inspect('28-draft');
    await p.setViewportSize({ width: 390, height: 844 });
    await inspect('29-draft-mobile');
    await click('버리기', modal);
    await click('버리기 확인', modal);
    await dismiss();
    assert.deepEqual(await readFile(original), bytes);
    await p.setViewportSize({ width: 1440, height: 900 });
    await seed();
    await click('변경본 적용', modal);
    await inspect('30-apply');
    await click('적용 확인', modal);
    await dismiss();
    const end = Date.now() + 19000;
    let final;
    do {
      final = await board();
      if (final.runs.at(-1).role === 'review' && final.runs.at(-1).state === 'done') break;
      await new Promise((resolve) => setTimeout(resolve, 100));
    } while (Date.now() < end);
    const manual = final.runs.findLast((r) => r.task === 'T01');
    const review = final.runs.at(-1);
    assert.equal(review.feature, 'F01');
    assert.equal(review.role, 'review');
    assert.ok(review.automatic && review.state === 'done');
    assert.equal(
      final.runs.filter((r) => r.automatic && r.feature === 'F01' && r.version === review.version)
        .length,
      1,
    );
    assert.ok(manual.manual && manual.draft_from);
    assert.equal(manual.verification, 'unverified');
    assert.deepEqual(
      await readFile(join(root, 'results', manual.id, 'before', 'SignalRx', 'SignalRx.c')),
      bytes,
    );
    assert.equal(await readFile(original, 'utf8'), '/* PRIVATE DRAFT */\r\nint rx_ok = 1;\r\n');
    assert.ok(!JSON.stringify(final).includes('PRIVATE DRAFT'));
    assert.ok(!(await readFile(join(root, 'Conductor.html'), 'utf8')).includes('PRIVATE DRAFT'));
    console.log(
      'PASS: scoped plan, manual plan, approve vs execute, feature sessions, question and file gates, private compare/discard/apply, backup, 9 WCAG checks',
    );
  } catch (e) {
    console.log((await p.locator('body').innerText()).slice(-1640), errors);
    await shot('planning-failure');
    throw e;
  }
});
