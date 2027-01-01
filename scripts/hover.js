// 悬停提示 + 窄屏响应式检查
const { chromium } = require('playwright');
const path = require('path');
(async () => {
  const root = path.resolve(__dirname, '..');
  const url = 'file://' + path.join(root, 'fb15k237-kg-viz.html');
  const outDir = path.join(root, 'out', 'shots');
  const exe = process.env.HOME + '/Library/Caches/ms-playwright/chromium_headless_shell-1254/chrome-headless-shell-mac-arm64/chrome-headless-shell';
  const browser = await chromium.launch({ executablePath: exe });

  // 桌面：hover 一个节点
  const page = await (await browser.newContext({ viewport: { width: 1320, height: 900 } })).newPage();
  const errs = [];
  page.on('pageerror', e => errs.push(e.message));
  await page.goto(url, { waitUntil: 'load' });
  await page.waitForTimeout(3000);
  await page.locator('#sec-graph').scrollIntoViewIfNeeded();
  const node = page.locator('#kg .node').filter({ hasText: 'Inception' }).first();
  const box = await node.boundingBox();
  await page.mouse.move(box.x + box.width / 2, box.y + 4);
  await page.waitForTimeout(500);
  const tipVisible = await page.evaluate(() => {
    const t = document.getElementById('tip');
    return { op: getComputedStyle(t).opacity, txt: t.innerText };
  });
  console.log('tooltip:', JSON.stringify(tipVisible));
  await page.locator('#sec-graph').screenshot({ path: path.join(outDir, 'graph-hover.png') });

  // 窄屏
  const page2 = await (await browser.newContext({ viewport: { width: 430, height: 900 } })).newPage();
  page2.on('pageerror', e => errs.push(e.message));
  await page2.goto(url, { waitUntil: 'load' });
  await page2.waitForTimeout(2500);
  await page2.screenshot({ path: path.join(outDir, 'mobile-full.png'), fullPage: true });
  console.log('mobile doc height:', await page2.evaluate(() => document.documentElement.scrollHeight));
  console.log('mobile horizontal overflow:', await page2.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth));
  console.log('errors:', errs.length ? errs.join(' | ') : 'none');
  await browser.close();
})();
