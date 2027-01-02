#!/usr/bin/env python3
"""从 scripts/template_gen.html 与 scripts/ea_template.html 派生上传 demo 的结果页：

  upload_demo/web/lp.html   <- template_gen.html（fetch 结果；TransE 区改为结构投影）
  upload_demo/web/ea.html   <- ea_template.html（fetch 结果；文案改为通用版）

改了模板后重新运行本脚本即可同步。
"""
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
}
"""


def rep_block(s, start_marker, end_marker, new):
    a = s.index(start_marker)
    b = s.index(end_marker, a) + len(end_marker)
    return s[:a] + new + s[b:]


UPLOAD_NAV_LP = """<nav class="topnav" aria-label="页面导航">
  <div class="topnav-in">
    <a class="nav-back" href="/">← 上传另一个数据集</a>
    <div class="nav-links">
      <a href="#sec-overview">01 总览</a>
      <a href="#sec-structure">02 结构</a>
      <a href="#sec-graph">03 图谱</a>
      <a href="#sec-embed">04 投影</a>
    </div>
  </div>
</nav>"""

UPLOAD_NAV_EA = """<nav class="topnav" aria-label="页面导航">
  <div class="topnav-in">
    <a class="nav-back" href="/">← 上传另一个数据集</a>
    <div class="nav-links">
      <a href="#sec-overview">01 总览</a>
      <a href="#sec-structure">02 特征</a>
      <a href="#sec-graph">03 双图</a>
    </div>
  </div>
</nav>"""


def build_lp():
    s = open(os.path.join(SRC, "template_gen.html"), encoding="utf-8").read()
    s = rep_block(s, "<!-- @nav:start -->", "<!-- @nav:end -->", UPLOAD_NAV_LP)
    s = rep(s, "<title>__TITLE__</title>", "<title>上传数据集 · 知识图谱数据集可视化</title>")
    s = rep(s, HEADER_OLD, HEADER_NEW)
    s = rep(s, '<div class="eyebrow">Knowledge Graph Dataset Explorer</div>',
            '<div class="eyebrow">Upload Dataset Explorer · 本地上传</div>')

    # 04 区整段替换为结构投影
    a = s.index("<!-- 04 嵌入 -->")
    b = s.index("<footer>", a)
    new_sec = """<!-- 04 结构投影 -->
<section class="sec" id="sec-embed">
  <div class="sec-head"><span class="sec-no">04</span><h2>结构投影 · Louvain 社区 × 连接模式</h2><span class="sec-sub">Projection</span></div>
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
</section>

"""
    s = s[:a] + new_sec + s[b:]

    # footer
    fa = s.index("<footer>")
    fb = s.index("</footer>", fa) + len("</footer>")
    new_foot = """<footer>
  <div id="foot-data"></div>
  <div><b>计算</b>：统计、Louvain 社区与结构投影（基于前 24 种关系画像与度数特征做 PCA）均由本机 Python 服务完成；全部渲染使用 d3 v7.9.2，离线可用。</div>
  <div><b>说明</b>：子图是为可读性做过筛选的 2 跳邻域，并非全图的随机采样；全图统计以 01 / 02 节为准。本页是一次性分析结果，重新分析请回到上传页。</div>
</footer>"""
    s = s[:fa] + new_foot + s[fb:]

    # 去掉内嵌 DATA，d3 改由本地服务提供
    s = rep(s, "<script>const DATA = __DATA__;</script>\n", "")
    s = rep(s, "<script>__D3__</script>", '<script src="/d3.min.js"></script>')
    s = rep(s, '(function(){\n"use strict";\nconst B = DATA.base, S = DATA.scatter, M = DATA.metrics;',
            FETCH_OPEN + 'const B = __res.base, S = __res.scatter;')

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

    open(os.path.join(WEB, "lp.html"), "w", encoding="utf-8").write(s)
    print("wrote", os.path.join(WEB, "lp.html"), len(s) // 1024, "KB")


def build_ea():
    s = open(os.path.join(SRC, "ea_template.html"), encoding="utf-8").read()
    s = rep_block(s, "<!-- @nav:start -->", "<!-- @nav:end -->", UPLOAD_NAV_EA)
    s = rep(s, "<title>__TITLE__</title>", "<title>上传数据集 · 实体对齐数据集可视化</title>")
    s = rep(s, HEADER_OLD, HEADER_NEW)
    s = rep(s, '<div class="eyebrow">Entity Alignment Dataset Explorer</div>',
            '<div class="eyebrow">Entity Alignment · Upload Explorer</div>')
    s = rep(s, "<footer>\n  __FOOT__\n</footer>", '<footer id="doc-foot"></footer>')
    s = rep(s, "<script>const DATA = __DATA__;</script>\n", "")
    s = rep(s, "<script>__D3__</script>", '<script src="/d3.min.js"></script>')
    s = rep(s, '(function(){\n"use strict";\nconst B = DATA;', FETCH_OPEN + "const B = __res.base;")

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
    cb = s.index("  // ---- 对齐对度数散点 ----", ca)
    s = s[:ca] + "  el('sim-cap').innerHTML = B.name_sim.cap || '';\n  el('ex-sub').textContent = B.meta.ex_sub || '按度数挑选的对齐对';\n\n" + s[cb:]

    # 样例卡片副标题
    s = rep(s, '<span class="s">取自 test_links · 按度数选</span>', '<span class="s" id="ex-sub">按度数挑选的对齐对</span>')
    s = rep(s, '<span class="j">J ${r.j.toFixed(2)}</span>', '<span class="j">${B.name_sim.available ? \'J \' + r.j.toFixed(2) : \'—\'}</span>')

    open(os.path.join(WEB, "ea.html"), "w", encoding="utf-8").write(s)
    print("wrote", os.path.join(WEB, "ea.html"), len(s) // 1024, "KB")


if __name__ == "__main__":
    build_lp()
    build_ea()
