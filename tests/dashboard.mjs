/* Test read-only, standalone exports with all networking disabled. */
import { axe, home, launch } from './browser.mjs';
import { execFileSync } from 'node:child_process';
import { mkdtemp, mkdir, rm } from 'node:fs/promises';
import { join, resolve } from 'node:path';
import { tmpdir } from 'node:os';
import { pathToFileURL } from 'node:url';
import assert from 'node:assert/strict';

const tmp = await mkdtemp(join(tmpdir(), 'conductor-export-'));
const samples = join(tmp, '읽기 전용 샘플');
await mkdir(samples);
const python = process.env.PYTHON || 'python3';
function run(...args) {
  execFileSync(python, ['-BS', ...args], { cwd: home, timeout: 45000 });
}
const errors = [];
let browser;
try {
  run(
    '-c',
    'from tests.ui_fixtures import snapshots; import pathlib,sys; snapshots(pathlib.Path(sys.argv[1]))',
    samples,
  );
  const preview = join(tmp, '모의 실행');
  if (!process.env.CONDUCTOR_HTML) run('conductor.py', '-w', preview, 'demo');
  const main = process.env.CONDUCTOR_HTML
    ? resolve(process.env.CONDUCTOR_HTML)
    : join(preview, 'Conductor.html');
  browser = await launch();
  const p = await browser.newPage({
    offline: true,
    viewport: { width: 1440, height: 900 },
    locale: 'ko-KR',
  });
  p.on('console', (msg) => {
    if (msg.type() === 'error') errors.push(msg.text());
  });
  p.on('pageerror', (e) => errors.push(e.message));
  p.on('request', (r) => {
    if (!/^(data:|file:)/.test(r.url())) errors.push('unexpected request ' + r.url());
  });
  p.setDefaultTimeout(3000);
  async function load(path) {
    await p.goto(pathToFileURL(path).href);
    await p.locator('h1').waitFor();
    await p.evaluate(axe);
  }
  const side = p.locator('.side');
  const task = (name) => p.locator('.map li button').filter({ hasText: name }).first().click();
  async function audit(label) {
    await p.evaluate(() => document.fonts.ready);
    assert.equal(
      await p.locator('body').evaluate((el) => el.scrollWidth <= window.innerWidth),
      true,
      label + ' body overflow',
    );
    assert.equal(
      await p.locator('main').evaluate((el) => el.scrollWidth <= el.clientWidth),
      true,
      label + ' main overflow',
    );
    const list = await p.evaluate(async () =>
      (await window.axe.run({ runOnly: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'] })).violations.map(
        (v) => [v.id, v.nodes[0]?.html.slice(0, 160)],
      ),
    );
    if (list.length) errors.push([label, list]);
  }
  await load(main);
  assert.equal(await side.locator('.home').count(), 2);
  assert.equal(await p.locator('.map li').count(), 5);
  assert.equal(await p.locator('textarea, input').count(), 0);
  assert.equal(await p.getByText('역할과 지침').count(), 0);
  await audit('home');
  await task('DoorLock');
  assert.match(await p.locator('main').innerText(), /기대 Locked/);
  await p.getByText('자세히').first().click();
  await audit('failure report');
  await side.getByRole('button', { name: '현황', exact: true }).click();
  assert.equal(await p.locator('.map li').count(), 5);
  await audit('board');
  await task('LightCtrl');
  await p.getByText('리뷰 지적').waitFor();
  assert.equal(await p.getByText('고치게 하기').count(), 0);
  await side.getByRole('button', { name: '결정', exact: true }).click();
  await audit('decisions');
  await p.keyboard.press('Escape');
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
    await audit('width ' + width);
  }
  for (const name of ['empty', 'failed-review', 'previous', 'long', 'damaged']) {
    await load(join(samples, name + '.html'));
    if (name === 'empty') await p.getByRole('heading', { name: '무엇을 만들까요?' }).waitFor();
    if (name === 'failed-review') await side.getByText('리뷰 실패').first().waitFor();
    if (name === 'long') {
      await side.getByRole('button', { name: '결정', exact: true }).click();
      assert.match(await p.locator('dialog').innerText(), /<\/script><img src=x>/);
      assert.equal(await p.locator('img').count(), 0);
      await p.setViewportSize({ width: 320, height: 720 });
    }
    if (name === 'damaged') await p.getByRole('alert').waitFor();
    await audit(name);
  }
  assert.deepEqual(errors, []);
  console.log('PASS: offline preview, 8 sizes, escaped and damaged records, no outbound requests');
} finally {
  await browser?.close();
  await rm(tmp, { recursive: true, force: true });
}
