#!/usr/bin/env python3
"""从 scripts/template_gen.html 与 scripts/ea_template.html 派生上传 demo 的结果页：

  upload_demo/web/lp.html   <- template_gen.html（fetch 结果；TransE 区改为结构投影）
  upload_demo/web/ea.html   <- ea_template.html（fetch 结果；文案改为通用版）

改了模板后重新运行本脚本即可同步。
"""
import html as _html
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(ROOT, "scripts")
WEB = os.path.join(HERE, "web")


def rep(s, old, new, cnt=1):
    n = s.count(old)
    assert n == cnt, f"replace failed (found {n}, expected {cnt}): {old[:70]!r}"
    return s.replace(old, new)


HEADER_OLD = """  <h1>__H1__</h1>
  <p class="lead">__LEAD__</p>
  <div class="chips">
__CHIPS__
  </div>"""
HEADER_NEW = """  <h1 id="doc-h1">—</h1>
  <p class="lead" id="doc-lead"></p>
  <div class="chips" id="doc-chips"></div>"""

CHIP_LINK = """'<a class="chip" href="/" style="text-decoration:none;border-style:dashed">← 上传另一个数据集</a>'"""

FETCH_OPEN = """(async function(){
"use strict";
const __id = new URLSearchParams(location.search).get('id');
if (!__id){ document.querySelector('.wrap').innerHTML = '<p style="padding:60px 0">缺少结果 id，<a href="/">返回上传页</a></p>'; return; }
let __res;
try {
  const __r = await fetch('/api/result/' + encodeURIComponent(__id));
  if (!__r.ok) throw new Error('HTTP ' + __r.status);
  __res = await __r.json();
} catch (e) {
  document.querySelector('.wrap').innerHTML = '<p style="padding:60px 0">读取结果失败：' + e.message + ' · <a href="/">返回上传页</a></p>';
  return;
}
{
  const m0 = __res.base ? __res.base.meta : __res.meta;
  if (m0.title) document.title = m0.title;
  document.getElementById('doc-h1').textContent = m0.title || '';
  document.getElementById('doc-lead').innerHTML = m0.lead || '';
  document.getElementById('doc-chips').innerHTML = (m0.chips || []).map(c => '<span class="chip">' + c + '</span>').join('') + """ + CHIP_LINK + """;
  const __foot = document.getElementById('doc-foot');
  if (__foot && m0.foot) __foot.innerHTML = m0.foot;
  const __exp = document.getElementById('nav-export');
  if (__exp){ __exp.href = '/api/export/' + encodeURIComponent(__id); __exp.style.display = ''; }
  const __cmp = document.getElementById('nav-compare');
  if (__cmp) __cmp.style.display = '';
  const __rep = document.getElementById('nav-report');
  if (__rep) __rep.style.display = '';
  const __cln = document.getElementById('nav-clean');
  if (__cln) __cln.style.display = '';
}
"""


def rep_block(s, start_marker, end_marker, new):
    a = s.index(start_marker)
    b = s.index(end_marker, a) + len(end_marker)
    return s[:a] + new + s[b:]


LOGO_SVG = '<svg width="24" height="24" viewBox="0 0 48 48" fill="none" aria-hidden="true"><rect x="2" y="2" width="44" height="44" rx="12" fill="#111827"/><path d="M15.5 12.5V35.5" stroke="#fff" stroke-width="3.4" stroke-linecap="round"/><path d="M17.5 24L32 13" stroke="#60A5FA" stroke-width="3.2" stroke-linecap="round"/><path d="M22 20.6L32.5 34.5" stroke="#2DD4BF" stroke-width="3.2" stroke-linecap="round"/><circle cx="15.5" cy="12.5" r="3.6" fill="#fff"/><circle cx="15.5" cy="24" r="4.2" fill="#111827" stroke="#fff" stroke-width="2.6"/><circle cx="15.5" cy="35.5" r="3.6" fill="#fff"/><circle cx="32.5" cy="13" r="4.4" fill="#3B82F6"/><circle cx="32.5" cy="34.5" r="4.4" fill="#14B8A6"/></svg>'

UPLOAD_NAV_LP = f"""<nav class="topnav" aria-label="页面导航">
  <div class="topnav-in">
    <a class="nav-logo" href="/" title="返回上传工作台">{LOGO_SVG}</a>
    <a class="nav-back" href="/">← 返回上传</a>
    <div class="nav-links">
      <a href="#sec-overview">总览</a>
      <a href="#sec-structure">结构</a>
      <a href="#sec-graph">图谱</a>
      <a href="#sec-embed">投影</a>
      <span class="nav-sep" aria-hidden="true"></span>
      <a class="tool-pill" id="nav-compare" href="#" style="display:none">基准对比</a>
      <a class="tool-pill" id="nav-report" href="#" style="display:none">报告 / LaTeX</a>
      <a class="tool-pill" id="nav-clean" href="#" style="display:none">清洗导出</a>
      <a class="pri-pill" id="nav-export" href="#" style="display:none">导出离线 HTML</a>
    </div>
  </div>
</nav>"""

UPLOAD_NAV_EA = f"""<nav class="topnav" aria-label="页面导航">
  <div class="topnav-in">
    <a class="nav-logo" href="/" title="返回上传工作台">{LOGO_SVG}</a>
    <a class="nav-back" href="/">← 返回上传</a>
    <div class="nav-links">
      <a href="#sec-overview">总览</a>
      <a href="#sec-structure">特征</a>
      <a href="#sec-graph">双图</a>
      <span class="nav-sep" aria-hidden="true"></span>
      <a class="tool-pill" id="nav-compare" href="#" style="display:none">基准对比</a>
      <a class="tool-pill" id="nav-report" href="#" style="display:none">报告 / LaTeX</a>
      <a class="pri-pill" id="nav-export" href="#" style="display:none">导出离线 HTML</a>
    </div>
  </div>
</nav>"""


