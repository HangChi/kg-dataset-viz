// 交互冒烟测试：搜索选中实体、切着色/标签、验证详情面板与散点图例
const { chromium } = require('playwright');
const path = require('path');

(async () => {
  const root = path.resolve(__dirname, '..');
  const url = 'file://' + path.join(root, 'fb15k237-kg-viz.html');
  const outDir = path.join(root, 'out', 'shots');
  const exe = process.env.HOME + '/Library/Caches/ms-playwright/chromium_headless_shell-1254/chrome-headless-shell-mac-arm64/chrome-headless-shell';
  const browser = await chromium.launch({ executablePath: exe });
  const page = await (await browser.newContext({ viewport: { width: 1320, height: 900 } })).newPage();
  const errs = [];
  page.on('pageerror', e => errs.push(e.message));
  page.on('console', m => { if (m.type() === 'error') errs.push(m.text()); });
  await page.goto(url, { waitUntil: 'load' });
  await page.waitForTimeout(3200);

  const graphSec = page.locator('#sec-graph');
  await graphSec.scrollIntoViewIfNeeded();

  // 1) 搜索 Inception
  await page.fill('#g-search', 'Inception');
  await page.press('#g-search', 'Enter');
  await page.waitForTimeout(900);
  console.log('hit:', await page.textContent('#g-hit'));
  console.log('detail name:', await page.textContent('.d-name').catch(() => 'NO DETAIL'));
  console.log('detail items:', await page.locator('.d-list li').count());
  await graphSec.screenshot({ path: path.join(outDir, 'graph-search.png') });

  // 2) 切到社区着色 + 关系标签 + 全部姓名
  await page.selectOption('#g-color', 'comm');
  await page.check('#g-show-rel');
  await page.check('#g-show-actors');
  await page.waitForTimeout(500);
  await graphSec.screenshot({ path: path.join(outDir, 'graph-comm.png') });

  // 3) 点击某个邻接条目（列表第一项）
  await page.locator('.d-list li').first().click();
  await page.waitForTimeout(900);
  console.log('after click neighbor:', await page.textContent('.d-name'));
  await graphSec.screenshot({ path: path.join(outDir, 'graph-neighbor.png') });

  // 4) 散点图例点击 + 搜索
  await page.locator('#sec-embed').scrollIntoViewIfNeeded();
  await page.locator('.slg').nth(2).click();
  await page.fill('#s-search', 'Guitar');
  await page.waitForTimeout(400);
  console.log('scatter hit:', await page.textContent('#s-hit'));
  await page.locator('#sec-embed').screenshot({ path: path.join(outDir, 'embed-hl.png') });

  // 5) 控制台错误汇总
  console.log('page errors:', errs.length ? errs.join(' | ') : 'none');
  await browser.close();
})();
