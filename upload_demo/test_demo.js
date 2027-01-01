// 端到端冒烟：上传 demo 的示例按钮 + 自定义上传（LP / EA）
// 用法: NODE_PATH=~/.workbuddy/binaries/node/workspace/node_modules node upload_demo/test_demo.js
const { chromium } = require('playwright');
const path = require('path');
const fs = require('fs');

const ROOT = path.resolve(__dirname, '..');
const BASE = 'http://127.0.0.1:8765';
const OUT = path.join(ROOT, 'out', 'shots', 'upload_demo');
const TMP = path.join(ROOT, 'out', 'demo_samples');
fs.mkdirSync(OUT, { recursive: true });
fs.mkdirSync(path.join(TMP, 'lp'), { recursive: true });
fs.mkdirSync(path.join(TMP, 'ea'), { recursive: true });

// 自定义 LP 样例：带表头的 CSV
fs.writeFileSync(path.join(TMP, 'lp', 'triples.csv'), `head,relation,tail
爱因斯坦,出生于,德国
爱因斯坦,国籍,德国
爱因斯坦,毕业院校,苏黎世联邦理工学院
爱因斯坦,获得奖项,诺贝尔物理学奖
爱因斯坦,研究领域,物理学
爱因斯坦,职业,物理学家
玻尔,出生于,丹麦
玻尔,国籍,丹麦
玻尔,研究领域,物理学
玻尔,获得奖项,诺贝尔物理学奖
玻尔,职业,物理学家
玻尔,好友,爱因斯坦
居里夫人,出生于,波兰
居里夫人,国籍,法国
居里夫人,研究领域,物理学
居里夫人,获得奖项,诺贝尔物理学奖
居里夫人,获得奖项,诺贝尔化学奖
居里夫人,毕业院校,巴黎大学
居里夫人,职业,化学家
玛丽,好友,居里夫人
薛定谔,出生于,奥地利
薛定谔,国籍,奥地利
薛定谔,研究领域,物理学
薛定谔,获得奖项,诺贝尔物理学奖
薛定谔,职业,物理学家
玻恩,出生于,德国
玻恩,国籍,英国
玻恩,研究领域,物理学
玻恩,获得奖项,诺贝尔物理学奖
玻恩,职业,物理学家
海森堡,出生于,德国
海森堡,国籍,德国
海森堡,研究领域,物理学
海森堡,获得奖项,诺贝尔物理学奖
海森堡,职业,物理学家
狄拉克,出生于,英国
狄拉克,国籍,英国
狄拉克,研究领域,物理学
狄拉克,获得奖项,诺贝尔物理学奖
狄拉克,职业,物理学家
`);

// 自定义 EA 样例：kg1 / kg2 / pairs
fs.writeFileSync(path.join(TMP, 'ea', 'kg1.txt'), `爱因斯坦\t国籍\t德国
爱因斯坦\t职业\t物理学家
爱因斯坦\t获奖\t诺贝尔物理学奖
爱因斯坦\t研究领域\t物理学
玻尔\t国籍\t丹麦
玻尔\t职业\t物理学家
玻尔\t获奖\t诺贝尔物理学奖
玻尔\t研究领域\t物理学
玻尔\t好友\t爱因斯坦
居里夫人\t国籍\t法国
居里夫人\t职业\t化学家
居里夫人\t获奖\t诺贝尔物理学奖
居里夫人\t研究领域\t物理学
薛定谔\t国籍\t奥地利
薛定谔\t职业\t物理学家
薛定谔\t获奖\t诺贝尔物理学奖
薛定谔\t研究领域\t物理学
海森堡\t国籍\t德国
海森堡\t职业\t物理学家
海森堡\t获奖\t诺贝尔物理学奖
海森堡\t研究领域\t物理学
`);
fs.writeFileSync(path.join(TMP, 'ea', 'kg2.txt'), `Einstein\tcountry\tGermany
Einstein\toccupation\tphysicist
Einstein\taward\tNobel Prize in Physics
Einstein\tfield\tphysics
Bohr\tcountry\tDenmark
Bohr\toccupation\tphysicist
Bohr\taward\tNobel Prize in Physics
Bohr\tfield\tphysics
Bohr\tfriend\tEinstein
Curie\tcountry\tFrance
Curie\toccupation\tchemist
Curie\taward\tNobel Prize in Physics
Curie\tfield\tphysics
Schrodinger\tcountry\tAustria
Schrodinger\toccupation\tphysicist
Schrodinger\taward\tNobel Prize in Physics
Schrodinger\tfield\tphysics
Heisenberg\tcountry\tGermany
Heisenberg\toccupation\tphysicist
Heisenberg\taward\tNobel Prize in Physics
Heisenberg\tfield\tphysics
`);
fs.writeFileSync(path.join(TMP, 'ea', 'pairs.txt'), `爱因斯坦\tEinstein
玻尔\tBohr
居里夫人\tCurie
薛定谔\tSchrodinger
海森堡\tHeisenberg
德国\tGermany
丹麦\tDenmark
法国\tFrance
奥地利\tAustria
物理学\tphysics
物理学家\tphysicist
诺贝尔物理学奖\tNobel Prize in Physics
`);

const exe = process.env.HOME + '/Library/Caches/ms-playwright/chromium_headless_shell-1254/chrome-headless-shell-mac-arm64/chrome-headless-shell';

