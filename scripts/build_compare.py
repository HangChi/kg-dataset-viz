#!/usr/bin/env python3
"""生成离线数据集横向对比页 compare.html（5 个链路预测 + 3 个实体对齐，内嵌 d3，无外部请求）"""
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "out")

LP_SPECS = [
    ("FB15k-237", "fb15k237-kg-viz.html", "#1d4ed8"),
    ("FB15k", "fb15k-kg-viz.html", "#60a5fa"),
    ("WN18RR", "wn18rr-kg-viz.html", "#0f766e"),
    ("WN18", "wn18-kg-viz.html", "#34d399"),
    ("YAGO3-10", "yago310-kg-viz.html", "#c2410c"),
]

EA_SPECS = [
    ("zh", "ZH-EN", "ea-dbp15k-zh-en.html", "#1d4ed8"),
    ("ja", "JA-EN", "ea-dbp15k-ja-en.html", "#0f766e"),
    ("fr", "FR-EN", "ea-dbp15k-fr-en.html", "#c2410c"),
]


def load_payload():
    lp = []
    for key, slug, color in LP_SPECS:
        b = json.load(open(os.path.join(OUT, key, "base.json"), encoding="utf-8"))
        mt = json.load(open(os.path.join(OUT, key, "transe_metrics.json"), encoding="utf-8"))["metrics"]
        m = b["meta"]
        t = m["triples"]
        diag = b.get("diagnostics") or {}
        lk = diag.get("leakage") or {}
        pat = diag.get("patterns") or {}
        lp.append({
            "key": key,
            "slug": slug,
            "color": color,
            "family": m.get("family", ""),
            "entities": m["entities"],
            "relations": m["relations"],
            "triples": t["train"] + t["valid"] + t["test"],
            "avg_degree": m["avg_degree"],
            "median_degree": m["median_degree"],
            "max_degree": m["max_degree"],
            "self_loops": b["checks"].get("self_loops", 0),
            "rev_pct": lk.get("rev_pct", 0.0),
            "same_pct": lk.get("same_pct", 0.0),
            "either_pct": lk.get("either_pct", 0.0),
            "inv_pairs": pat.get("inv_pair_count", 0),
            "patterns": pat.get("counts", []),
            "cardinality": b["relations"]["cardinality"],
            "ccdf": b["degree"]["ccdf"],
            "mrr": round(mt["MRR"], 3),
            "hits10": round(100 * mt["Hits@10"], 1),
        })

    ea = []
    for lang, code, slug, color in EA_SPECS:
        b = json.load(open(os.path.join(OUT, "EA_" + lang.upper() + "_EN", "base.json"), encoding="utf-8"))
        m = b["meta"]
        ns = b["name_sim"]["stats"]
        ss = (b.get("struct_sim") or {}).get("stats") or {}
        ea.append({
            "code": code,
            "slug": slug,
            "color": color,
            "entities": m["entities"],
            "rel_triples": m["rel_triples"],
            "attr_triples": m["attr_triples"],
            "align_total": m["align_total"],
            "align_cov": m["align_cov"],
            "avg_degree": m["avg_degree"],
            "aligned_avg_deg": m.get("aligned_avg_deg") or m["avg_degree"],
            "unaligned_avg_deg": m.get("unaligned_avg_deg") or [0, 0],
            "name_exact": ns.get("exact", 0.0),
            "name_ge50": ns.get("ge50", 0.0),
            "name_median": ns.get("median", 0.0),
            "struct_median": ss.get("median", 0.0),
            "struct_mean": ss.get("mean", 0.0),
            "struct_ge30": ss.get("ge30", 0.0),
            "struct_zero": ss.get("zero_pct", 0.0),
        })
    return {"lp": lp, "ea": ea}


TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" type="image/svg+xml" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 48 48' fill='none'%3E%3Crect x='2' y='2' width='44' height='44' rx='12' fill='%23111827'/%3E%3Cpath d='M15.5 12.5V35.5' stroke='%23fff' stroke-width='4' stroke-linecap='round'/%3E%3Cpath d='M17.5 24L32 13' stroke='%2360A5FA' stroke-width='3.8' stroke-linecap='round'/%3E%3Cpath d='M22 20.6L32.5 34.5' stroke='%232DD4BF' stroke-width='3.8' stroke-linecap='round'/%3E%3Ccircle cx='32.5' cy='13' r='5' fill='%233B82F6'/%3E%3Ccircle cx='32.5' cy='34.5' r='5' fill='%2314B8A6'/%3E%3C/svg%3E">
<title>知识图谱数据集横向对比 · Compare</title>
<style>
:root{
  --bg:#f5f6f8; --card:#ffffff; --ink:#111827; --muted:#4b5563; --faint:#6b7280;
  --line:#e5e7eb; --line-2:#d1d5db; --accent:#2563eb; --lp:#1d4ed8; --ea:#0f766e;
  --mono:"SF Mono", ui-monospace, Menlo, Consolas, monospace;
}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{margin:0; background:var(--bg); color:var(--ink);
  font:14.5px/1.65 -apple-system,BlinkMacSystemFont,"Inter","PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif;
  -webkit-font-smoothing:antialiased}