EXPLORE_CSS = """
.exp-bar{display:flex; flex-wrap:wrap; align-items:center; gap:8px 9px; padding:10px 16px; background:linear-gradient(180deg,#f3f4f6,#eef0f3); border-bottom:1px solid var(--line); font-size:12px}
.exp-tag{font-size:10.5px; font-weight:700; letter-spacing:.08em; text-transform:uppercase; color:#1d4ed8; background:#eff6ff; border:1px solid #bfdbfe; border-radius:6px; padding:3px 7px; white-space:nowrap}
.exp-ac{position:relative; display:inline-flex; align-items:center}
.exp-ac input{width:210px; height:30px; padding:0 10px 0 30px; border:1px solid var(--line-2); border-radius:8px; background:#ffffff url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='14' height='14' viewBox='0 0 16 16' fill='none'%3E%3Ccircle cx='7' cy='7' r='4.75' stroke='%236b7280' stroke-width='1.5'/%3E%3Cpath d='M10.7 10.7L14 14' stroke='%236b7280' stroke-width='1.5' stroke-linecap='round'/%3E%3C/svg%3E") no-repeat 9px center / 13px 13px; font:12.5px inherit; color:var(--ink); outline:none; box-shadow:inset 0 1px 2px rgba(15,23,42,.03); transition:border-color .15s, box-shadow .15s, background-color .15s}
.exp-ac input:hover{border-color:#9ca3af; background-color:#fff}
.exp-ac input:focus{border-color:var(--accent); background-color:#fff; box-shadow:0 0 0 3px rgba(37,99,235,.12)}
.exp-ac input::placeholder{color:#9ca3af}
.exp-bar select{height:30px; font:500 12px/1 inherit; padding:0 26px 0 9px; border:1px solid var(--line-2); border-radius:8px; background:#ffffff url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='12' height='12' viewBox='0 0 12 12' fill='none'%3E%3Cpath d='M3 4.5L6 7.5L9 4.5' stroke='%234b5563' stroke-width='1.5' stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E") no-repeat right 8px center / 11px 11px; color:var(--ink); appearance:none; -webkit-appearance:none; cursor:pointer; box-shadow:0 1px 1px rgba(15,23,42,.04), inset 0 1px 0 rgba(255,255,255,.85); transition:border-color .15s, background-color .15s, box-shadow .15s}
.exp-bar select:hover{border-color:#9ca3af; background-color:#fff}
.exp-bar select:focus-visible{outline:none; border-color:var(--accent); box-shadow:0 0 0 3px rgba(37,99,235,.13)}
.exp-drop{position:absolute; top:calc(100% + 5px); left:0; width:308px; max-height:248px; overflow:auto; scrollbar-width:thin; scrollbar-color:#d1d5db transparent; background:#ffffff; border:1px solid var(--line-2); border-radius:10px; box-shadow:0 12px 28px rgba(15,23,42,.15); padding:4px; z-index:40; display:none}
.exp-drop.open{display:block}
.exp-opt{display:flex; justify-content:space-between; align-items:center; gap:8px; padding:6px 9px; border-radius:7px; cursor:pointer; font-size:12px; transition:background .12s}
.exp-opt:hover{background:#eef0f3}
.exp-opt .nm{overflow:hidden; text-overflow:ellipsis; white-space:nowrap; color:var(--ink); font-weight:500}
.exp-opt .dg{font-family:var(--mono); font-size:11px; color:var(--faint); white-space:nowrap}
.exp-btn{height:30px; display:inline-flex; align-items:center; justify-content:center; gap:5px; font:500 12px/1 inherit; padding:0 12px; border-radius:8px; border:1px solid var(--line-2); background:#ffffff; color:#1f2937; cursor:pointer; white-space:nowrap; box-shadow:0 1px 1px rgba(15,23,42,.04), inset 0 1px 0 rgba(255,255,255,.85); transition:background .15s, border-color .15s, box-shadow .15s, transform .08s}
.exp-btn:hover{background:#eef0f3; border-color:#9ca3af; color:var(--ink); box-shadow:0 2px 5px rgba(15,23,42,.07)}
.exp-btn:active{transform:translateY(.5px); box-shadow:none}
.exp-btn:focus-visible{outline:none; border-color:var(--accent); box-shadow:0 0 0 3px rgba(37,99,235,.14)}
.exp-btn.pri{background:#111827; border-color:#111827; color:#ffffff; box-shadow:0 1px 2px rgba(15,23,42,.18)}
.exp-btn.pri:hover{background:#1f2937; border-color:#1f2937; color:#fff; box-shadow:0 2px 6px rgba(15,23,42,.24)}
.exp-msg{font-size:12px; color:var(--muted)}
.path-bar{display:none; flex-wrap:wrap; align-items:center; gap:8px; padding:10px 16px; background:#f9fafb; border-bottom:1px solid var(--line); font-size:12.5px}
.path-bar.open{display:flex}
.path-out{width:100%; font-size:12px; color:#1f2937; line-height:1.7; margin-top:2px}
.path-out .chain{background:#ffffff; border:1px solid #e5e7eb; border-radius:8px; padding:5px 10px; margin-top:5px; font-family:var(--mono); font-size:11.5px; overflow-x:auto; white-space:nowrap}
.d-acts{display:flex; flex-wrap:wrap; gap:6px; margin-top:10px}
.d-acts button{height:28px; display:inline-flex; align-items:center; font:500 11.5px/1 inherit; padding:0 10px; border-radius:7px; border:1px solid var(--line-2); background:#f8fafc; color:#1f2937; cursor:pointer; box-shadow:0 1px 1px rgba(15,23,42,.04); transition:background .15s, border-color .15s, transform .08s}
.d-acts button:hover{background:#e5e7eb; border-color:#9ca3af}
.d-acts button:active{transform:translateY(.5px)}
@keyframes modalIn{from{opacity:0; transform:translateY(8px) scale(.985)}to{opacity:1; transform:none}}
.kg-modal-bg{position:fixed; inset:0; background:rgba(15,23,42,.44); backdrop-filter:blur(4px); -webkit-backdrop-filter:blur(4px); z-index:90; display:none; align-items:center; justify-content:center; padding:20px}
.kg-modal-bg.open{display:flex}
.kg-modal{background:#ffffff; border:1px solid var(--line-2); border-radius:16px; width:min(760px, 96vw); max-height:86vh; overflow:auto; scrollbar-width:thin; scrollbar-color:#d1d5db transparent; padding:20px 24px; box-shadow:0 22px 60px rgba(15,23,42,.26); animation:modalIn .18s ease-out}
.kg-modal-h{display:flex; align-items:center; justify-content:space-between; gap:10px; border-bottom:1px solid var(--line); padding-bottom:12px; margin-bottom:14px}
.kg-modal-h h3{margin:0; font-size:16px; font-weight:650; letter-spacing:-.01em}
.kg-modal pre{background:#f3f4f6; border:1px solid var(--line); border-radius:10px; padding:12px 14px; font:12px/1.6 var(--mono); overflow:auto; max-height:360px; white-space:pre; color:#1f2937; margin:12px 0; scrollbar-width:thin; scrollbar-color:#d1d5db transparent}
.kg-modal .m-tabs{display:inline-flex; gap:3px; padding:3px; border-radius:10px; background:#ebedf0; border:1px solid #d1d5db; flex-wrap:wrap}
.kg-modal .m-tabs button{height:28px; display:inline-flex; align-items:center; font:500 12px/1 inherit; padding:0 12px; border-radius:7px; border:1px solid transparent; background:transparent; color:#374151; cursor:pointer; transition:all .15s}
.kg-modal .m-tabs button:hover{background:rgba(255,255,255,.7); color:var(--ink)}
.kg-modal .m-tabs button.on{background:#111827; border-color:#111827; color:#ffffff; box-shadow:0 1px 3px rgba(15,23,42,.2)}
.kg-modal .m-opts{display:flex; flex-direction:column; gap:7px; margin:12px 0; font-size:13px}
.kg-modal .m-opts label{display:flex; align-items:center; gap:9px; padding:7px 10px; border-radius:9px; border:1px solid var(--line); background:#f8fafc; cursor:pointer; transition:background .14s, border-color .14s}
.kg-modal .m-opts label:hover{background:#f3f4f6; border-color:var(--line-2)}
.kg-modal .m-opts label:has(input:checked){background:#eff6ff; border-color:#93c5fd}
.kg-modal .m-opts input[type=checkbox]{appearance:none; -webkit-appearance:none; width:15px; height:15px; margin:0; flex:0 0 15px; border-radius:4px; border:1.5px solid #cbd5e1; background:#ffffff; cursor:pointer}
.kg-modal .m-opts input[type=checkbox]:checked{border-color:var(--accent); background:var(--accent) url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='10' height='10' viewBox='0 0 10 10' fill='none'%3E%3Cpath d='M2 5.2L4.2 7.4L8.2 2.8' stroke='%23ffffff' stroke-width='1.7' stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E") no-repeat center / 9px 9px}
.kg-modal .m-sum{background:#f3f4f6; border:1px solid var(--line); border-radius:10px; padding:11px 14px; font-size:12.5px; line-height:1.7; margin:10px 0}
.kg-modal .m-acts{display:flex; gap:8px; align-items:center; margin-top:14px; flex-wrap:wrap}
"""

