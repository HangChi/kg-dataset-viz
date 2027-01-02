#!/usr/bin/env python3
"""把 out/<KEY> 的三个 JSON 与 d3 内嵌进通用模板 -> <slug>.html"""
import json, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "out")

PAGES = {
    "FB15k-237": {
        "slug": "fb15k237-kg-viz",
        "title": "FB15k-237 知识图谱数据集可视化", "h1": "FB15k-237",
        "lead": "Freebase 去泄漏链路预测基准（310,116 条三元组、237 种关系），包含全图统计与泄漏诊断、诺兰 150 节点子图、关系 Schema 图与 TransE 投影。",
        "chips": ["<b>FB15k-237</b> · Freebase", "Toutanova & Chen, 2015", "237 种关系 · 去逆向泄漏", "TransE dim=100 · 120 epochs"],
    },
    "FB15k": {
        "slug": "fb15k-kg-viz",
        "title": "FB15k 知识图谱数据集可视化", "h1": "FB15k",
        "lead": "TransE 原论文 Freebase 基准（592,213 条三元组、1,345 种关系），保留成对逆向关系，可与 FB15k-237 对照观察数据泄漏。",
        "chips": ["<b>FB15k</b> · Freebase", "Bordes et al., 2013", "1,345 种关系 · 含逆向边", "TransE dim=100 · 80 epochs"],
    },
    "WN18RR": {
        "slug": "wn18rr-kg-viz",
        "title": "WN18RR 知识图谱数据集可视化", "h1": "WN18RR",
        "lead": "WordNet 3.0 去泄漏词义网络（93,003 条三元组、40,943 个同义词集、11 种语义关系），以上下位、部分-整体及派生关系为主。",
        "chips": ["<b>WN18RR</b> · WordNet 3.0", "Dettmers et al., 2018", "11 种关系 · 去逆向边", "TransE dim=100 · 120 epochs"],
    },
    "WN18": {
        "slug": "wn18-kg-viz",
        "title": "WN18 知识图谱数据集可视化", "h1": "WN18",
        "lead": "WordNet 3.0 原始链路预测基准（151,442 条三元组、18 种正反成对关系），用于对照观察逆向关系泄漏。",
        "chips": ["<b>WN18</b> · WordNet 3.0", "Bordes et al., 2014", "18 种关系 · 正反成对", "TransE dim=100 · 120 epochs"],
    },
    "YAGO3-10": {
        "slug": "yago310-kg-viz",
        "title": "YAGO3-10 知识图谱数据集可视化", "h1": "YAGO3-10",
        "lead": "YAGO 事实型知识库子集（1,089,040 条三元组、123,183 个实体、37 种关系），关系分布高度集中在人物/机构/地点属性。",
        "chips": ["<b>YAGO3-10</b> · YAGO", "Mahdisoltani et al., 2015", "37 种关系", "TransE dim=100 · 100 epochs"],
    },
}

def build(key):
    cfg = PAGES[key]
    d = os.path.join(OUT, key)
    tpl = open(os.path.join(ROOT, "scripts", "template_gen.html"), encoding="utf-8").read()
    d3 = open(os.path.join(ROOT, "vendor", "d3.min.js"), encoding="utf-8").read()
    data = {
        "base": json.load(open(os.path.join(d, "base.json"), encoding="utf-8")),
        "scatter": json.load(open(os.path.join(d, "scatter.json"), encoding="utf-8")),
        "metrics": json.load(open(os.path.join(d, "transe_metrics.json"), encoding="utf-8")),
    }
    blob = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    chips = "\n".join(f'    <span class="chip">{c}</span>' for c in cfg["chips"])
    html = (tpl.replace("__TITLE__", cfg["title"]).replace("__H1__", cfg["h1"])
               .replace("__LEAD__", cfg["lead"]).replace("__CHIPS__", chips)
               .replace("__DATA__", blob).replace("__D3__", d3))
    target = os.path.join(ROOT, cfg["slug"] + ".html")
    open(target, "w", encoding="utf-8").write(html)
    print("wrote", target, round(os.path.getsize(target) / 1024), "KB")

if __name__ == "__main__":
    for k in (sys.argv[1:] or PAGES.keys()):
        build(k)
