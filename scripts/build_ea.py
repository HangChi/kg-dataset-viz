#!/usr/bin/env python3
"""把 out/EA_<LANG>/base.json 与 d3 内嵌进 ea_template.html -> ea-dbp15k-<lang>.html"""
import json, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "out")

LANG_NAMES = {"zh": "中文", "ja": "日文", "fr": "法文"}
SLUGS = {"zh": "ea-dbp15k-zh-en", "ja": "ea-dbp15k-ja-en", "fr": "ea-dbp15k-fr-en"}

def build(lang):
    key = "EA_" + lang.upper() + "_EN"
    base = json.load(open(os.path.join(OUT, key, "base.json"), encoding="utf-8"))
    m = base["meta"]
    tpl = open(os.path.join(ROOT, "scripts", "ea_template.html"), encoding="utf-8").read()
    d3 = open(os.path.join(ROOT, "vendor", "d3.min.js"), encoding="utf-8").read()

    h1 = f"DBP15K（{m['lang']}）实体对齐数据集可视化"
    lead = (f"两张图、{m['align_total']:,} 组对齐对：左侧是{m['left']}（{m['entities'][0]:,} 个实体），右侧是{m['right']}（{m['entities'][1]:,} 个实体）。"
            f"先看两张图各自的规模、关系画像与度分布，再看对齐对的名称相似度（name bias），最后在双图视图里逐条查看对齐链接、属性与邻居。")
    chips = [
        f"<b>DBP15K</b> · {m['lang']}",
        "Sun et al., 2017 / 2018",
        f"左 {m['entities'][0]:,} · 右 {m['entities'][1]:,} 实体",
        f"{m['align_total']:,} 对齐对（{m['pair_splits']['train']:,} / {m['pair_splits']['valid']:,} / {m['pair_splits']['test']:,}）",
        "实体对齐 · Entity Alignment",
    ]
    chips_html = "\n".join(f'    <span class="chip">{c}</span>' for c in chips)
    foot = (
        f"  <div><b>数据</b>：DBP15K（{m['lang']}，Sun et al., 2017 / 2018；取自 HuggingFace matchbench 镜像）· 左图 = {m['left']}，右图 = {m['right']} · "
        f"对齐划分为 train {m['pair_splits']['train']:,} / valid {m['pair_splits']['valid']:,} / test {m['pair_splits']['test']:,} · "
        f"关系三元组共 {m['rel_triples'][0] + m['rel_triples'][1]:,} 条（{m['rel_triples'][0]:,} + {m['rel_triples'][1]:,}），"
        f"属性三元组共 {m['attr_triples'][0] + m['attr_triples'][1]:,} 条，只在节点详情里展示。</div>\n"
        f"  <div><b>计算</b>：名称相似度 = 源实体转写名（translated_name.json）与目标英文名的小写词元集合 Jaccard（先做 Unicode 去重音、按 [a-z0-9]+ 切词）；"
        f"度 = 关系三元组的无向度；本页不做单图嵌入投影——实体对齐的核心是跨图链接与双图结构，而不是单图节点的二维投影。</div>\n"
        f"  <div><b>说明</b>：双图子图从种子对齐实体出发各取 2 跳邻域，并补齐落在其中的对齐伙伴，不是随机采样；同名/跨语言命名差异导致的 name bias 请结合 02 节的直方图理解。</div>"
    )
    data = json.dumps(base, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    html = (tpl.replace("__TITLE__", h1 + " · 实体对齐")
               .replace("__H1__", h1).replace("__LEAD__", lead).replace("__CHIPS__", chips_html)
               .replace("__FOOT__", foot).replace("__DATA__", data).replace("__D3__", d3))
    target = os.path.join(ROOT, SLUGS[lang] + ".html")
    open(target, "w", encoding="utf-8").write(html)
    print("wrote", target, round(os.path.getsize(target) / 1024), "KB")

if __name__ == "__main__":
    for l in (sys.argv[1:] or ["zh", "ja", "fr"]):
        build(l)