LP_EXPLORE_HTML = """  <div class="card graph-card">
    <div class="exp-bar" id="lp-exp-bar">
      <span class="exp-tag">全图探索</span>
      <div class="exp-ac"><input id="exp-seed" type="search" placeholder="搜索全图任意实体换种子…" autocomplete="off"><div class="exp-drop" id="exp-seed-drop"></div></div>
      <label class="sel" style="font-size:12px">跳数
        <select id="exp-hops"><option value="1">1 跳</option><option value="2" selected>2 跳</option></select>
      </label>
      <label class="sel" style="font-size:12px">节点上限
        <select id="exp-max"><option value="62" selected>62</option><option value="120">120</option><option value="200">200</option><option value="300">300</option></select>
      </label>
      <span id="exp-time-wrap" style="display:none;align-items:center;gap:6px">
        <label class="sel" style="font-size:12px">时间窗 <select id="exp-tmin"></select></label>
        <span style="color:var(--faint)">~</span>
        <select id="exp-tmax"></select>
      </span>
      <button class="exp-btn" id="exp-path-toggle">两点路径查询</button>
      <button class="exp-btn" id="exp-restore" style="display:none">恢复初始子图</button>
      <span class="exp-msg" id="exp-msg"></span>
    </div>
    <div class="path-bar" id="path-bar">
      <span class="exp-tag">最短路径</span>
      <div class="exp-ac"><input id="path-src" type="search" placeholder="起点实体…" autocomplete="off"><div class="exp-drop" id="path-src-drop"></div></div>
      <span style="color:var(--faint)">→</span>
      <div class="exp-ac"><input id="path-dst" type="search" placeholder="终点实体…" autocomplete="off"><div class="exp-drop" id="path-dst-drop"></div></div>
      <button class="exp-btn pri" id="path-go">查找最短推理路径</button>
      <div class="path-out" id="path-out"></div>
    </div>
    <div class="graph-toolbar">"""

EA_EXPLORE_HTML = """  <div class="card graph-card">
    <div class="exp-bar" id="ea-exp-bar">
      <span class="exp-tag">全图探索</span>
      <div class="exp-ac"><input id="exp-ea-seed" type="search" placeholder="搜索全图任意左/右实体切换双图种子…" autocomplete="off" style="width:280px"><div class="exp-drop" id="exp-ea-drop"></div></div>
      <label class="sel" style="font-size:12px">单侧上限
        <select id="exp-ea-max"><option value="18" selected>18</option><option value="30">30</option><option value="45">45</option></select>
      </label>
      <button class="exp-btn" id="exp-ea-restore" style="display:none">恢复初始子图</button>
      <span class="exp-msg" id="exp-ea-msg"></span>
    </div>
    <div class="graph-toolbar">"""

