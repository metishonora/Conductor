import { rolldown } from 'rolldown';
import { readFile, writeFile } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { createRequire } from 'node:module';
import { dirname, join } from 'node:path';

process.chdir(fileURLToPath(new URL('../', import.meta.url)));
const require = createRequire(import.meta.url);
const bundle = await rolldown({
  input: 'ui/main.jsx',
  platform: 'browser',
  transform: { define: { 'process.env.NODE_ENV': '"production"' } },
  onLog(level, log, handler) {
    if (log.code === 'MODULE_LEVEL_DIRECTIVE' && log.message.includes('use client')) return;
    handler(level, log);
  },
});
const { output } = await bundle.generate({ format: 'iife', minify: true });
await bundle.close();
if (output.length !== 1) throw new Error('UI must be one local script');
const js = output[0].code.replaceAll(/<\/script/gi, '<\\/script');
const hash = createHash('sha256').update(js).digest('base64');
const [css, ...licenses] = await Promise.all([
  readFile('ui/style.css', 'utf8'),
  ...['react', 'react-dom', 'scheduler', 'lucide-react'].map(
    async (mod) =>
      mod +
      '\n' +
      (await readFile(join(dirname(require.resolve(mod + '/package.json')), 'LICENSE'), 'utf8')),
  ),
  readFile('assets/Pretendard-LICENSE.txt', 'utf8'),
]);
const page = [
  '<!doctype html><html lang="ko"><head><meta charset="utf-8">',
  "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'; script-src 'sha256-" +
    hash +
    "'; font-src data:; img-src data:; connect-src __CONNECTION__; base-uri 'none'; form-action 'none'\">",
  '<meta name="viewport" content="width=device-width, initial-scale=1">',
  '<title>Conductor · 작업 현황</title>',
  '<style>@font-face{font-family:Pretendard;src:url(data:font/woff2;base64,__FONT__) format("woff2");font-weight:100 900;font-display:swap}' +
    css +
    '</style></head>',
  '<body><div id="app"></div><noscript>브라우저에서 JavaScript를 허용하세요.</noscript>',
  '<script id="data" type="application/json"><!--CONDUCTOR_STATE--></script>',
  '<script>' + js + '</script>',
  '<!-- Third-party notices\n' + licenses.join('\n\n').replaceAll('-->', '-- >') + ' -->',
  '</body></html>',
].join('\n');
await writeFile('assets/app.html', page);
console.log('assets/app.html · ' + Math.round(Buffer.byteLength(page) / 1024) + ' KiB');
