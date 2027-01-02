#!/usr/bin/env python3
"""生成数据集索引页 index.html：按「链路预测 / 实体对齐」两类任务分组"""
import json, os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "out")

LP_ITEMS = [
    ("FB15k-237", "fb15k237-kg-viz.html", "FB15k-237", "Freebase · 去泄漏版", "关系去掉逆向边后的 Freebase 基准，最常用的链路预测入门数据集。"),
    ("FB15k", "fb15k-kg-viz.html", "FB15k", "Freebase · 原始版", "TransE 原论文基准，保留成对逆向关系——数据泄漏的经典案例。"),
    ("WN18RR", "wn18rr-kg-viz.html", "WN18RR", "WordNet · 去泄漏版", "词义网络，删掉逆关系与大量正例重复；语义层级关系为主。"),
    ("WN18", "wn18-kg-viz.html", "WN18", "WordNet · 原始版", "词义网络原始基准，18 种关系正反成对，与 WN18RR 可对照看。"),
    ("YAGO3-10", "yago310-kg-viz.html", "YAGO3-10", "YAGO · 事实型", "人物 / 地点 / 组织的大规模事实库，保留至少含 10 种关系的实体。"),
]
EA_LANGS = [
    ("zh", "ZH-EN", "中文 ↔ 英文", "中文 DBpedia 与英文 DBpedia 的对齐子集，最常被引用的语言对。"),
    ("ja", "JA-EN", "日文 ↔ 英文", "日文 DBpedia 与英文 DBpedia，实体名多为片假名/汉字写法。"),
    ("fr", "FR-EN", "法文 ↔ 英文", "法文 DBpedia 与英文 DBpedia，拉丁字母语言，名称字面重合度高。"),
]

def load_lp(d):
    p = os.path.join(OUT, d, "base.json") if d != "out" else os.path.join(OUT, "base.json")
    b = json.load(open(p, encoding="utf-8"))
    m = b["meta"]; t = m["triples"]
    m = dict(m); m["total"] = t["train"] + t["valid"] + t["test"]
    m.setdefault("paper", {"FB15k-237": "Toutanova & Chen, 2015"}.get(m.get("dataset"), ""))
    mt = os.path.join(OUT, d, "transe_metrics.json") if d != "out" else os.path.join(OUT, "transe_metrics.json")
    try:
        mm = json.load(open(mt, encoding="utf-8"))["metrics"]
    except Exception:
        mm = None
    return b, m, mm

def lp_cards():
    cards = []
    for key, slug, d, fam, desc in LP_ITEMS:
        b, m, mm = load_lp(d)
        mrr = f"MRR {mm['MRR']:.3f} · Hits@10 {100*mm['Hits@10']:.1f}%" if mm else ""
        cards.append(f"""
    <a class="card" href="{slug}">
      <div class="top"><span class="fam">{fam}</span><span class="go">打开 →</span></div>
      <h2>{key}</h2>
      <p>{desc}</p>
      <div class="nums">
        <div><b>{m['entities']:,}</b><span>实体</span></div>
        <div><b>{m['relations']:,}</b><span>关系</span></div>
        <div><b>{m['total']:,}</b><span>三元组</span></div>
        <div><b>{m['avg_degree']:.1f}</b><span>平均度</span></div>
      </div>
      <div class="foot"><span>{m['paper']}</span><span>{mrr}</span></div>
    </a>""")
    return "".join(cards)

def ea_cards():
    cards = []
    for lang, code, pairname, desc in EA_LANGS:
        b = json.load(open(os.path.join(OUT, "EA_" + lang.upper() + "_EN", "base.json"), encoding="utf-8"))
        m = b["meta"]
        slug = f"ea-dbp15k-{lang}-en.html"
        tri = m["rel_triples"][0] + m["rel_triples"][1]
        st = b["name_sim"]["stats"]
        cards.append(f"""
    <a class="card ea" href="{slug}">
      <div class="top"><span class="fam">DBP15K · {code} · {pairname}</span><span class="go">打开 →</span></div>
      <h2>DBP15K（{code}）</h2>
      <p>{desc}</p>
      <div class="nums">
        <div><b>{m['entities'][0]:,}</b><span>左图实体</span></div>
        <div><b>{m['entities'][1]:,}</b><span>右图实体</span></div>
        <div><b>{m['align_total']:,}</b><span>对齐对</span></div>
        <div><b>{tri:,}</b><span>关系三元组</span></div>
      </div>
      <div class="foot"><span>{m['paper']}</span><span>名称完全相同 {st['exact']}% · 覆盖 {m['align_cov'][0]}% / {m['align_cov'][1]}%</span></div>
    </a>""")
    return "".join(cards)