LP_EXPLORE_JS = """
/* ================= upload_demo 全图动态探索（LP） ================= */
(function(){
  const rid = __id;
  const origGraph = B.graph;
  let curGraph = origGraph;
  const msgEl = el('exp-msg');
  const restoreBtn = el('exp-restore');
  let curSeed = origGraph.seed;

  // 导出离线 HTML 时携带当前探索子图（所见即所导）
  const navExp = el('nav-export');
  if (navExp){
    navExp.addEventListener('click', async ev => {
      if (curGraph === origGraph) return;
      ev.preventDefault();
      try {
        const r = await fetch('/api/export/' + encodeURIComponent(rid), {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({graph: curGraph}),
        });
        if (!r.ok) throw new Error('HTTP ' + r.status);
        const blob = await r.blob();
        const a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = (B.meta.dataset || 'kg-dataset') + '-kg-viz.html';
        a.click();
        setTimeout(() => URL.revokeObjectURL(a.href), 1500);
      } catch (e){ location.href = navExp.href; }
    });
  }

  function setMsg(t){ if (msgEl) msgEl.textContent = t || ''; }

  function bindAC(inputId, dropId, onPick){
    const inp = el(inputId), drop = el(dropId);
    if (!inp || !drop) return;
    let timer = null, seq = 0;
    async function query(q){
      const mySeq = ++seq;
      try {
        const r = await fetch('/api/search/' + encodeURIComponent(rid) + '?q=' + encodeURIComponent(q) + '&limit=15');
        if (!r.ok || mySeq !== seq) return;
        const j = await r.json();
        if (mySeq !== seq) return;
        const items = j.items || [];
        if (!items.length){ drop.innerHTML = '<div class="exp-opt"><span class="nm" style="color:var(--faint)">无匹配实体</span></div>'; drop.classList.add('open'); return; }
        drop.innerHTML = items.map(it =>
          `<div class="exp-opt" data-id="${esc(it.id)}" data-nm="${esc(it.name)}"><span class="nm">${esc(it.name)}</span><span class="dg">度 ${fmt(it.deg)}</span></div>`).join('');
        drop.classList.add('open');
        drop.querySelectorAll('.exp-opt[data-id]').forEach(opt => {
          opt.onmousedown = e => {
            e.preventDefault();
            inp.value = opt.dataset.nm;
            inp.dataset.eid = opt.dataset.id;
            drop.classList.remove('open');
            if (onPick) onPick(opt.dataset.id, opt.dataset.nm);
          };
        });
      } catch (e){}
    }
    inp.addEventListener('input', () => {
      delete inp.dataset.eid;
      ++seq;
      clearTimeout(timer);
      timer = setTimeout(() => query(inp.value), 120);
    });
    inp.addEventListener('focus', () => {
      clearTimeout(timer);
      timer = setTimeout(() => query(inp.value), 60);
    });
    inp.addEventListener('blur', () => setTimeout(() => drop.classList.remove('open'), 180));
  }

  async function loadSeed(eid){
    if (!eid) return;
    const hops = el('exp-hops') ? el('exp-hops').value : '2';
    const maxN = el('exp-max') ? el('exp-max').value : '62';
    const tmin = el('exp-tmin') && el('exp-tmin').value ? '&t_min=' + encodeURIComponent(el('exp-tmin').value) : '';
    const tmax = el('exp-tmax') && el('exp-tmax').value ? '&t_max=' + encodeURIComponent(el('exp-tmax').value) : '';
    setMsg('正在抽取子图…');
    try {
      const r = await fetch('/api/subgraph/' + encodeURIComponent(rid) + '?seed=' + encodeURIComponent(eid) + '&hops=' + encodeURIComponent(hops) + '&max_nodes=' + encodeURIComponent(maxN) + tmin + tmax);
      const j = await r.json();
      if (!r.ok || j.error) throw new Error(j.error || ('HTTP ' + r.status));
      curSeed = eid;
      curGraph = j.graph;
      window.__renderLPGraph(j.graph);
      if (restoreBtn) restoreBtn.style.display = '';
      setMsg('已切换至 ' + (j.graph.seed_name || eid) + '（' + (j.graph.nodes ? j.graph.nodes.length : 0) + ' 节点）');
    } catch (e){ setMsg('切换失败：' + e.message); }
  }
  window.__jumpToSeed = loadSeed;

  async function expandNode(eid){
    const existing = (window.__kg && window.__kg.nodes || []).map(n => n.id);
    setMsg('正在展开邻居…');
    try {
      const r = await fetch('/api/expand/' + encodeURIComponent(rid), {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({node: eid, existing, limit: 15}),
      });
      const j = await r.json();
      if (!r.ok || j.error) throw new Error(j.error || ('HTTP ' + r.status));
      curGraph = j.graph;
      window.__renderLPGraph(j.graph);
      if (restoreBtn) restoreBtn.style.display = '';
      setMsg(j.added ? `已新展开 ${j.added} 个邻居` : '该节点的邻居已全部在视野内');
    } catch (e){ setMsg('展开失败：' + e.message); }
  }

  bindAC('exp-seed', 'exp-seed-drop', eid => loadSeed(eid));
  bindAC('path-src', 'path-src-drop', null);
  bindAC('path-dst', 'path-dst-drop', null);

  if (el('exp-hops')) el('exp-hops').addEventListener('change', () => { if (curSeed) loadSeed(curSeed); });
  if (el('exp-max')) el('exp-max').addEventListener('change', () => { if (curSeed) loadSeed(curSeed); });
  if (B.temporal && B.temporal.available && B.temporal.timeline && B.temporal.timeline.length > 1 && el('exp-time-wrap')){
    const tw = el('exp-time-wrap'), smin = el('exp-tmin'), smax = el('exp-tmax');
    tw.style.display = 'inline-flex';
    const bins = B.temporal.timeline;
    smin.innerHTML = '<option value="">最早</option>' + bins.map(b => `<option value="${b.lo}">${esc(b.label)}</option>`).join('');
    smax.innerHTML = '<option value="">最晚</option>' + bins.map(b => `<option value="${b.hi}">${esc(b.label)}</option>`).join('');
    smin.addEventListener('change', () => { if (curSeed) loadSeed(curSeed); });
    smax.addEventListener('change', () => { if (curSeed) loadSeed(curSeed); });
  }
  if (restoreBtn) restoreBtn.addEventListener('click', () => {
    curSeed = origGraph.seed;
    curGraph = origGraph;
    if (el('exp-max')) el('exp-max').value = '62';
    if (el('exp-tmin')) el('exp-tmin').value = '';
    if (el('exp-tmax')) el('exp-tmax').value = '';
    window.__renderLPGraph(origGraph);
    restoreBtn.style.display = 'none';
    if (el('path-out')) el('path-out').innerHTML = '';
    setMsg('已恢复初始子图');
  });

  if (el('exp-path-toggle')) el('exp-path-toggle').addEventListener('click', () => {
    el('path-bar').classList.toggle('open');
  });
  if (el('path-go')) el('path-go').addEventListener('click', async () => {
    const s = el('path-src').dataset.eid, t = el('path-dst').dataset.eid;
    const out = el('path-out');
    if (!s || !t){ out.textContent = '请先从下拉列表中分别选择起点与终点实体。'; return; }
    out.textContent = '正在搜索最短推理路径…';
    try {
      const r = await fetch('/api/path/' + encodeURIComponent(rid) + '?src=' + encodeURIComponent(s) + '&dst=' + encodeURIComponent(t) + '&max_hops=4');
      const j = await r.json();
      if (!r.ok || j.error) throw new Error(j.error || ('HTTP ' + r.status));
      if (!j.found){ out.textContent = '4 跳以内未找到连通路径。'; return; }
      curGraph = j.graph;
      window.__renderLPGraph(j.graph);
      if (restoreBtn) restoreBtn.style.display = '';
      out.innerHTML = `找到 <b>${j.length}</b> 跳最短路径（展示前 ${j.paths.length} 条）：` + j.paths.map(p => {
        const segs = [esc(p[0].s_name)];
        p.forEach(st => segs.push((st.dir === -1 ? ' ←[' : ' —[') + esc(st.r) + (st.dir === -1 ? ']— ' : ']→ ') + esc(st.t_name)));
        return `<div class="chain">${segs.join('')}</div>`;
      }).join('');
    } catch (e){ out.textContent = '路径查询失败：' + e.message; }
  });

  async function drillCommunity(ci){
    const maxN = el('exp-max') ? el('exp-max').value : '62';
    setMsg(`正在下钻社区 ${ci + 1} 核心实体…`);
    try {
      const r = await fetch('/api/community_subgraph/' + encodeURIComponent(rid) + '?comm=' + encodeURIComponent(ci) + '&max_nodes=' + encodeURIComponent(maxN));
      const j = await r.json();
      if (!r.ok || j.error) throw new Error(j.error || ('HTTP ' + r.status));
      curSeed = j.graph.seed;
      curGraph = j.graph;
      window.__renderLPGraph(j.graph);
      if (restoreBtn) restoreBtn.style.display = '';
      setMsg(`已下钻至社区 ${ci + 1}（${j.graph.nodes ? j.graph.nodes.length : 0} 节点）`);
    } catch (e){ setMsg('社区下钻失败：' + e.message); }
  }

  if (window.__lpGraphState){
    window.__lpGraphState.onDetailExtra = (d, slot) => {
      if (!slot) return;
      if (d.id && String(d.id).startsWith('__comm:')){
        const ci = parseInt(String(d.id).slice(7), 10) || 0;
        slot.innerHTML = `<div class="d-acts"><button data-act="drill" style="background:#111827;color:#f9fafb;border-color:#111827">下钻查看该社区核心实体子图 →</button></div>`;
        slot.querySelector('[data-act="drill"]').onclick = () => drillCommunity(ci);
        return;
      }
      if (d.id && String(d.id).startsWith('__rel:')){
        slot.innerHTML = '';
        return;
      }
      slot.innerHTML = `<div class="d-acts"><button data-act="seed">以此为种子</button><button data-act="exp">展开更多邻居 (+15)</button><button data-act="src">设为路径起点</button></div>`;
      slot.querySelector('[data-act="seed"]').onclick = () => loadSeed(d.id);
      slot.querySelector('[data-act="exp"]').onclick = () => expandNode(d.id);
      slot.querySelector('[data-act="src"]').onclick = () => {
        el('path-bar').classList.add('open');
        el('path-src').value = d.n; el('path-src').dataset.eid = d.id;
        el('path-dst').focus();
      };
    };
  }

  // ---- 体检报告 / LaTeX 导出 + 一键数据清洗导出 ----
  (function initTools(){
    const modal = document.createElement('div');
    modal.className = 'kg-modal-bg';
    modal.innerHTML = '<div class="kg-modal" id="kg-modal-box"></div>';
    document.body.appendChild(modal);
    modal.addEventListener('click', ev => { if (ev.target === modal) modal.classList.remove('open'); });
    const box = modal.querySelector('#kg-modal-box');

    async function openReport(fmtInit){
      let curFmt = fmtInit || 'latex';
      modal.classList.add('open');
      async function loadFmt(f){
        curFmt = f;
        box.innerHTML = `<div class="kg-modal-h"><h3>数据集体检报告与论文表格导出</h3><button class="exp-btn" id="m-close">关闭</button></div>
          <div class="m-tabs"><button data-f="latex" class="${f==='latex'?'on':''}">LaTeX 论文表</button><button data-f="md" class="${f==='md'?'on':''}">Markdown 报告</button><button data-f="json" class="${f==='json'?'on':''}">结构化 JSON</button></div>
          <pre id="m-pre">加载中…</pre>
          <div class="m-acts"><button class="exp-btn pri" id="m-copy">一键复制</button><a class="exp-btn" id="m-dl" style="text-decoration:none" href="/api/report/${encodeURIComponent(rid)}?format=${f}&download=1">下载文件</a><span class="exp-msg" id="m-msg"></span></div>`;
        box.querySelector('#m-close').onclick = () => modal.classList.remove('open');
        box.querySelectorAll('.m-tabs button').forEach(b => b.onclick = () => loadFmt(b.dataset.f));
        const r = await fetch('/api/report/' + encodeURIComponent(rid) + '?format=' + encodeURIComponent(f));
        const j = await r.json();
        box.querySelector('#m-pre').textContent = j.text || j.error || '';
        box.querySelector('#m-copy').onclick = async () => {
          try { await navigator.clipboard.writeText(j.text || ''); box.querySelector('#m-msg').textContent = '已复制到剪贴板'; }
          catch (e){ box.querySelector('#m-msg').textContent = '复制失败，请手动全选复制'; }
        };
      }
      loadFmt(curFmt);
    }

    async function openClean(){
      modal.classList.add('open');
      box.innerHTML = `<div class="kg-modal-h"><h3>一键清洗并导出标准三元组 ZIP</h3><button class="exp-btn" id="m-close">关闭</button></div>
        <div class="m-opts">
          <label><input type="checkbox" id="c-dedup" checked> 去除重复三元组（含 train / valid / test 跨划分去重）</label>
          <label><input type="checkbox" id="c-sl" checked> 移除自环三元组（h = t）</label>
          <label><input type="checkbox" id="c-leak"> 移除验证/测试集实体对泄漏（去除 (h,t) 或 (t,h) 已在 train 出现的评测边，类 FB15k-237 清洗）</label>
          <label><input type="checkbox" id="c-unseen"> 移除验证/测试集冷启动三元组（去除 train 未出现的实体或关系）</label>
          <label><input type="checkbox" id="c-split"> 重新随机切分 Train / Valid / Test（80% / 10% / 10%，适合单文件无划分数据）</label>
        </div>
        <div class="m-sum" id="c-sum">正在预览清洗效果…</div>
        <div class="m-acts">
          <button class="exp-btn pri" id="c-dl">下载清洗后 ZIP（含 clean_report.txt）</button>
          <span class="exp-msg" id="c-msg"></span>
        </div>`;
      box.querySelector('#m-close').onclick = () => modal.classList.remove('open');
      const getOpts = () => ({
        dedup: box.querySelector('#c-dedup').checked,
        remove_self_loops: box.querySelector('#c-sl').checked,
        remove_rev_leakage: box.querySelector('#c-leak').checked,
        remove_unseen_eval: box.querySelector('#c-unseen').checked,
        auto_split: box.querySelector('#c-split').checked,
      });
      async function preview(){
        const s = box.querySelector('#c-sum');
        s.textContent = '正在计算清洗前后统计…';
        try {
          const r = await fetch('/api/clean/' + encodeURIComponent(rid), {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify(Object.assign({dry_run: true}, getOpts())),
          });
          const j = await r.json();
          if (!r.ok || j.error) throw new Error(j.error || ('HTTP ' + r.status));
          const b = j.before, a = j.after, rm = j.removed;
          s.innerHTML = `<b>清洗前</b>：Train ${fmt(b.train)} · Valid ${fmt(b.valid)} · Test ${fmt(b.test)}（合计 ${fmt(b.total)}）<br>`
            + `<b>清洗后</b>：Train ${fmt(a.train)} · Valid ${fmt(a.valid)} · Test ${fmt(a.test)}（合计 ${fmt(a.total)}，共移除 <b>${fmt(j.total_removed)}</b> 条）<br>`
            + `<span style="color:var(--muted)">明细：去重 ${fmt(rm.dups_removed)} · 自环 ${fmt(rm.self_loops_removed)} · 泄漏 ${fmt(rm.leakage_removed)} · 冷启动 ${fmt(rm.unseen_removed)}</span>`;
        } catch (e){ s.textContent = '预览失败：' + e.message; }
      }
      box.querySelectorAll('.m-opts input').forEach(cb => cb.onchange = preview);
      box.querySelector('#c-dl').onclick = async () => {
        const msg = box.querySelector('#c-msg');
        msg.textContent = '正在打包清洗后的 ZIP…';
        try {
          const r = await fetch('/api/clean/' + encodeURIComponent(rid), {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify(Object.assign({dry_run: false}, getOpts())),
          });
          if (!r.ok) throw new Error('HTTP ' + r.status);
          const blob = await r.blob();
          const a = document.createElement('a');
          a.href = URL.createObjectURL(blob);
          a.download = (B.meta.dataset || 'kg-dataset') + '-cleaned.zip';
          a.click();
          setTimeout(() => URL.revokeObjectURL(a.href), 1500);
          msg.textContent = '已开始下载';
        } catch (e){ msg.textContent = '下载失败：' + e.message; }
      };
      preview();
    }

    async function openCompare(){
      modal.classList.add('open');
      box.innerHTML = `<div class="kg-modal-h"><h3>与经典链路预测基准横向对比</h3><button class="exp-btn" id="m-close">关闭</button></div><div class="m-sum">正在加载基准数据…</div>`;
      box.querySelector('#m-close').onclick = () => modal.classList.remove('open');
      const r = await fetch('/api/benchmarks');
      const j = await r.json();
      const bms = j.lp || [];
      const m = B.meta;
      const tot = m.triples.train + m.triples.valid + m.triples.test;
      const revLk = (B.diagnostics && B.diagnostics.leakage && B.diagnostics.leakage.available) ? B.diagnostics.leakage.rev_pct : 0;
      const symObj = (B.diagnostics && B.diagnostics.patterns && B.diagnostics.patterns.counts || []).find(c => c.key === 'sym');
      const symPct = symObj ? symObj.pct : 0;
      const cur = {dataset: m.dataset + '（当前）', entities: m.entities, relations: m.relations, triples: tot, avg_degree: m.avg_degree, rev_leak: revLk, sym_pct: symPct, models: '—', self: true};
      // 找最相似基准（对数规模 + 平均度 + 对称率 + 泄漏率综合距离）
      let bestBm = bms[0], bestDist = 1e9;
      bms.forEach(bm => {
        const d = Math.abs(Math.log10(Math.max(1, cur.avg_degree)) - Math.log10(Math.max(1, bm.avg_degree))) * 1.4
          + Math.abs(Math.log10(Math.max(1, cur.relations)) - Math.log10(Math.max(1, bm.relations))) * 0.9
          + Math.abs(cur.sym_pct - bm.sym_pct) / 30 + Math.abs(cur.rev_leak - bm.rev_leak) / 40;
        if (d < bestDist){ bestDist = d; bestBm = bm; }
      });
      const rows = [cur, ...bms].map(x =>
        `<tr style="${x.self ? 'background:#eff6ff;font-weight:600' : ''}"><td>${esc(x.dataset)}</td><td>${fmt(x.entities)}</td><td>${fmt(x.relations)}</td><td>${fmt(x.triples)}</td><td>${Number(x.avg_degree).toFixed(1)}</td><td>${x.rev_leak}%</td><td>${x.sym_pct}%</td></tr>`).join('');
      box.innerHTML = `<div class="kg-modal-h"><h3>与经典链路预测基准横向对比</h3><button class="exp-btn" id="m-close">关闭</button></div>
        <div class="m-sum">结构画像最接近 <b>${esc(bestBm.dataset)}</b>；参考基线建议：<b>${esc(bestBm.models)}</b>。</div>
        <table class="asym-tbl" style="margin-top:8px"><thead><tr><th>数据集</th><th>实体</th><th>关系</th><th>三元组</th><th>平均度</th><th>逆向泄漏</th><th>对称占比</th></tr></thead><tbody>${rows}</tbody></table>`;
      box.querySelector('#m-close').onclick = () => modal.classList.remove('open');
    }

    if (el('nav-compare')) el('nav-compare').addEventListener('click', ev => { ev.preventDefault(); openCompare(); });
    if (el('nav-report')) el('nav-report').addEventListener('click', ev => { ev.preventDefault(); openReport('latex'); });
    if (el('nav-clean')) el('nav-clean').addEventListener('click', ev => { ev.preventDefault(); openClean(); });
  })();
})();
"""

