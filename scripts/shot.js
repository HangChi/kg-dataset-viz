// 用本机缓存的 headless chromium 截图 + 收集控制台错误
// 用法: NODE_PATH=~/.workbuddy/binaries/node/workspace/node_modules node scripts/shot.js
const { chromium } = require('playwright');
const path = require('path');
const fs = require('fs');

(async () => {
  const root = path.resolve(__dirname, '..');
  const file = process.argv[2] || 'fb15k237-kg-viz.html';
  const url = 'file://' + path.join(root, file);
  const outDir = path.join(root, 'out', 'shots', path.basename(file, '.html'));
  fs.mkdirSync(outDir, { recursive: true });

  const exe = process.env.HOME + '/Library/Caches/ms-playwright/chromium_headless_shell-1254/chrome-headless-shell-mac-arm64/chrome-headless-shell';
  const browser = await chromium.launch({ executablePath: exe });
  const ctx = await browser.newContext({ viewport: { width: 1320, height: 900 }, deviceScaleFactor: 1 });
  const page = await ctx.newPage();
  const logs = [];
  page.on('console', m => { if (m.type() === 'error' || m.type() === 'warning') logs.push(`[${m.type()}] ${m.text()}`); });
  page.on('pageerror', e => logs.push(`[pageerror] ${e.message}`));

  await page.goto(url, { waitUntil: 'load' });
  await page.waitForTimeout(3500);

  // 1) 首屏 & 全页
  await page.screenshot({ path: path.join(outDir, 'full.png'), fullPage: true });

  // 2) 各 section 截图
  for (const [name, sel] of [['overview', '#sec-overview'], ['structure', '#sec-structure'], ['graph', '#sec-graph'], ['embed', '#sec-embed']]) {
    const loc = page.locator(sel);
    try { await loc.screenshot({ path: path.join(outDir, name + '.png') }); } catch (e) { console.log('shot fail', name, e.message); }
  }

  console.log('viewport doc height:', await page.evaluate(() => document.documentElement.scrollHeight));
  console.log('console issues:', logs.length ? logs.join('\n') : 'none');
  await browser.close();
})();