html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" type="image/svg+xml" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 48 48' fill='none'%3E%3Crect x='2' y='2' width='44' height='44' rx='12' fill='%23111827'/%3E%3Cpath d='M15.5 12.5V35.5' stroke='%23fff' stroke-width='4' stroke-linecap='round'/%3E%3Cpath d='M17.5 24L32 13' stroke='%2360A5FA' stroke-width='3.8' stroke-linecap='round'/%3E%3Cpath d='M22 20.6L32.5 34.5' stroke='%232DD4BF' stroke-width='3.8' stroke-linecap='round'/%3E%3Ccircle cx='32.5' cy='13' r='5' fill='%233B82F6'/%3E%3Ccircle cx='32.5' cy='34.5' r='5' fill='%2314B8A6'/%3E%3C/svg%3E">
<title>知识图谱公开数据集可视化 · 索引</title>
<style>
:root{{--bg:#f5f6f8;--card:#ffffff;--ink:#111827;--muted:#4b5563;--faint:#6b7280;--line:#e5e7eb;--line-2:#d1d5db;--accent:#2563eb;--lp:#1d4ed8;--ea:#0f766e;--mono:"SF Mono",ui-monospace,Menlo,Consolas,monospace}}
*{{box-sizing:border-box}}
html{{scroll-behavior:smooth}}
body{{margin:0;background:var(--bg);color:var(--ink);font:14.5px/1.65 -apple-system,BlinkMacSystemFont,"Inter","PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif;-webkit-font-smoothing:antialiased}}
.topnav{{position:sticky;top:0;z-index:50;background:rgba(245,246,248,.88);backdrop-filter:saturate(1.2) blur(10px);-webkit-backdrop-filter:saturate(1.2) blur(10px);border-bottom:1px solid var(--line);box-shadow:0 1px 6px rgba(15,23,42,.03)}}
.topnav-in{{max-width:1220px;margin:0 auto;padding:9px 28px;display:flex;align-items:center;gap:8px 10px;flex-wrap:wrap}}
.nav-brand{{font-size:12.5px;font-weight:650;color:var(--ink);display:inline-flex;align-items:center;gap:7px;text-decoration:none;letter-spacing:-.01em}}
.nav-brand i{{width:8px;height:8px;border-radius:50%;background:var(--accent);display:inline-block}}
.nav-sw{{height:31px;font:500 12.5px/1 inherit;padding:0 28px 0 11px;border-radius:8px;border:1px solid var(--line-2);background:#ffffff url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='12' height='12' viewBox='0 0 12 12' fill='none'%3E%3Cpath d='M3 4.5L6 7.5L9 4.5' stroke='%234b5563' stroke-width='1.5' stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E") no-repeat right 9px center / 12px 12px;color:var(--ink);max-width:220px;appearance:none;-webkit-appearance:none;cursor:pointer;box-shadow:0 1px 1px rgba(15,23,42,.04),inset 0 1px 0 rgba(255,255,255,.85);transition:border-color .15s,background-color .15s,box-shadow .15s}}
.nav-sw:hover{{border-color:#9ca3af;background-color:#fff}}
.nav-sw:focus-visible{{outline:none;border-color:var(--accent);box-shadow:0 0 0 3px rgba(37,99,235,.14)}}
.nav-links{{margin-left:auto;display:flex;align-items:center;gap:5px;flex-wrap:wrap}}
.nav-links a{{height:30px;display:inline-flex;align-items:center;font-size:12px;font-weight:500;color:var(--muted);text-decoration:none;padding:0 10px;border-radius:7px;white-space:nowrap;transition:all .15s}}
.nav-links a:hover{{background:#e5e7eb;color:var(--ink)}}
.nav-links a.cur{{background:#111827;color:#ffffff}}
.nav-links a.cmp-pill{{color:#1d4ed8;font-weight:600;border:1px solid #bfdbfe;background:#eff6ff;border-radius:8px;box-shadow:0 1px 1px rgba(15,23,42,.04)}}
.nav-links a.cmp-pill:hover{{background:#dbeafe;border-color:#93c5fd;color:#1e40af}}
.wrap{{max-width:1220px;margin:0 auto;padding:28px 28px 72px}}
h1{{font-size:clamp(24px,3vw,32px);line-height:1.2;letter-spacing:-.02em;margin:0 0 8px}}
.lead{{max-width:800px;color:var(--muted);font-size:14px;margin:0}}
.hero-acts{{display:flex;flex-wrap:wrap;align-items:center;gap:10px;margin-top:16px}}
.cmp-cta{{height:34px;display:inline-flex;align-items:center;gap:7px;text-decoration:none;font-size:13px;font-weight:600;color:#ffffff;background:#111827;padding:0 15px;border-radius:8px;box-shadow:0 1px 2px rgba(15,23,42,.18);transition:background .15s,box-shadow .15s,transform .08s}}
.cmp-cta:hover{{background:#1f2937;box-shadow:0 3px 10px rgba(15,23,42,.22)}}
.cmp-cta:active{{transform:translateY(.5px);box-shadow:none}}
.up-cta{{height:34px;display:none;align-items:center;gap:6px;text-decoration:none;font-size:13px;font-weight:600;color:#1d4ed8;background:#eff6ff;border:1px solid #bfdbfe;padding:0 14px;border-radius:8px;box-shadow:0 1px 1px rgba(15,23,42,.04);transition:background .15s,border-color .15s,box-shadow .15s,transform .08s}}
.up-cta:hover{{background:#dbeafe;border-color:#93c5fd;color:#1e40af;box-shadow:0 2px 6px rgba(37,99,235,.14)}}
.up-cta:active{{transform:translateY(.5px);box-shadow:none}}
.cmp-sub{{font-size:12.5px;color:var(--faint);align-self:center}}

.diff{{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin-top:22px}}
.tbox{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px 20px 14px;border-top:2.5px solid var(--lp);box-shadow:0 1px 2px rgba(15,23,42,.04)}}
.tbox.ea{{border-top-color:var(--ea)}}
.tbox h3{{margin:0 0 6px;font-size:16px;letter-spacing:-.01em}}
.tbox .def{{font-size:13px;color:var(--muted);margin:0 0 8px}}
.tbox table{{width:100%;border-collapse:collapse;font-size:12.5px}}
.tbox td{{padding:4px 0;vertical-align:top;border-top:1px dashed #e5e7eb}}
.tbox td:first-child{{width:72px;color:var(--faint)}}
.tbox td b{{font-weight:600}}

.sec{{margin-top:38px}}
.sec-head{{display:flex;align-items:baseline;gap:10px;border-bottom:1px solid var(--line);padding-bottom:10px;margin-bottom:6px}}
.sec-head h2{{margin:0;font-size:18px;letter-spacing:-.01em}}
.sec-note{{color:var(--muted);font-size:13px;margin:8px 0 4px;max-width:900px}}

.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(330px,1fr));gap:16px;margin-top:16px}}
a.card{{display:block;text-decoration:none;color:inherit;background:var(--card);border:1px solid var(--line);border-radius:14px;padding:18px 20px 14px;box-shadow:0 1px 2px rgba(15,23,42,.04),inset 0 1px 0 rgba(255,255,255,.7);transition:transform .16s,border-color .16s,box-shadow .16s}}
a.card:hover{{transform:translateY(-2px);border-color:#9ca3af;box-shadow:0 10px 26px rgba(15,23,42,.09)}}
a.card:focus-visible{{outline:none;border-color:var(--accent);box-shadow:0 0 0 3px rgba(37,99,235,.16)}}
.top{{display:flex;justify-content:space-between;align-items:center;gap:8px;font-size:11.5px;color:var(--faint)}}
.fam{{letter-spacing:.04em}}
.go{{color:var(--accent);font-weight:600;white-space:nowrap;transition:transform .15s}}
a.card:hover .go{{transform:translateX(2px)}}
h2{{font-size:23px;margin:8px 0 6px;letter-spacing:-.01em}}
p{{margin:0;color:#4b5563;font-size:13px;min-height:44px}}
.nums{{display:grid;grid-template-columns:repeat(4,1fr);gap:6px;margin:14px 0 12px;padding-top:12px;border-top:1px dashed var(--line)}}
.nums b{{display:block;font:600 15px var(--mono);letter-spacing:-.02em}}
.nums span{{font-size:11px;color:var(--faint)}}
.foot{{display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;font-size:11px;color:var(--faint);border-top:1px solid var(--line);padding-top:8px}}
footer{{margin-top:48px;color:var(--faint);font-size:12px;line-height:1.8}}
footer b{{color:var(--muted);font-weight:500}}
@media (max-width:760px){{.diff{{grid-template-columns:1fr}}}}
@media (max-width:560px){{.wrap{{padding:28px 16px 56px}}.topnav-in{{padding:8px 16px}}}}
</style>
</head>
<body>
<nav class="topnav" aria-label="站点导航">
  <div class="topnav-in">
    <a class="nav-brand" href="index.html"><svg width="24" height="24" viewBox="0 0 48 48" fill="none" aria-hidden="true"><rect x="2" y="2" width="44" height="44" rx="12" fill="#111827"/><path d="M15.5 12.5V35.5" stroke="#fff" stroke-width="3.4" stroke-linecap="round"/><path d="M17.5 24L32 13" stroke="#60A5FA" stroke-width="3.2" stroke-linecap="round"/><path d="M22 20.6L32.5 34.5" stroke="#2DD4BF" stroke-width="3.2" stroke-linecap="round"/><circle cx="15.5" cy="12.5" r="3.6" fill="#fff"/><circle cx="15.5" cy="24" r="4.2" fill="#111827" stroke="#fff" stroke-width="2.6"/><circle cx="15.5" cy="35.5" r="3.6" fill="#fff"/><circle cx="32.5" cy="13" r="4.4" fill="#3B82F6"/><circle cx="32.5" cy="34.5" r="4.4" fill="#14B8A6"/></svg>知识图谱可视化</a>
    <select class="nav-sw" aria-label="快速切换内置数据集" onchange="if(this.value)location.href=this.value">
      <option value="">快速切换内置数据集…</option>
      <optgroup label="链路预测（LP · 5 个）">
        <option value="fb15k237-kg-viz.html">FB15k-237</option>
        <option value="fb15k-kg-viz.html">FB15k</option>
        <option value="wn18rr-kg-viz.html">WN18RR</option>
        <option value="wn18-kg-viz.html">WN18</option>
        <option value="yago310-kg-viz.html">YAGO3-10</option>
      </optgroup>
      <optgroup label="实体对齐（EA · 3 个）">
        <option value="ea-dbp15k-zh-en.html">DBP15K（ZH-EN）</option>
        <option value="ea-dbp15k-ja-en.html">DBP15K（JA-EN）</option>
        <option value="ea-dbp15k-fr-en.html">DBP15K（FR-EN）</option>
      </optgroup>
    </select>
    <div class="nav-links">
      <a id="nav-upload" href="/" style="display:none">上传与自定义分析</a>
      <a class="cur" href="index.html">8 个内置数据集</a>
      <a class="cmp-pill" href="compare.html">数据集横向对比</a>
    </div>
  </div>
</nav>
<div class="wrap">
  <h1>知识图谱公开数据集</h1>
  <p class="lead">覆盖<b>链路预测</b>（单图三元组）与<b>实体对齐</b>（双图对齐对）两类基准，包含 8 个公开数据集单页与横向对比视图。</p>
  <div class="hero-acts">
    <a class="cmp-cta" href="compare.html">数据集横向对比 →</a>
    <a class="up-cta" id="up-cta" href="/">上传自定义数据集</a>
    <span class="cmp-sub">CCDF 度分布 · 测试集逆向泄漏 · 关系模式 · 名称偏差与结构同构</span>
  </div>
  <script>if(location.protocol.startsWith('http')){{document.getElementById('up-cta').style.display='inline-flex';var nu=document.getElementById('nav-upload');if(nu)nu.style.display='inline-flex';}}</script>

  <div class="diff">
    <div class="tbox">
      <h3>链路预测（单图补全）</h3>
      <p class="def">在单张图中补全缺失边，预测 (h, r, ?) 或 (?, r, t)。</p>
      <table>
        <tr><td>数据形态</td><td><b>1 个 KG</b>，三元组 (h, r, t)</td></tr>
        <tr><td>划分方式</td><td>按<b>三元组</b>划分 train / valid / test</td></tr>
        <tr><td>评测指标</td><td>过滤设置下的 MRR、Hits@1/3/10</td></tr>
        <tr><td>页面内容</td><td>结构统计 + 交互子图 / Schema 图 + TransE 投影</td></tr>
        <tr><td>代表数据</td><td>FB15k / FB15k-237 / WN18 / WN18RR / YAGO3-10</td></tr>
      </table>
    </div>
    <div class="tbox ea">
      <h3>实体对齐（双图融合）</h3>
      <p class="def">在两张图之间识别指向同一现实对象的实体对。</p>
      <table>
        <tr><td>数据形态</td><td><b>2 个 KG</b>（源图 + 目标图）+ 对齐对 (e<sub>源</sub>, e<sub>目标</sub>)</td></tr>
        <tr><td>划分方式</td><td>按<b>对齐对</b>划分 train / valid / test；其余实体为未标注</td></tr>
        <tr><td>评测指标</td><td>目标图候选集检索 Hits@1 / MRR</td></tr>
        <tr><td>页面内容</td><td>双图对照 + 名称相似度 / 1 跳同构度 + <b>双图对齐视图</b></td></tr>
        <tr><td>代表数据</td><td>DBP15K（ZH/JA/FR-EN）/ DWY100K / FBDB15K / SRPRS</td></tr>
      </table>
    </div>
  </div>

  <div class="sec">
    <div class="sec-head"><h2>链路预测数据集（5 个）</h2></div>
    <p class="sec-note">包含关系频次、双对数度分布、基数分布、测试泄漏诊断、150 节点交互子图、关系 Schema 图与 TransE 二维投影。</p>
    <div class="grid">{lp_cards()}
    </div>
  </div>

  <div class="sec">
    <div class="sec-head ea"><h2>实体对齐数据集（3 个）</h2></div>
    <p class="sec-note">DBP15K 三个语言对：并排展示双图关系频次、度分布 CCDF、名称相似度（name bias）、1 跳结构同构度及 124 节点双图对齐视图。</p>
    <div class="grid">{ea_cards()}
    </div>
  </div>

  <footer>
    <b>共同口径</b>：链路预测页的统计基于 train + valid + test 全量三元组、关系基数基于训练集；实体对齐页的统计基于两图全量文件，名称相似度 = 源实体转写名与目标英文名的小写词元 Jaccard。<br>
    <b>离线可用</b>：全部页面把 d3 v7.9.2 与数据内嵌在单个 HTML 里，双击即可打开，无外部请求。<br>
    <b>注意</b>：两类任务的「数据集」不可混用——不能拿 DBP15K 去训练链路预测，也不能拿 FB15k-237 的对齐划分去评测实体对齐。若要做「先对齐、再补全」，需要先把两个对齐数据集合并成一张图，再按链路预测的方式重新划分。<br>
    <b>数据声明</b>：页面展示的数据集（FB15k-237、FB15k、WN18RR、WN18、YAGO3-10、DBP15K）版权归各自原作者所有，本项目仅供学术研究、教学与学习交流使用，不得用于商业用途；引用与来源见 docs/datasets.md。
  </footer>
</div>
</body>
</html>
"""
open(os.path.join(ROOT, "index.html"), "w", encoding="utf-8").write(html)
print("wrote index.html", round(os.path.getsize(os.path.join(ROOT, "index.html")) / 1024), "KB")