EA_EXPLORE_JS = """
/* ================= upload_demo 全图动态探索（EA） ================= */
(function(){
  const rid = __id;
  const origGraph = B.graph;
  let curGraph = origGraph;
  const inp = el('exp-ea-seed'), drop = el('exp-ea-drop'), msgEl = el('exp-ea-msg'), restoreBtn = el('exp-ea-restore');
  let curSeedId = origGraph.seedA, curSide = 'A';
  function setMsg(t){ if (msgEl) msgEl.textContent = t || ''; }

  const navExp = el('nav-export');
  if (navExp){
    navExp.addEventListener('click', async ev => {
      if (curGraph === origGraph) return;
      ev.preventDefault();
      try {
        const r = await fetch('/api/export/' + encodeURIComponent(rid), {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({graph: curGraph}),
        });
        if (!r.ok) throw new Error('HTTP ' + r.status);
        const blob = await r.blob();
        const a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = (B.meta.dataset || 'ea-dataset') + '-kg-viz.html';
        a.click();
        setTimeout(() => URL.revokeObjectURL(a.href), 1500);
      } catch (e){ location.href = navExp.href; }
    });
  }

  async function loadEASeed(eid, side){
    if (!eid) return;
    const maxS = el('exp-ea-max') ? el('exp-ea-max').value : '18';
    setMsg('正在切换双图子图…');
    try {
      const r = await fetch('/api/subgraph/' + encodeURIComponent(rid) + '?seed=' + encodeURIComponent(eid) + '&side=' + encodeURIComponent(side || 'A') + '&max_side=' + encodeURIComponent(maxS));
      const j = await r.json();
      if (!r.ok || j.error) throw new Error(j.error || ('HTTP ' + r.status));
      curSeedId = eid; curSide = side || 'A';
      curGraph = j.graph;
      window.__renderEAGraph(j.graph);
      if (restoreBtn) restoreBtn.style.display = '';
      setMsg('已切换双图子图（' + (j.graph.nodes ? j.graph.nodes.length : 0) + ' 节点）');
    } catch (e){ setMsg('切换失败：' + e.message); }
  }

  let timer = null, seq = 0;
  async function query(q){
    const mySeq = ++seq;
    try {
      const r = await fetch('/api/search/' + encodeURIComponent(rid) + '?q=' + encodeURIComponent(q) + '&limit=16');
      if (!r.ok || mySeq !== seq) return;
      const j = await r.json();
      if (mySeq !== seq) return;
      const items = j.items || [];
      if (!items.length){ drop.innerHTML = '<div class="exp-opt"><span class="nm" style="color:var(--faint)">无匹配实体</span></div>'; drop.classList.add('open'); return; }
      drop.innerHTML = items.map(it =>
        `<div class="exp-opt" data-id="${esc(it.id)}" data-side="${it.side}" data-nm="${esc(it.name)}"><span class="nm">[${it.side === 'A' ? '左' : '右'}] ${esc(it.name)}${it.partner ? ' ↔ ' + esc(it.partner) : ''}</span><span class="dg">度 ${fmt(it.deg)}</span></div>`).join('');
      drop.classList.add('open');
      drop.querySelectorAll('.exp-opt[data-id]').forEach(opt => {
        opt.onmousedown = e => {
          e.preventDefault();
          inp.value = opt.dataset.nm;
          drop.classList.remove('open');
          loadEASeed(opt.dataset.id, opt.dataset.side);
        };
      });
    } catch (e){}
  }
  if (inp && drop){
    inp.addEventListener('input', () => { ++seq; clearTimeout(timer); timer = setTimeout(() => query(inp.value), 120); });
    inp.addEventListener('focus', () => { clearTimeout(timer); timer = setTimeout(() => query(inp.value), 60); });
    inp.addEventListener('blur', () => setTimeout(() => drop.classList.remove('open'), 180));
  }
  if (el('exp-ea-max')) el('exp-ea-max').addEventListener('change', () => { if (curSeedId) loadEASeed(curSeedId, curSide); });
  if (restoreBtn) restoreBtn.addEventListener('click', () => {
    curSeedId = origGraph.seedA; curSide = 'A';
    curGraph = origGraph;
    if (el('exp-ea-max')) el('exp-ea-max').value = '18';
    window.__renderEAGraph(origGraph);
    restoreBtn.style.display = 'none';
    setMsg('已恢复初始双图');
  });
  if (window.__eaGraphState){
    window.__eaGraphState.onDetailExtra = (d, slot) => {
      if (!slot) return;
      slot.innerHTML = `<div class="d-acts"><button data-act="seed">以此实体为双图种子</button></div>`;
      slot.querySelector('[data-act="seed"]').onclick = () => loadEASeed(d.eid, d.s);
    };
  }
  if (el('nav-report')){
    const modal = document.createElement('div');
    modal.className = 'kg-modal-bg';
    modal.innerHTML = '<div class="kg-modal" id="kg-modal-box"></div>';
    document.body.appendChild(modal);
    modal.addEventListener('click', ev => { if (ev.target === modal) modal.classList.remove('open'); });
    const box = modal.querySelector('#kg-modal-box');
    async function loadEAFmt(f){
      modal.classList.add('open');
      box.innerHTML = `<div class="kg-modal-h"><h3>实体对齐数据集体检报告与论文表格导出</h3><button class="exp-btn" id="m-close">关闭</button></div>
        <div class="m-tabs"><button data-f="latex" class="${f==='latex'?'on':''}">LaTeX 论文表</button><button data-f="md" class="${f==='md'?'on':''}">Markdown 报告</button><button data-f="json" class="${f==='json'?'on':''}">结构化 JSON</button></div>
        <pre id="m-pre">加载中…</pre>
        <div class="m-acts"><button class="exp-btn pri" id="m-copy">一键复制</button><a class="exp-btn" style="text-decoration:none" href="/api/report/${encodeURIComponent(rid)}?format=${f}&download=1">下载文件</a><span class="exp-msg" id="m-msg"></span></div>`;
      box.querySelector('#m-close').onclick = () => modal.classList.remove('open');
      box.querySelectorAll('.m-tabs button').forEach(b => b.onclick = () => loadEAFmt(b.dataset.f));
      const r = await fetch('/api/report/' + encodeURIComponent(rid) + '?format=' + encodeURIComponent(f));
      const j = await r.json();
      box.querySelector('#m-pre').textContent = j.text || j.error || '';
      box.querySelector('#m-copy').onclick = async () => {
        try { await navigator.clipboard.writeText(j.text || ''); box.querySelector('#m-msg').textContent = '已复制到剪贴板'; }
        catch (e){ box.querySelector('#m-msg').textContent = '复制失败，请手动全选复制'; }
      };
    }
    el('nav-report').addEventListener('click', ev => { ev.preventDefault(); loadEAFmt('latex'); });
    if (el('nav-compare')) el('nav-compare').addEventListener('click', async ev => {
      ev.preventDefault();
      modal.classList.add('open');
      box.innerHTML = `<div class="kg-modal-h"><h3>与经典实体对齐基准横向对比</h3><button class="exp-btn" id="m-close">关闭</button></div><div class="m-sum">正在加载基准数据…</div>`;
      box.querySelector('#m-close').onclick = () => modal.classList.remove('open');
      const r = await fetch('/api/benchmarks');
      const j = await r.json();
      const bms = j.ea || [];
      const m = B.meta;
      const cur = {
        dataset: m.dataset + '（当前）', entities: m.entities, triples: m.rel_triples, pairs: m.align_total,
        avg_degree: m.avg_degree, name_exact: (B.name_sim && B.name_sim.stats ? B.name_sim.stats.exact : 0),
        struct_med: (B.struct_sim && B.struct_sim.stats ? B.struct_sim.stats.median : 0), self: true,
      };
      const rows = [cur, ...bms].map(x =>
        `<tr style="${x.self ? 'background:#eff6ff;font-weight:600' : ''}"><td>${esc(x.dataset)}</td><td>${fmt(x.entities[0])} / ${fmt(x.entities[1])}</td><td>${fmt(x.pairs)}</td><td>${x.avg_degree[0]} / ${x.avg_degree[1]}</td><td>${x.name_exact}%</td><td>${Number(x.struct_med).toFixed(3)}</td></tr>`).join('');
      const tip = cur.name_exact >= 35 ? '当前数据集名称完全一致率高（强 name bias），评测建议做去名称消融。'
        : (cur.struct_med < 0.25 ? '1 跳结构同构度偏低，纯 GNN 易受限，建议融合多跳邻域、属性或名称信息。' : '结构同构度较好，适合评测图结构对齐模型（Dual-AMN / RREA / GCN-Align）。');
      box.innerHTML = `<div class="kg-modal-h"><h3>与经典实体对齐基准横向对比</h3><button class="exp-btn" id="m-close">关闭</button></div>
        <div class="m-sum">${tip}</div>
        <table class="asym-tbl" style="margin-top:8px"><thead><tr><th>数据集</th><th>左右实体</th><th>对齐对</th><th>平均度</th><th>名完全一致</th><th>结构同构中位</th></tr></thead><tbody>${rows}</tbody></table>`;
      box.querySelector('#m-close').onclick = () => modal.classList.remove('open');
    });
  }
})();
"""