(async () => {
  const browser = await chromium.launch({ executablePath: exe });
  const ctx = await browser.newContext({ viewport: { width: 1320, height: 900 }, deviceScaleFactor: 1 });
  const page = await ctx.newPage();
  const issues = [];
  page.on('console', m => { if (m.type() === 'error') issues.push('[console] ' + m.text()); });
  page.on('pageerror', e => issues.push('[pageerror] ' + e.message));
  let ext = 0;
  page.on('request', r => { const u = new URL(r.url()); if (u.origin !== BASE && u.protocol !== 'data:') ext++; });

  async function shot(name, loc) {
    if (loc) { try { await loc.screenshot({ path: path.join(OUT, name + '.png') }); return; } catch (e) {} }
    await page.screenshot({ path: path.join(OUT, name + '.png'), fullPage: true });
  }

  // ---------- 1. 首页 ----------
  await page.goto(BASE + '/', { waitUntil: 'load' });
  await page.waitForTimeout(500);
  await shot('01_index');

  // ---------- 2. 示例：FB15k-237（链路预测） ----------
  await page.click('button[data-ex="fb15k237"]');
  await page.waitForURL(/\/lp\.html\?id=/, { timeout: 60000 });
  await page.waitForTimeout(3200);
  console.log('LP example: url', page.url().split('/').pop(), '| title:', await page.title());
  console.log('  overview:', (await page.locator('#st-ent').innerText()), (await page.locator('#st-rel').innerText()), (await page.locator('#st-tri').innerText()));
  console.log('  graph:', await page.locator('#g-note').innerText(), '| scatter dots:', await page.locator('#tsne circle').count());
  await shot('02_lp_full');
  await shot('02_lp_overview', page.locator('#sec-overview'));
  await shot('02_lp_structure', page.locator('#sec-structure'));
  await shot('02_lp_graph', page.locator('#sec-graph'));
  await shot('02_lp_proj', page.locator('#sec-embed'));
  // 交互：点击一个节点看详情
  const node = page.locator('#kg .node').first();
  await node.click({ force: true });
  await page.waitForTimeout(300);
  console.log('  node detail:', (await page.locator('#g-detail .d-name').innerText()).slice(0, 30));

  // ---------- 3. 示例：DBP15K（实体对齐） ----------
  await page.goto(BASE + '/', { waitUntil: 'load' });
  await page.click('button[data-ex="dbp15k_zh"]');
  await page.waitForURL(/\/ea\.html\?id=/, { timeout: 60000 });
  await page.waitForTimeout(3200);
  console.log('EA example: url', page.url().split('/').pop(), '| title:', await page.title());
  console.log('  overview:', (await page.locator('#st-e1').innerText()), (await page.locator('#st-e2').innerText()), (await page.locator('#st-pairs').innerText()));
  console.log('  sim:', await page.locator('#chart-sim rect').count(), 'bars;', (await page.locator('#sim-cap').innerText()).slice(0, 40));
  await shot('03_ea_full');
  await shot('03_ea_overview', page.locator('#sec-overview'));
  await shot('03_ea_structure', page.locator('#sec-structure'));
  await shot('03_ea_graph', page.locator('#sec-graph'));
  const eaNode = page.locator('#kg .node').first();
  await eaNode.click({ force: true });
  await page.waitForTimeout(300);
  console.log('  node detail:', (await page.locator('#g-detail .d-name').innerText()).slice(0, 30), '| pair card:', await page.locator('#g-detail .d-pair .v').count());

  // ---------- 4. 自定义上传：LP（CSV 带表头，单个文件） ----------
  await page.goto(BASE + '/', { waitUntil: 'load' });
  await page.setInputFiles('#f-files', path.join(TMP, 'lp', 'triples.csv'));
  await page.waitForSelector('#step2:not(.hidden)', { timeout: 20000 });
  await page.waitForTimeout(400);
  console.log('LP upload inspect: task=', await page.locator('#task-note').innerText(), '| role=', await page.locator('#ftable select').first().inputValue(), '| cols meta=', await page.locator('#ftable .meta').first().innerText());
  await shot('04_lp_upload_confirm');
  await page.click('#run');
  await page.waitForURL(/\/lp\.html\?id=/, { timeout: 60000 });
  await page.waitForTimeout(2500);
  console.log('LP upload result:', await page.title(), '|', await page.locator('#st-ent').innerText(), 'ents,', await page.locator('#st-tri').innerText(), 'triples | graph', await page.locator('#g-note').innerText());
  await shot('04_lp_upload_full');

  // ---------- 5. 自定义上传：EA（kg1/kg2/pairs，纯字符串名称） ----------
  await page.goto(BASE + '/', { waitUntil: 'load' });
  await page.setInputFiles('#f-files', [path.join(TMP, 'ea', 'kg1.txt'), path.join(TMP, 'ea', 'kg2.txt'), path.join(TMP, 'ea', 'pairs.txt')]);
  await page.waitForSelector('#step2:not(.hidden)', { timeout: 20000 });
  await page.waitForTimeout(400);
  console.log('EA upload inspect: task=', await page.locator('#task-note').innerText());
  await shot('05_ea_upload_confirm');
  await page.click('#run');
  await page.waitForURL(/\/ea\.html\?id=/, { timeout: 60000 });
  await page.waitForTimeout(2500);
  console.log('EA upload result:', await page.title(), '|', await page.locator('#st-e1').innerText(), '/', await page.locator('#st-e2').innerText(), '| pairs', await page.locator('#st-pairs').innerText(), '| sim bars', await page.locator('#chart-sim rect').count());
  await shot('05_ea_upload_full');

  console.log('external requests:', ext);
  console.log('console issues:', issues.length ? issues.join('\n') : 'none');
  await browser.close();
})();
