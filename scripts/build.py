#!/usr/bin/env python3
"""Step 3: 把数据、d3 内嵌进模板，产出离线单文件 HTML"""
import json, os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "out")
tpl = open(os.path.join(ROOT, "scripts", "template.html"), encoding="utf-8").read()
d3 = open(os.path.join(ROOT, "vendor", "d3.min.js"), encoding="utf-8").read()

data = {
    "base": json.load(open(os.path.join(OUT, "base.json"), encoding="utf-8")),
    "scatter": json.load(open(os.path.join(OUT, "scatter.json"), encoding="utf-8")),
    "metrics": json.load(open(os.path.join(OUT, "transe_metrics.json"), encoding="utf-8")),
}
blob = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")

assert "__DATA__" in tpl and "__D3__" in tpl
html = tpl.replace("__DATA__", blob).replace("__D3__", d3)
target = os.path.join(ROOT, "fb15k237-kg-viz.html")
with open(target, "w", encoding="utf-8") as f:
    f.write(html)
print("wrote", target, round(os.path.getsize(target) / 1024), "KB")