def _apply_lp_common(s):
    # 04 区整段替换为结构投影
    a = s.index("<!-- 04 嵌入 -->")
    b = s.index("<footer>", a)
    new_sec = """<!-- 04 结构投影 -->
<section class="sec" id="sec-embed">
  <div class="sec-head"><h2>结构投影（Louvain 社区 × 连接模式）</h2></div>
  <p class="sec-desc" id="embed-desc"></p>
  <div class="card scatter-card">
    <div class="scatter-head">
      <div class="search-wrap"><input id="s-search" type="search" placeholder="在散点里找实体（回车定位）…" autocomplete="off"></div>
      <span class="hit" id="s-hit"></span>
      <span class="s" style="font-size:11.5px;color:var(--faint);margin-left:auto">滚轮缩放 · 点击散点看近邻 · 点击图例高亮社区</span>
      <button class="btn" id="s-reset" style="margin-left:0">重置视图</button>
    </div>
    <div class="snn-bar" id="s-nn" style="display:none"></div>
    <svg id="tsne" viewBox="0 0 1120 540" preserveAspectRatio="xMidYMid meet" role="img" aria-label="结构投影散点图"></svg>
    <div class="slegend" id="s-legend"></div>
    <div class="cap" id="cap-scatter"></div>
  </div>
  <div class="card" id="err-card" style="display:none;margin-top:18px">
    <div class="card-head"><span class="t">模型预测错误诊断</span><span class="s" id="err-sub"></span></div>
    <div class="metrics" id="err-kpis" style="margin:8px 0 14px"></div>
    <div class="grid-2" style="margin-top:8px">
      <div>
        <div class="card-head"><span class="t" style="font-size:12.5px">按实体度数分桶 MRR</span><span class="s">诊断长尾 / 冷启动性能衰减</span></div>
        <div id="err-deg-chart"></div>
      </div>
      <div>
        <div class="card-head"><span class="t" style="font-size:12.5px">表现最差关系 Top 10</span><span class="s">按 MRR 升序</span></div>
        <table class="asym-tbl" id="err-rel-tbl"></table>
      </div>
    </div>
    <div class="card-head" style="margin-top:16px"><span class="t" style="font-size:12.5px">典型高排名错误案例（点击跳转子图检查邻域）</span><span class="s">Rank &gt; 10</span></div>
    <table class="asym-tbl" id="err-cases-tbl"></table>
  </div>
</section>

"""
    s = s[:a] + new_sec + s[b:]

    # footer
    fa = s.index("<footer>")
    fb = s.index("</footer>", fa) + len("</footer>")
    new_foot = """<footer>
  <div id="foot-data"></div>
  <div><b>计算</b>：统计、Louvain 社区与结构投影（基于前 24 种关系画像与度数特征做 PCA）均由本机 Python 服务完成；全部渲染使用 d3 v7.9.2，离线可用。</div>
  <div><b>说明</b>：子图是为可读性做过筛选的 2 跳邻域，并非全图的随机采样；全图统计以 01 / 02 节为准。</div>
</footer>"""
    s = s[:fa] + new_foot + s[fb:]

    # 划分条过滤 0 值
    s = rep(s, "el('split-bar').innerHTML = B.splits.map(s =>", "el('split-bar').innerHTML = B.splits.filter(s => s.n > 0).map(s =>")
    s = rep(s, "el('split-legend').innerHTML = B.splits.map(s =>", "el('split-legend').innerHTML = B.splits.filter(s => s.n > 0).map(s =>")

    # 去掉 metrics 区块
    ma = s.index("  // metrics\n")
    mb = s.index("  // search\n", ma)
    s = s[:ma] + s[mb:]

    # 投影不是 t-SNE，改掉说明文案；并追加 note
    s = rep(s, "t-SNE 只保留局部邻域结构，簇的形状与簇间距离不宜过度解读。",
            "PCA 只保留方差最大的前两个主成分，簇的形状与簇间距离不宜过度解读。")
    s = rep(s, "簇的形状与簇间距离不宜过度解读。`;", "簇的形状与簇间距离不宜过度解读。` + (S.note ? `<br><b>说明</b>：${S.note}` : '');")
    return s


