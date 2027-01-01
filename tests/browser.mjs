import { chromium } from 'playwright';
import { existsSync } from 'node:fs';
import { spawn, spawnSync } from 'node:child_process';
import { once } from 'node:events';
import { mkdtemp, mkdir, rm, readFile, realpath } from 'node:fs/promises';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

export const home = fileURLToPath(new URL('../', import.meta.url));
export const axe = await readFile(createRequire(import.meta.url).resolve('axe-core/axe.min.js'), 'utf8');
export const launch = () =>
  chromium.launch(
    process.env.CHROME_PATH
      ? { executablePath: process.env.CHROME_PATH }
      : existsSync(chromium.executablePath())
        ? {}
        : { channel: process.platform === 'win32' ? 'msedge' : 'chrome' },
  );
export async function start(root) {
  const child = spawn(
    process.env.PYTHON || 'python3',
    [
      '-BS',
      join(process.env.CONDUCTOR_RUNTIME || home, 'conductor.py'),
      '-w',
      root,
      'serve',
      '--no-open',
      '--port',
      '0',
    ],
    { cwd: home, stdio: ['ignore', 'pipe', 'pipe'] },
  );
  let log = '';
  child.stderr.on('data', (d) => {
    log += d;
  });
  child.stdout.on('data', (d) => {
    log += d;
  });
  const done = once(child, 'exit');
  const url = await new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      child.kill();
      reject(Error('server timeout ' + log));
    }, 16000);
    child.stdout.on('data', () => {
      const origin = log.match(/http:\/\/127\.0\.0\.1:\d+\//)?.[0];
      if (origin) {
        clearTimeout(timer);
        resolve(origin);
      }
    });
    child.on('exit', () => {
      clearTimeout(timer);
      reject(Error('server exited ' + log));
    });
  });
  return {
    child,
    url,
    done,
    stop: async () => {
      if (child.exitCode == null && child.signalCode == null) child.kill();
      await done;
    },
  };
}
// The demo has two coordinators. A workspace made before that has one and no version.
const single = `import sys; from pathlib import Path; from engine import records, runner; root=Path(sys.argv[1]).resolve()
with records.transaction(root) as (b, ds):
    b.pop("areas"); b.pop("release")
    for f in b["features"]: f.pop("area"); f.pop("release")
    runner.commit(root, b, ds)`;
function prepare(root) {
  for (const args of [
    ['conductor.py', '-w', root, 'demo'],
    ['-c', single, root],
  ]) {
    const made = spawnSync(process.env.PYTHON || 'python3', ['-BS', ...args], {
      cwd: process.env.CONDUCTOR_RUNTIME || home,
      encoding: 'utf8',
    });
    if (made.status) throw Error(made.stderr);
  }
}
export async function scene(work, { one = false, setup, initScript } = {}) {
  // Python resolves the workspace before handing paths to the editor (e.g. /var on macOS).
  const tmp = await mkdtemp(join(await realpath(tmpdir()), 'conductor-21-'));
  const root = join(tmp, '개인 모의 작업');
  let server, browser;
  try {
    await mkdir(join(home, 'test-results'), { recursive: true });
    if (one) prepare(root);
    if (setup) await setup(root);
    server = await start(root);
    browser = await launch();
    const p = await browser.newPage({
      viewport: { width: 1440, height: 900 },
      locale: 'ko-KR',
      reducedMotion: 'reduce',
    });
    const errors = [];
    p.setDefaultTimeout(6000);
    p.on('pageerror', (err) => errors.push('page error ' + err.message));
    p.on('console', (msg) => {
      if (msg.type() === 'error') errors.push(msg.text());
    });
    p.on('request', (r) => {
      if (!/^(data:|file:|http:\/\/127\.0\.0\.1:)/.test(r.url()))
        errors.push('unexpected URL ' + r.url());
    });
    const shot = async (name) => {
      await p.evaluate(async () => {
        await document.fonts.ready;
        await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
      });
      await p.screenshot({ path: join(home, 'test-results', name + '.png'), animations: 'disabled' });
    };
    if (initScript) await p.addInitScript(initScript);
    await p.goto(server.url);
    await p
      .locator('h1')
      .first()
      .waitFor({ timeout: 5000 })
      .catch(() => {
        throw Error('no screen ' + errors.join('\n'));
      });
    await work({ p, shot, errors, root, server, browser });
    if (errors.length) throw Error(JSON.stringify(errors));
  } finally {
    await browser?.close();
    await server?.stop();
    await rm(tmp, { recursive: true, force: true });
  }
}