.topnav{position:sticky; top:0; z-index:50; background:rgba(245,246,248,.88); backdrop-filter:saturate(1.2) blur(10px); -webkit-backdrop-filter:saturate(1.2) blur(10px); border-bottom:1px solid var(--line); box-shadow:0 1px 6px rgba(15,23,42,.03)}
.topnav-in{max-width:1220px; margin:0 auto; padding:9px 28px; display:flex; align-items:center; gap:8px 10px; flex-wrap:wrap}
.nav-logo{display:inline-flex; align-items:center; flex:0 0 auto; border-radius:7px; transition:opacity .15s}
.nav-logo:hover{opacity:.85}
.nav-back{height:31px; display:inline-flex; align-items:center; gap:5px; font-size:12.5px; color:#1f2937; text-decoration:none; font-weight:500; padding:0 11px; border-radius:8px; border:1px solid var(--line-2); background:#ffffff; white-space:nowrap; box-shadow:0 1px 1px rgba(15,23,42,.04), inset 0 1px 0 rgba(255,255,255,.85); transition:background .15s, border-color .15s, box-shadow .15s, transform .08s}
.nav-back:hover{background:#eef0f3; border-color:#9ca3af; color:var(--ink); box-shadow:0 2px 5px rgba(15,23,42,.07)}
.nav-back:active{transform:translateY(.5px); box-shadow:none}
.nav-sw{height:31px; font:500 12.5px/1 inherit; padding:0 28px 0 11px; border-radius:8px; border:1px solid var(--line-2); background:#ffffff url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='12' height='12' viewBox='0 0 12 12' fill='none'%3E%3Cpath d='M3 4.5L6 7.5L9 4.5' stroke='%234b5563' stroke-width='1.5' stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E") no-repeat right 9px center / 12px 12px; color:var(--ink); appearance:none; -webkit-appearance:none; cursor:pointer; box-shadow:0 1px 1px rgba(15,23,42,.04), inset 0 1px 0 rgba(255,255,255,.85); transition:border-color .15s, background-color .15s, box-shadow .15s}
.nav-sw:hover{border-color:#9ca3af; background-color:#fff}
.nav-sw:focus-visible{outline:none; border-color:var(--accent); box-shadow:0 0 0 3px rgba(37,99,235,.14)}
.nav-links{margin-left:auto; display:flex; align-items:center; gap:5px}
.nav-links a{height:30px; display:inline-flex; align-items:center; font-size:12px; font-weight:500; color:var(--muted); text-decoration:none; padding:0 9px; border-radius:7px; transition:all .15s}
.nav-links a:hover{background:#e5e7eb; color:var(--ink)}

.wrap{max-width:1220px; margin:0 auto; padding:28px 28px 72px}
h1{font-size:clamp(24px,3vw,32px); line-height:1.2; letter-spacing:-.02em; margin:0 0 8px}
.lead{max-width:860px; color:var(--muted); font-size:14px; margin:0}

.sec{margin-top:38px; scroll-margin-top:64px}
.sec-head{display:flex; align-items:baseline; gap:10px; border-bottom:1px solid var(--line); padding-bottom:10px; margin-bottom:14px}
.sec-head h2{margin:0; font-size:18px; letter-spacing:-.01em}

.card{background:var(--card); border:1px solid var(--line); border-radius:14px; padding:18px 20px; box-shadow:0 1px 0 rgba(15,23,42,.03)}
.card-head{display:flex; align-items:baseline; justify-content:space-between; gap:10px; margin-bottom:10px}
.card-head .t{font-size:13.5px; font-weight:600}
.card-head .s{font-size:11.5px; color:var(--faint)}
.cap{font-size:12px; color:var(--muted); margin-top:8px; line-height:1.55}
.grid-2{display:grid; grid-template-columns:1fr 1fr; gap:16px; margin-top:16px}

.tbl-wrap{overflow-x:auto}
table.cmp{width:100%; border-collapse:collapse; font-size:12.5px}
table.cmp th{font-weight:600; color:var(--muted); padding:7px 8px; border-bottom:1px solid var(--line-2); text-align:right; white-space:nowrap; cursor:pointer; user-select:none}
table.cmp th:first-child{text-align:left}
table.cmp th:hover{color:var(--ink)}
table.cmp th.sorted{color:var(--accent)}
table.cmp td{padding:8px 8px; border-bottom:1px dashed #e5e7eb; text-align:right; font-family:var(--mono); font-variant-numeric:tabular-nums; white-space:nowrap}
table.cmp td:first-child{text-align:left; font-family:inherit}
table.cmp tr:last-child td{border-bottom:none}
table.cmp a.ds-lnk{color:var(--ink); text-decoration:none; font-weight:600; display:inline-flex; align-items:center; gap:7px}
table.cmp a.ds-lnk:hover{color:var(--accent)}
table.cmp .dot{width:8px; height:8px; border-radius:50%; display:inline-block}
.badge-warn{background:#fdf0e4; color:#2563eb; padding:1px 6px; border-radius:5px; font-weight:600}
.badge-ok{background:#e9f6f0; color:#0f766e; padding:1px 6px; border-radius:5px; font-weight:600}

.chart{width:100%; height:auto; display:block; overflow:visible}
.chart .tick{font:10px var(--mono); fill:#6b7280}
.chart .lbl{font-size:11.5px; fill:#1f2937; font-weight:500}
.chart .axis-t{font-size:10.5px; fill:var(--faint)}

.leg-pills{display:flex; flex-wrap:wrap; gap:6px; margin-bottom:8px}
.lpill{display:inline-flex; align-items:center; gap:6px; font-size:12px; font-weight:500; color:#374151; background:#f3f4f6; border:1px solid #e5e7eb; border-radius:99px; padding:4px 11px; cursor:pointer; user-select:none; transition:background .15s, border-color .15s, color .15s, transform .08s, box-shadow .15s}
.lpill:hover{background:#e5e7eb; border-color:#d1d5db; box-shadow:0 1px 3px rgba(15,23,42,.06)}
.lpill:active{transform:translateY(.5px)}
.lpill i{width:9px; height:9px; border-radius:50%}
.lpill.on{background:#111827; color:#f9fafb; border-color:#111827; box-shadow:0 2px 6px rgba(15,23,42,.18)}
.lpill.dim{opacity:.45}

.stack-list{display:flex; flex-direction:column; gap:10px; margin-top:6px}
.stack-row{display:grid; grid-template-columns:86px 1fr; align-items:center; gap:10px; font-size:12px}
.stack-row .nm{font-weight:600; color:#1f2937}
.stack-bar{display:flex; height:16px; gap:2px; border-radius:4px; overflow:hidden}
.stack-bar .seg{height:100%; min-width:2px; border-radius:2px}
.stack-leg{display:flex; flex-wrap:wrap; gap:14px; margin-top:10px; font-size:11.5px; color:#374151}
.stack-leg span{display:inline-flex; align-items:center; gap:5px}
.stack-leg i{width:9px; height:9px; border-radius:2px; display:inline-block}

.tip{position:fixed; pointer-events:none; opacity:0; background:#111827; color:#f9fafb; padding:7px 10px; border-radius:8px; font-size:12px; line-height:1.5; z-index:99; max-width:300px; box-shadow:0 8px 22px rgba(15,23,42,.22); transition:opacity .1s}
.tip small{display:block; color:#9ca3af; font-size:11px}

footer{margin-top:52px; padding-top:16px; border-top:1px solid var(--line-2); color:var(--faint); font-size:12px; line-height:1.8}
@media (max-width:960px){.grid-2{grid-template-columns:1fr}}
@media (max-width:560px){.wrap{padding:24px 16px 56px}.topnav-in{padding:8px 16px}}
</style>
</head>
<body>
<nav class="topnav" aria-label="页面导航">
  <div class="topnav-in">
    <a class="nav-logo" href="index.html" title="返回总览索引"><svg width="24" height="24" viewBox="0 0 48 48" fill="none" aria-hidden="true"><rect x="2" y="2" width="44" height="44" rx="12" fill="#111827"/><path d="M15.5 12.5V35.5" stroke="#fff" stroke-width="3.4" stroke-linecap="round"/><path d="M17.5 24L32 13" stroke="#60A5FA" stroke-width="3.2" stroke-linecap="round"/><path d="M22 20.6L32.5 34.5" stroke="#2DD4BF" stroke-width="3.2" stroke-linecap="round"/><circle cx="15.5" cy="12.5" r="3.6" fill="#fff"/><circle cx="15.5" cy="24" r="4.2" fill="#111827" stroke="#fff" stroke-width="2.6"/><circle cx="15.5" cy="35.5" r="3.6" fill="#fff"/><circle cx="32.5" cy="13" r="4.4" fill="#3B82F6"/><circle cx="32.5" cy="34.5" r="4.4" fill="#14B8A6"/></svg></a>
    <a class="nav-back" href="index.html">← 总览索引</a>
    <select class="nav-sw" aria-label="跳转单页" onchange="if(this.value)location.href=this.value">
      <option value="" selected>数据集横向对比</option>
      <optgroup label="链路预测（LP）">
        <option value="fb15k237-kg-viz.html">FB15k-237</option>
        <option value="fb15k-kg-viz.html">FB15k</option>
        <option value="wn18rr-kg-viz.html">WN18RR</option>
        <option value="wn18-kg-viz.html">WN18</option>
        <option value="yago310-kg-viz.html">YAGO3-10</option>
      </optgroup>
      <optgroup label="实体对齐（EA）">
        <option value="ea-dbp15k-zh-en.html">DBP15K（ZH-EN）</option>
        <option value="ea-dbp15k-ja-en.html">DBP15K（JA-EN）</option>
        <option value="ea-dbp15k-fr-en.html">DBP15K（FR-EN）</option>
      </optgroup>
    </select>
    <div class="nav-links">
      <a href="#sec-lp">链路预测对比</a>
      <a href="#sec-ea">实体对齐对比</a>
    </div>
  </div>
</nav>

<div class="wrap">
  <h1>数据集横向对比</h1>
  <p class="lead">同坐标系对比 5 个链路预测基准与 3 个实体对齐基准的度分布、测试泄漏率、关系基数/语义模式及名称偏差与结构同构度。</p>

  <!-- A: 链路预测对比 -->
  <section class="sec" id="sec-lp">
    <div class="sec-head"><h2>链路预测基准对比（5 个）</h2></div>

    <div class="card">
      <div class="card-head"><span class="t">核心结构与泄漏指标总表</span><span class="s">点击列头可排序 · 点击数据集名进入详情页</span></div>
      <div class="tbl-wrap"><table class="cmp" id="lp-table"></table></div>
    </div>

    <div class="grid-2">
      <div class="card">
        <div class="card-head"><span class="t">度分布叠加对比 · 双对数 CCDF</span><span class="s">点击图例高亮单条曲线</span></div>
        <div class="leg-pills" id="ccdf-leg"></div>
        <div id="chart-ccdf"></div>
        <div class="cap">同坐标系下可见：<b>FB15k / FB15k-237</b> 整体最稠密、中位度最高；<b>WN18 / WN18RR</b> 最稀疏；<b>YAGO3-10</b> 实体最多、头部国家/机构枢纽极突出。</div>
      </div>
      <div class="card">
        <div class="card-head"><span class="t">测试集实体对泄漏率对比</span><span class="s">test 中两端已在 train 直接相连的比例</span></div>
        <div id="chart-leak"></div>
        <div class="cap"><b>FB15k（77.6%）与 WN18（94.0%）</b>存在严重的逆向关系泄漏；去泄漏版 <b>FB15k-237</b> 降为 <b>0.0%</b>；<b>WN18RR（34.9%）</b>来自对称关系本身；<b>YAGO3-10（52.7%）</b>则是同向多关系强共现（如 playsFor 与 isAffiliatedTo）。</div>
      </div>
    </div>

    <div class="grid-2">
      <div class="card">
        <div class="card-head"><span class="t">关系基数结构对比（1-1 / 1-N / N-1 / N-N）</span><span class="s">按关系数占比</span></div>
        <div id="chart-card-cmp"></div>
      </div>
      <div class="card">
        <div class="card-head"><span class="t">关系语义模式对比（反对称 / 成对逆关系 / 对称 / 混合）</span><span class="s">按训练集三元组占比</span></div>
        <div id="chart-pat-cmp"></div>
      </div>
    </div>
  </section>

  <!-- B: 实体对齐对比 -->
  <section class="sec" id="sec-ea">
    <div class="sec-head ea"><h2>实体对齐基准对比（DBP15K 三语言对）</h2></div>

    <div class="card">
      <div class="card-head"><span class="t">规模、采样度数偏差与对齐信号总表</span><span class="s">点击语言对进入双图详情页</span></div>
      <div class="tbl-wrap"><table class="cmp" id="ea-table"></table></div>
    </div>

    <div class="grid-2">
      <div class="card">
        <div class="card-head"><span class="t">名称信号（Name Bias）vs 结构同构度</span><span class="s">三个语言对关键指标对比</span></div>
        <div id="chart-ea-sig"></div>
        <div class="cap"><b>关键发现</b>：三个语言对的<b>结构同构度高度接近</b>（邻居重叠 ≥ 0.3 均在 64%–68%，中位数同为 0.40），但<b>名称完全相同占比</b>在 FR-EN 飙升至 <b>43.6%</b>（ZH 28.0% / JA 24.9%）——FR-EN 基准分数的拔高主要源自拉丁字母同形的 name bias。</div>
      </div>
      <div class="card">
        <div class="card-head"><span class="t">已对齐 vs 未对齐实体的平均度偏差</span><span class="s">Benchmark Sampling Bias</span></div>
        <div id="chart-ea-deg"></div>
        <div class="cap">DBP15K 中参与对齐标注的 15,000 对实体平均度显著高于同图谱中的未对齐实体，且英文侧（右图）始终比源语言侧更稠密。</div>
      </div>
    </div>
  </section>

  <footer>
    <b>数据口径</b>：本页汇总自全部 8 个离线数据集流水线产物（<code>out/*/base.json</code> 与 <code>transe_metrics.json</code>），d3 v7.9.2 已内嵌于本文件，双击离线可打开。<br>
    <b>数据声明</b>：各公开数据集版权归原作者所有，仅供学术研究、教学与学习交流使用，不得用于商业用途。
  </footer>
</div>
<div class="tip" id="tip"></div>

<script>const DATA = __DATA__;</script>
<script>__D3__</script>
<script>
(function(){
"use strict";
const fmt = d3.format(",");
const el = id => document.getElementById(id);
const tip = d3.select('#tip');
function showTip(h, e){ tip.html(h).style('opacity', 1); moveTip(e); }
function moveTip(e){
  const pad = 14, w = tip.node().offsetWidth, h = tip.node().offsetHeight;
  let x = e.clientX + pad, y = e.clientY + pad;
  if (x + w > window.innerWidth - 8) x = e.clientX - w - pad;
  if (y + h > window.innerHeight - 8) y = e.clientY - h - pad;
  tip.style('left', x + 'px').style('top', y + 'px');
}
function hideTip(){ tip.style('opacity', 0); }

/* ---------- A1: LP sortable table ---------- */
(function(){
  const cols = [
    {k:'key', lbl:'数据集', str:true},
    {k:'entities', lbl:'实体'},
    {k:'relations', lbl:'关系'},
    {k:'triples', lbl:'三元组'},
    {k:'avg_degree', lbl:'平均度'},
    {k:'median_degree', lbl:'中位度'},
    {k:'rev_pct', lbl:'逆向泄漏'},
    {k:'same_pct', lbl:'同向重对'},
    {k:'inv_pairs', lbl:'逆关系对'},
    {k:'mrr', lbl:'TransE MRR'},
    {k:'hits10', lbl:'Hits@10'},
  ];
  let sortKey = 'triples', asc = false;
  function render(){
    const rows = DATA.lp.slice().sort((a, b) => {
      const av = a[sortKey], bv = b[sortKey];
      return asc ? (av > bv ? 1 : -1) : (av < bv ? 1 : -1);
    });
    const ths = cols.map(c => `<th data-k="${c.k}" class="${c.k===sortKey?'sorted':''}">${c.lbl}${c.k===sortKey?(asc?' ↑':' ↓'):''}</th>`).join('');
    const trs = rows.map(r => `<tr>
      <td><a class="ds-lnk" href="${r.slug}"><i class="dot" style="background:${r.color}"></i>${r.key}</a></td>
      <td>${fmt(r.entities)}</td>
      <td>${fmt(r.relations)}</td>
      <td>${fmt(r.triples)}</td>
      <td>${r.avg_degree.toFixed(1)}</td>
      <td>${r.median_degree}</td>
      <td><span class="${r.rev_pct>=20?'badge-warn':'badge-ok'}">${r.rev_pct.toFixed(1)}%</span></td>
      <td><span class="${r.same_pct>=20?'badge-warn':''}">${r.same_pct.toFixed(1)}%</span></td>
      <td>${fmt(r.inv_pairs)}</td>
      <td>${r.mrr.toFixed(3)}</td>
      <td>${r.hits10.toFixed(1)}%</td>
    </tr>`).join('');
    el('lp-table').innerHTML = `<thead><tr>${ths}</tr></thead><tbody>${trs}</tbody>`;
    el('lp-table').querySelectorAll('th').forEach(th => {
      th.onclick = () => {
        const k = th.dataset.k;
        if (sortKey === k) asc = !asc; else { sortKey = k; asc = false; }
        render();
      };
    });
  }
  render();
})();

/* ---------- A2: CCDF overlay ---------- */
(function(){
  const ds = DATA.lp;
  const W = 560, H = 330, m = {t:16, r:20, l:48, b:42};
  const iw = W - m.l - m.r, ih = H - m.t - m.b;
  const maxk = d3.max(ds, d => d3.max(d.ccdf, p => p.k));
  const minp = d3.min(ds, d => d3.min(d.ccdf, p => p.p));
  const x = d3.scaleLog().domain([1, maxk]).range([0, iw]);
  const y = d3.scaleLog().domain([Math.max(1e-6, minp * 0.65), 1]).range([ih, 0]);
  const svg = d3.create('svg').attr('viewBox', `0 0 ${W} ${H}`).attr('class', 'chart');
  const g = svg.append('g').attr('transform', `translate(${m.l},${m.t})`);
  [1, .1, .01, .001, .0001].filter(v => v >= minp * 0.65).forEach(v => {
    g.append('line').attr('x1', 0).attr('x2', iw).attr('y1', y(v)).attr('y2', y(v)).attr('stroke', '#e5e7eb');
    g.append('text').attr('class', 'tick').attr('x', -8).attr('y', y(v)).attr('dy', '.35em').attr('text-anchor', 'end').text(v === 1 ? '1' : String(v).replace('0.', '.'));
  });
  [1, 10, 100, 1000, 10000].filter(v => v <= maxk).forEach(v => {
    g.append('line').attr('x1', x(v)).attr('x2', x(v)).attr('y1', 0).attr('y2', ih).attr('stroke', '#f3f4f6');
    g.append('text').attr('class', 'tick').attr('x', x(v)).attr('y', ih + 17).attr('text-anchor', 'middle').text(fmt(v));
  });
  g.append('text').attr('class', 'axis-t').attr('x', iw).attr('y', ih + 35).attr('text-anchor', 'end').text('无向度 k · 对数刻度');
  g.append('text').attr('class', 'axis-t').attr('x', 0).attr('y', -5).text('P(deg ≥ k)');
  const line = d3.line().x(d => x(d.k)).y(d => y(d.p));
  const paths = g.selectAll('path.curve').data(ds).join('path')
    .attr('class', 'curve').attr('fill', 'none')
    .attr('stroke', d => d.color).attr('stroke-width', 2).attr('stroke-linejoin', 'round')
    .attr('d', d => line(d.ccdf));
  el('chart-ccdf').appendChild(svg.node());

  let active = null;
  const leg = el('ccdf-leg');
  leg.innerHTML = ds.map(d => `<span class="lpill" data-k="${d.key}"><i style="background:${d.color}"></i>${d.key}</span>`).join('');
  leg.querySelectorAll('.lpill').forEach(p => {
    p.onclick = () => {
      active = (active === p.dataset.k) ? null : p.dataset.k;
      paths.attr('stroke-opacity', d => active === null || d.key === active ? 0.95 : 0.14)
           .attr('stroke-width', d => d.key === active ? 3 : 2);
      leg.querySelectorAll('.lpill').forEach(x => {
        x.classList.toggle('on', active !== null && x.dataset.k === active);
        x.classList.toggle('dim', active !== null && x.dataset.k !== active);
      });
    };
  });
})();

/* ---------- A3: Leakage grouped bar chart ---------- */
(function(){
  const ds = DATA.lp;
  const W = 560, H = 330, m = {t:28, r:16, l:42, b:46};
  const iw = W - m.l - m.r, ih = H - m.t - m.b;
  const x0 = d3.scaleBand().domain(ds.map(d => d.key)).range([0, iw]).padding(0.28);
  const x1 = d3.scaleBand().domain(['rev', 'same']).range([0, x0.bandwidth()]).padding(0.12);
  const y = d3.scaleLinear().domain([0, 100]).range([ih, 0]);
  const svg = d3.create('svg').attr('viewBox', `0 0 ${W} ${H}`).attr('class', 'chart');
  const g = svg.append('g').attr('transform', `translate(${m.l},${m.t})`);
  [0, 25, 50, 75, 100].forEach(v => {
    g.append('line').attr('x1', 0).attr('x2', iw).attr('y1', y(v)).attr('y2', y(v)).attr('stroke', '#e5e7eb');
    g.append('text').attr('class', 'tick').attr('x', -8).attr('y', y(v)).attr('dy', '.35em').attr('text-anchor', 'end').text(v + '%');
  });
  const cols = {rev: '#c2410c', same: '#1d4ed8'};
  const lbls = {rev: '逆向 (t,h) 在 train', same: '同向 (h,t) 在 train'};
  const grp = g.selectAll('g.b').data(ds).join('g').attr('transform', d => `translate(${x0(d.key)},0)`);
  ['rev', 'same'].forEach(k => {
    grp.append('rect')
      .attr('x', x1(k)).attr('y', d => y(d[k + '_pct'])).attr('width', x1.bandwidth())
      .attr('height', d => Math.max(2, ih - y(d[k + '_pct']))).attr('rx', 3).attr('fill', cols[k])
      .on('mouseenter', (ev, d) => showTip(`<b>${d.key}</b><small>${lbls[k]}：${d[k + '_pct']}%</small><small>任一方向合计：${d.either_pct}%</small>`, ev))
      .on('mousemove', moveTip).on('mouseleave', hideTip);
    grp.append('text').attr('class', 'tick').attr('text-anchor', 'middle')
      .attr('x', x1(k) + x1.bandwidth() / 2).attr('y', d => y(d[k + '_pct']) - 4)
      .text(d => d[k + '_pct'] >= 1 ? d[k + '_pct'].toFixed(0) + '%' : '0%');
  });
  g.selectAll('text.xl').data(ds).join('text').attr('class', 'lbl').attr('text-anchor', 'middle')
    .attr('x', d => x0(d.key) + x0.bandwidth() / 2).attr('y', ih + 22).text(d => d.key);
  const lg = svg.append('g').attr('transform', `translate(${m.l}, 11)`);
  [['逆向 (t, h) 在 train', cols.rev, 0], ['同向 (h, t) 在 train', cols.same, 1]].forEach(([nm, col, i]) => {
    lg.append('rect').attr('x', i * 165).attr('y', -5).attr('width', 10).attr('height', 10).attr('rx', 2).attr('fill', col);
    lg.append('text').attr('class', 'tick').attr('x', i * 165 + 15).attr('y', 3.5).text(nm);
  });
  el('chart-leak').appendChild(svg.node());
})();

/* ---------- A4: Stacked bars (cardinality + patterns) ---------- */
(function(){
  const cardCols = {'1-1':'#0f766e','1-N':'#1d4ed8','N-1':'#7c3aed','N-N':'#c2410c'};
  el('chart-card-cmp').innerHTML = `<div class="stack-list">` + DATA.lp.map(d => {
    const tot = d3.sum(d.cardinality, c => c.rels) || 1;
    const segs = d.cardinality.filter(c => c.rels > 0).map(c =>
      `<div class="seg" style="flex:${c.rels};background:${cardCols[c.type]}" title="${d.key} · ${c.type}：${c.rels} 个（${(100*c.rels/tot).toFixed(1)}%）"></div>`).join('');
    return `<div class="stack-row"><span class="nm">${d.key}</span><div class="stack-bar">${segs}</div></div>`;
  }).join('') + `</div><div class="stack-leg">` +
    Object.entries(cardCols).map(([k, c]) => `<span><i style="background:${c}"></i>${k}</span>`).join('') + `</div>`;

  const patCols = [['anti','反对称/单向','#1d4ed8'],['inv','成对逆关系','#d97706'],['sym','对称关系','#0f766e'],['mixed','混合/弱对称','#7c3aed']];
  el('chart-pat-cmp').innerHTML = `<div class="stack-list">` + DATA.lp.map(d => {
    const segs = (d.patterns || []).filter(c => c.triples > 0).map(c =>
      `<div class="seg" style="flex:${c.triples};background:${c.color}" title="${d.key} · ${c.label}：${c.rels} 种关系（${c.pct}% 三元组）"></div>`).join('');
    return `<div class="stack-row"><span class="nm">${d.key}</span><div class="stack-bar">${segs}</div></div>`;
  }).join('') + `</div><div class="stack-leg">` +
    patCols.map(([, l, c]) => `<span><i style="background:${c}"></i>${l}</span>`).join('') + `</div>`;
})();

/* ---------- B1: EA table ---------- */
(function(){
  const ths = ['语言对','左图实体','右图实体','关系三元组','属性三元组','覆盖率(左/右)','名称完全相同','名称≥0.5','结构重叠中位','结构≥0.3','0共同邻居'].map(x => `<th>${x}</th>`).join('');
  const trs = DATA.ea.map(r => `<tr>
    <td><a class="ds-lnk" href="${r.slug}"><i class="dot" style="background:${r.color}"></i>DBP15K ${r.code}</a></td>
    <td>${fmt(r.entities[0])}</td>
    <td>${fmt(r.entities[1])}</td>
    <td>${fmt(r.rel_triples[0] + r.rel_triples[1])}</td>
    <td>${fmt(r.attr_triples[0] + r.attr_triples[1])}</td>
    <td>${r.align_cov[0]}% / ${r.align_cov[1]}%</td>
    <td><span class="${r.name_exact>=35?'badge-warn':''}">${r.name_exact.toFixed(1)}%</span></td>
    <td>${r.name_ge50.toFixed(1)}%</td>
    <td>${r.struct_median.toFixed(2)}</td>
    <td>${r.struct_ge30.toFixed(1)}%</td>
    <td>${r.struct_zero.toFixed(1)}%</td>
  </tr>`).join('');
  el('ea-table').innerHTML = `<thead><tr>${ths}</tr></thead><tbody>${trs}</tbody>`;
})();

/* ---------- B2: EA Name bias vs Structural isomorphism ---------- */
(function(){
  const ds = DATA.ea;
  const W = 560, H = 310, m = {t:30, r:16, l:42, b:44};
  const iw = W - m.l - m.r, ih = H - m.t - m.b;
  const metrics = [
    {k:'name_exact', lbl:'名称完全相同', col:'#0f766e'},
    {k:'name_ge50', lbl:'名称 ≥ 0.5', col:'#5ea89f'},
    {k:'struct_ge30', lbl:'结构重叠 ≥ 0.3', col:'#1d4ed8'},
    {k:'struct_zero', lbl:'0 共同邻居', col:'#c2410c'},
  ];
  const x0 = d3.scaleBand().domain(ds.map(d => d.code)).range([0, iw]).padding(0.24);
  const x1 = d3.scaleBand().domain(metrics.map(x => x.k)).range([0, x0.bandwidth()]).padding(0.1);
  const y = d3.scaleLinear().domain([0, 80]).range([ih, 0]);
  const svg = d3.create('svg').attr('viewBox', `0 0 ${W} ${H}`).attr('class', 'chart');
  const g = svg.append('g').attr('transform', `translate(${m.l},${m.t})`);
  [0, 20, 40, 60, 80].forEach(v => {
    g.append('line').attr('x1', 0).attr('x2', iw).attr('y1', y(v)).attr('y2', y(v)).attr('stroke', '#e5e7eb');
    g.append('text').attr('class', 'tick').attr('x', -8).attr('y', y(v)).attr('dy', '.35em').attr('text-anchor', 'end').text(v + '%');
  });
  const grp = g.selectAll('g.b').data(ds).join('g').attr('transform', d => `translate(${x0(d.code)},0)`);
  metrics.forEach(mt => {
    grp.append('rect').attr('x', x1(mt.k)).attr('y', d => y(d[mt.k])).attr('width', x1.bandwidth())
      .attr('height', d => ih - y(d[mt.k])).attr('rx', 2.5).attr('fill', mt.col)
      .on('mouseenter', (ev, d) => showTip(`<b>DBP15K ${d.code}</b><small>${mt.lbl}：${d[mt.k]}%</small>`, ev))
      .on('mousemove', moveTip).on('mouseleave', hideTip);
    grp.append('text').attr('class', 'tick').attr('text-anchor', 'middle')
      .attr('x', x1(mt.k) + x1.bandwidth() / 2).attr('y', d => y(d[mt.k]) - 4)
      .text(d => d[mt.k].toFixed(0) + '%');
  });
  g.selectAll('text.xl').data(ds).join('text').attr('class', 'lbl').attr('text-anchor', 'middle')
    .attr('x', d => x0(d.code) + x0.bandwidth() / 2).attr('y', ih + 22).text(d => 'DBP15K ' + d.code);
  const lg = svg.append('g').attr('transform', `translate(${m.l}, 11)`);
  metrics.forEach((mt, i) => {
    lg.append('rect').attr('x', i * 124).attr('y', -5).attr('width', 9).attr('height', 9).attr('rx', 2).attr('fill', mt.col);
    lg.append('text').attr('class', 'tick').attr('x', i * 124 + 13).attr('y', 3.5).text(mt.lbl);
  });
  el('chart-ea-sig').appendChild(svg.node());
})();

/* ---------- B3: EA aligned vs unaligned degree bias ---------- */
(function(){
  const ds = DATA.ea;
  const W = 560, H = 310, m = {t:30, r:16, l:42, b:44};
  const iw = W - m.l - m.r, ih = H - m.t - m.b;
  const bars = [
    {lbl:'左·已对齐', get:d => d.aligned_avg_deg[0], col:'#1d4ed8'},
    {lbl:'左·未对齐', get:d => d.unaligned_avg_deg[0], col:'#93c5fd'},
    {lbl:'右·已对齐', get:d => d.aligned_avg_deg[1], col:'#c2410c'},
    {lbl:'右·未对齐', get:d => d.unaligned_avg_deg[1], col:'#fdba74'},
  ];
  const mx = d3.max(ds, d => d3.max(bars, b => b.get(d))) * 1.18;
  const x0 = d3.scaleBand().domain(ds.map(d => d.code)).range([0, iw]).padding(0.24);
  const x1 = d3.scaleBand().domain(bars.map(b => b.lbl)).range([0, x0.bandwidth()]).padding(0.1);
  const y = d3.scaleLinear().domain([0, mx]).range([ih, 0]).nice();
  const svg = d3.create('svg').attr('viewBox', `0 0 ${W} ${H}`).attr('class', 'chart');
  const g = svg.append('g').attr('transform', `translate(${m.l},${m.t})`);
  y.ticks(4).forEach(v => {
    g.append('line').attr('x1', 0).attr('x2', iw).attr('y1', y(v)).attr('y2', y(v)).attr('stroke', '#e5e7eb');
    g.append('text').attr('class', 'tick').attr('x', -8).attr('y', y(v)).attr('dy', '.35em').attr('text-anchor', 'end').text(v);
  });
  const grp = g.selectAll('g.b').data(ds).join('g').attr('transform', d => `translate(${x0(d.code)},0)`);
  bars.forEach(b => {
    grp.append('rect').attr('x', x1(b.lbl)).attr('y', d => y(b.get(d))).attr('width', x1.bandwidth())
      .attr('height', d => ih - y(b.get(d))).attr('rx', 2.5).attr('fill', b.col)
      .on('mouseenter', (ev, d) => showTip(`<b>DBP15K ${d.code}</b><small>${b.lbl}平均度：${b.get(d)}</small>`, ev))
      .on('mousemove', moveTip).on('mouseleave', hideTip);
    grp.append('text').attr('class', 'tick').attr('text-anchor', 'middle')
      .attr('x', x1(b.lbl) + x1.bandwidth() / 2).attr('y', d => y(b.get(d)) - 4)
      .text(d => b.get(d).toFixed(1));
  });
  g.selectAll('text.xl').data(ds).join('text').attr('class', 'lbl').attr('text-anchor', 'middle')
    .attr('x', d => x0(d.code) + x0.bandwidth() / 2).attr('y', ih + 22).text(d => 'DBP15K ' + d.code);
  const lg = svg.append('g').attr('transform', `translate(${m.l}, 11)`);
  bars.forEach((b, i) => {
    lg.append('rect').attr('x', i * 112).attr('y', -5).attr('width', 9).attr('height', 9).attr('rx', 2).attr('fill', b.col);
    lg.append('text').attr('class', 'tick').attr('x', i * 112 + 13).attr('y', 3.5).text(b.lbl);
  });
  el('chart-ea-deg').appendChild(svg.node());
})();
})();
</script>
</body>
</html>
"""


def build():
    data = load_payload()
    d3 = open(os.path.join(ROOT, "vendor", "d3.min.js"), encoding="utf-8").read()
    blob = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    html = TEMPLATE.replace("__DATA__", blob).replace("__D3__", d3)
    target = os.path.join(ROOT, "compare.html")
    open(target, "w", encoding="utf-8").write(html)
    print("wrote", target, round(os.path.getsize(target) / 1024), "KB")


if __name__ == "__main__":
    build()