def _apply_ea_common(s):
    # 属性三元组只在有值时显示
    s = rep(s, "el('st-tric').textContent = `左 ${fmt(m.rel_triples[0])} · 右 ${fmt(m.rel_triples[1])}（另有属性三元组 ${fmt(m.attr_triples[0] + m.attr_triples[1])}）`;",
            "el('st-tric').textContent = `左 ${fmt(m.rel_triples[0])} · 右 ${fmt(m.rel_triples[1])}` + ((m.attr_triples[0] + m.attr_triples[1]) ? `（另有属性三元组 ${fmt(m.attr_triples[0] + m.attr_triples[1])}）` : '');")

    # 对齐对说明由服务端生成
    pa = s.index("  el('pair-cap').innerHTML = `对齐对是")
    pb = s.index("})();", pa)
    s = s[:pa] + "  el('pair-cap').innerHTML = m.pair_cap || '';\n" + s[pb:]

    # 度分布说明通用化
    s = rep(s, '<div class="cap">两张图的度分布都呈重尾，但<b>右图（英文 DBpedia）的尾部更重</b>：同一批对齐实体在英文侧往往连接更多。实体对齐模型的邻域聚合会受这种度不匹配影响。</div>',
            '<div class="cap" id="deg-cap"></div>')
    s = rep(s, "  el('rel-right-s').textContent = `全部 ${fmt(B.meta.relations[1])} 种关系`;\n",
            "  el('rel-right-s').textContent = `全部 ${fmt(B.meta.relations[1])} 种关系`;\n  el('deg-cap').innerHTML = B.meta.deg_cap || '';\n")

    # 名称相似度
    s = rep(s, '<span class="s">Jaccard · 源实体转写名 vs 目标名</span>', '<span class="s">Jaccard · 左图名 vs 右图名</span>')
    s = rep(s, "  // ---- 名称相似度直方图 ----\n  (function(){\n    const hist = B.name_sim.hist, st = B.name_sim.stats;",
            "  // ---- 名称相似度直方图 ----\n  (function(){\n"
            "    if (!B.name_sim.available){\n"
            "      el('chart-sim').innerHTML = '<div style=\"padding:56px 12px;text-align:center;color:var(--muted);font-size:13px;line-height:1.8\">没有可比较的实体名称<br><span style=\"font-size:12px;color:var(--faint)\">' + (B.name_sim.note || '') + '</span></div>';\n"
            "      el('sim-cap').innerHTML = '';\n"
            "      return;\n"
            "    }\n"
            "    const hist = B.name_sim.hist, st = B.name_sim.stats;")
    s = rep(s, "Jaccard(转写名, 英文名)", "Jaccard(左图名, 右图名)")
    ca = s.index("  el('sim-cap').innerHTML = `把源实体的<b>转写名</b>")
    cb = s.index("  // ---- 结构同构度直方图 ----", ca)
    s = s[:ca] + "  el('sim-cap').innerHTML = B.name_sim.cap || '';\n  el('ex-sub').textContent = B.meta.ex_sub || '按度数挑选的对齐对';\n\n" + s[cb:]

    # 样例卡片副标题
    s = rep(s, '<span class="s">取自 test_links · 按度数选</span>', '<span class="s" id="ex-sub">按度数挑选的对齐对</span>')
    s = rep(s, '<span class="j">J ${r.j.toFixed(2)}</span>', '<span class="j">${B.name_sim.available ? \'J \' + r.j.toFixed(2) : \'—\'}</span>')
    return s


