// Read the three-step handoff through the current UI, with an ephemeral local server only.
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { scene, home, axe } from './browser.mjs';

function cli(root, ...args) {
  const child = spawnSync(
    process.env.PYTHON || 'python3',
    ['-BS', 'conductor.py', '-w', root, ...args, '--json'],
    { cwd: home, encoding: 'utf8' },
  );
  assert.equal(child.status, 0, child.stderr);
  return JSON.parse(child.stdout);
}

await scene(
  async ({ p, shot, root }) => {
    const side = p.locator('.side');
    const lead = side.locator('.home').filter({ hasText: 'Beacon' });
    const task = (name) => side.locator('.tree button').filter({ hasText: name });
    const field = (name) => p.getByRole('textbox', { name, exact: true });
    const check = async (name) => {
      if (!(await p.evaluate(() => !!window.axe))) await p.evaluate(axe);
      const report = await p.evaluate(async () => {
        await document.fonts.ready;
        const { violations } = await window.axe.run({
          runOnly: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'],
        });
        return {
          issues: violations.map((v) => v.id),
          overflow: document.documentElement.scrollWidth > innerWidth,
        };
      });
      await shot(name);
      assert.deepEqual(report, { issues: [], overflow: false });
    };
    await lead.click();
    await p.getByRole('button', { name: '다음 것 보기 (남은 2건)' }).waitFor();
    assert.match(await p.title(), /^\(3\)/);
    await task('SignalRx').click();
    await p.getByRole('heading', { name: /Q001/ }).waitFor();
    await field('답변').fill('400 ms 기준');
    await task('LightCtrl').click();
    assert.equal(await field('답변').inputValue(), '400 ms 기준');
    await task('SignalRx').click();
    await field('근거').fill('합성 담당자 답변');
    await p.getByText(/T01 · SignalRx\/SignalRx.c.*T02 · LightCtrl\/LightCtrl.c/).waitFor();
    assert.equal(await p.getByRole('checkbox', { name: 'Dimmer' }).count(), 0);
    await check('trace-answer');
    await p.getByRole('button', { name: '답만 저장', exact: true }).click();
    await field('답변').waitFor({ state: 'hidden' });
    await p.reload();
    const trace = cli(root, 'trace', 'RX-030');
    assert.deepEqual(
      trace.decisions.map((d) => d.tasks),
      [['T01', 'T02']],
    );
    assert.deepEqual(
      trace.tasks.map((t) => t.state),
      ['ready', 'ready'],
    );
    assert.equal(trace.tasks[0].runs.length, 0);
    await task('MirrorCtrl').click();
    await p.getByRole('heading', { name: /Q003/ }).waitFor();
    await p.getByRole('button', { name: '결정 전달' }).click();
    await field('결정 내용').fill('일반 결정. 상태 이름을 유지한다.');
    await field('근거').fill('합성 설계 검토');
    await p.getByRole('button', { name: '저장', exact: true }).click();
    await field('결정 내용').waitFor({ state: 'hidden' });
    await p.getByRole('heading', { name: /Q003/ }).waitFor();
    const mirror = cli(root, 'trace', 'MIR-030');
    assert.deepEqual(mirror.decisions, []);
    assert.deepEqual(mirror.tasks[0].pending, ['Q003']);
    await p.setViewportSize({ width: 390, height: 844 });
    await check('trace-pending');
    await p.setViewportSize({ width: 1440, height: 900 });
    await lead.click();
    const box = field('Beacon 코디네이터에게 보낼 메시지');
    await box.fill('LightCtrl 입출력과 역할');
    await box.press('Enter');
    await p
      .locator('.theirs')
      .getByText(/RxValid/)
      .first()
      .waitFor();
    await check('trace-coordinator');
    await task('MirrorCtrl').click();
    await field('답변').fill('300 ms');
    await field('근거').fill('합성 확인');
    const args = ['assign', '--file', 'MirrorCtrl/extra.c', '--focus', 'MirrorCtrl/MIR-030'];
    const preview = cli(root, ...args);
    assert.match(preview.title, /MIR-030/);
    cli(root, ...args, '--confirm', preview.stamp);
    const confirm = p.getByRole('button', { name: '바뀐 대상 확인' });
    await confirm.waitFor();
    const save = p.getByRole('button', { name: '답만 저장', exact: true });
    assert.equal(await save.isDisabled(), true);
    await check('trace-reconfirm');
    await confirm.click();
    await p.getByRole('button', { name: '답하고 1개 실행', exact: true }).click();
    await field('답변').waitFor({ state: 'hidden' });
    await p.getByRole('button', { name: '멈추기', exact: true }).first().waitFor();
    const updated = cli(root, 'trace', 'MIR-030');
    assert.deepEqual(updated.decisions[0].tasks, ['T05', 'T06']);
    assert.deepEqual(
      updated.tasks.map((t) => t.runs.length),
      [1, 0],
    );
    assert.equal(updated.tasks[1].state, 'missing');
    assert.equal(cli(root, 'trace', 'RX-030').tasks[0].runs.length, 0);
    await p.getByRole('button', { name: '멈추기', exact: true }).first().click();
    await side.getByText('멈춤', { exact: true }).first().waitFor({ timeout: 12000 });
    assert.equal(cli(root, 'trace', 'MIR-030').tasks[0].runs[0].state, 'stopped');
    console.log(
      'PASS: shared answer, reload, no implicit start, separate generic decision, scoped coordinator, reconfirmation, only eligible task started and stopped, 4 audits',
    );
  },
  { setup: (root) => cli(root, 'assign', '--sample') },
);
