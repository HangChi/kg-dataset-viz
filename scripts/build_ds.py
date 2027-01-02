#!/usr/bin/env python3
"""把 out/<KEY> 的三个 JSON 与 d3 内嵌进通用模板 -> <slug>.html"""
import json, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "out")

PAGES = {
    "FB15k-237": {
        "slug": "fb15k237-kg-viz",
        "title": "FB15k-237 知识图谱数据集可视化", "h1": "FB15k-237 知识图谱数据集可视化",
        "lead": "把 31 万条三元组拆开看：先看整张图的结构画像（关系频次、度分布、关系基数、数据质量与泄漏诊断），再走进 Christopher Nolan 电影子图，最后用 TransE 嵌入的二维投影检验「结构相似的实体是否真的聚在一起」。",
        "chips": ["<b>FB15k-237</b> · Freebase 子集", "Toutanova & Chen, 2015", "237 种关系 · 已去除逆向泄漏", "TransE dim=100 · 120 epochs"],
    },
    "FB15k": {
        "slug": "fb15k-kg-viz",
        "title": "FB15k 知识图谱数据集可视化", "h1": "FB15k 知识图谱数据集可视化",
        "lead": "TransE 原论文的基准：48.3 万条训练三元组、14,951 个实体、1,345 种 Freebase 关系。它保留了成对的逆向关系——这正是后来 FB15k-237 要去掉的「数据泄漏」来源，把两页并排看会非常直观。",
        "chips": ["<b>FB15k</b> · Freebase 子集", "Bordes et al., 2013", "1,345 种关系 · 未去除逆向关系", "TransE dim=100 · 80 epochs"],
    },
    "WN18RR": {
        "slug": "wn18rr-kg-viz",
        "title": "WN18RR 知识图谱数据集可视化", "h1": "WN18RR 知识图谱数据集可视化",
        "lead": "WordNet 词义网络的「去泄漏」版本：86,835 条训练三元组、40,943 个同义词集、11 种词汇关系。实体是词义而不是单词，边是上下位、部分-整体、派生等语义关系。",
        "chips": ["<b>WN18RR</b> · WordNet 3.0", "Dettmers et al., 2018", "11 种词汇关系 · 已删除逆向边", "TransE dim=100 · 120 epochs"],
    },
    "WN18": {
        "slug": "wn18-kg-viz",
        "title": "WN18 知识图谱数据集可视化", "h1": "WN18 知识图谱数据集可视化",
        "lead": "WordNet 词义网络的原始基准：14.1 万条训练三元组、18 种关系（每条关系正反成对保存）。和 WN18RR 对照着看，能直观看到「逆向关系泄漏」是什么样子。",
        "chips": ["<b>WN18</b> · WordNet 3.0", "Bordes et al., 2014", "18 种关系 · 正反成对", "TransE dim=100 · 120 epochs"],
    },
    "YAGO3-10": {
        "slug": "yago310-kg-viz",
        "title": "YAGO3-10 知识图谱数据集可视化", "h1": "YAGO3-10 知识图谱数据集可视化",
        "lead": "YAGO 的事实型知识库：107.9 万条训练三元组、12.3 万个实体、37 种关系。关系高度集中——效力球队、隶属机构、位于、性别、出生地这几类就占了绝大多数，和 Freebase / WordNet 的形态很不一样。",
        "chips": ["<b>YAGO3-10</b> · YAGO", "Mahdisoltani et al., 2015", "37 种关系 · 实体至少含 10 种关系", "TransE dim=100 · 100 epochs"],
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
    chips = "\n".join(f'    <span class="chip">{c}</span>' for c in cfg["chips"] + ["离线单文件 · 无外部依赖"])
    html = (tpl.replace("__TITLE__", cfg["title"]).replace("__H1__", cfg["h1"])
               .replace("__LEAD__", cfg["lead"]).replace("__CHIPS__", chips)
               .replace("__DATA__", blob).replace("__D3__", d3))
    target = os.path.join(ROOT, cfg["slug"] + ".html")
    open(target, "w", encoding="utf-8").write(html)
    print("wrote", target, round(os.path.getsize(target) / 1024), "KB")

if __name__ == "__main__":
    for k in (sys.argv[1:] or PAGES.keys()):
        build(k)