def build_lp():
    s = open(os.path.join(SRC, "template_gen.html"), encoding="utf-8").read()
    s = rep_block(s, "<!-- @nav:start -->", "<!-- @nav:end -->", UPLOAD_NAV_LP)
    s = rep(s, "</style>", EXPLORE_CSS + "</style>")
    s = rep(s, '  <div class="card graph-card">\n    <div class="graph-toolbar">', LP_EXPLORE_HTML)
    s = rep(s, "<title>__TITLE__</title>", "<title>上传数据集 · 知识图谱数据集可视化</title>")
    s = rep(s, HEADER_OLD, HEADER_NEW)
    s = _apply_lp_common(s)

    # 去掉内嵌 DATA，d3 改由本地服务提供
    s = rep(s, "<script>const DATA = __DATA__;</script>\n", "")
    s = rep(s, "<script>__D3__</script>", '<script src="/d3.min.js"></script>')
    s = rep(s, '(function(){\n"use strict";\nconst B = DATA.base, S = DATA.scatter, M = DATA.metrics;',
            FETCH_OPEN + 'const B = __res.base, S = __res.scatter;')
    s = rep(s, "\n})();\n</script>", LP_EXPLORE_JS + "\n})();\n</script>")

    open(os.path.join(WEB, "lp.html"), "w", encoding="utf-8").write(s)
    print("wrote", os.path.join(WEB, "lp.html"), len(s) // 1024, "KB")


def build_ea():
    s = open(os.path.join(SRC, "ea_template.html"), encoding="utf-8").read()
    s = rep_block(s, "<!-- @nav:start -->", "<!-- @nav:end -->", UPLOAD_NAV_EA)
    s = rep(s, "</style>", EXPLORE_CSS + "</style>")
    s = rep(s, '  <div class="card graph-card">\n    <div class="graph-toolbar">', EA_EXPLORE_HTML)
    s = rep(s, "<title>__TITLE__</title>", "<title>上传数据集 · 实体对齐数据集可视化</title>")
    s = rep(s, HEADER_OLD, HEADER_NEW)
    s = rep(s, "<footer>\n  __FOOT__\n</footer>", '<footer id="doc-foot"></footer>')
    s = rep(s, "<script>const DATA = __DATA__;</script>\n", "")
    s = rep(s, "<script>__D3__</script>", '<script src="/d3.min.js"></script>')
    s = rep(s, '(function(){\n"use strict";\nconst B = DATA;', FETCH_OPEN + "const B = __res.base;")
    s = _apply_ea_common(s)
    s = rep(s, "\n})();\n</script>", EA_EXPLORE_JS + "\n})();\n</script>")

    open(os.path.join(WEB, "ea.html"), "w", encoding="utf-8").write(s)
    print("wrote", os.path.join(WEB, "ea.html"), len(s) // 1024, "KB")


def export_offline_html(payload):
    """把上传分析结果打包为 100% 自包含离线单文件 HTML（内嵌 d3 与数据，无任何外部依赖）。"""
    d3 = open(os.path.join(ROOT, "vendor", "d3.min.js"), encoding="utf-8").read()
    task = payload.get("task")
    base = payload["base"]
    m = base["meta"]
    title = _html.escape(m.get("title") or m.get("dataset") or "知识图谱可视化")
    lead = m.get("lead") or ""
    chips_list = list(m.get("chips") or []) + ["离线导出"]
    chips_html = "\n".join(f'    <span class="chip">{c}</span>' for c in chips_list)

    if task == "lp":
        s = open(os.path.join(SRC, "template_gen.html"), encoding="utf-8").read()
        nav = (f'<nav class="topnav" aria-label="页面导航"><div class="topnav-in">'
               f'<span class="nav-logo">{LOGO_SVG}</span>'
               f'<span class="nav-back" style="cursor:default">{_html.escape(m.get("dataset", "上传数据集"))} · 离线报告</span>'
               f'<div class="nav-links"><a href="#sec-overview">总览</a><a href="#sec-structure">结构</a>'
               f'<a href="#sec-graph">图谱</a><a href="#sec-embed">投影</a></div></div></nav>')
        s = rep_block(s, "<!-- @nav:start -->", "<!-- @nav:end -->", nav)
        s = _apply_lp_common(s)
        s = rep(s, 'const B = DATA.base, S = DATA.scatter, M = DATA.metrics;', 'const B = DATA.base, S = DATA.scatter;')
        blob = json.dumps({"base": base, "scatter": payload["scatter"]}, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
        return (s.replace("__TITLE__", title).replace("__H1__", title)
                 .replace("__LEAD__", lead).replace("__CHIPS__", chips_html)
                 .replace("__DATA__", blob).replace("__D3__", d3))

    # EA
    s = open(os.path.join(SRC, "ea_template.html"), encoding="utf-8").read()
    nav = (f'<nav class="topnav" aria-label="页面导航"><div class="topnav-in">'
           f'<span class="nav-logo">{LOGO_SVG}</span>'
           f'<span class="nav-back" style="cursor:default">{_html.escape(m.get("dataset", "实体对齐数据集"))} · 离线报告</span>'
           f'<div class="nav-links"><a href="#sec-overview">总览</a><a href="#sec-structure">特征</a>'
           f'<a href="#sec-graph">双图</a></div></div></nav>')
    s = rep_block(s, "<!-- @nav:start -->", "<!-- @nav:end -->", nav)
    s = _apply_ea_common(s)
    blob = json.dumps(base, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    foot = m.get("foot") or ""
    return (s.replace("__TITLE__", title).replace("__H1__", title)
             .replace("__LEAD__", lead).replace("__CHIPS__", chips_html)
             .replace("__FOOT__", foot).replace("__DATA__", blob).replace("__D3__", d3))


if __name__ == "__main__":
    build_lp()
    build_ea()
