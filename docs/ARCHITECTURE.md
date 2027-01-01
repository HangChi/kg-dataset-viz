# 架构与实现说明

本文档面向改代码的人：仓库由哪几部分组成、数据怎么流动、每个脚本/模块做什么、有哪些关键口径与阈值。使用方式见 [`USAGE.md`](USAGE.md)，数据集明细见 [`datasets.md`](datasets.md)。

## 1. 总体数据流

```
data/<原始文件>                               （data/ 不入库，需自行准备）
      │  scripts/prepare_data.py
      ▼
data/<DS>/{train,valid,test}.txt + names.json (+ defs.json)
      │  scripts/pipeline.py <KEY>                 ┌── scripts/datasets.py（配置与文案）
      ▼
out/<KEY>/{base,scatter,transe_metrics}.json + emb.npz
      │  scripts/build_ds.py + scripts/template_gen.html + vendor/d3.min.js
      ▼
<slug>-kg-viz.html                              （5 个离线链路预测页面）

data/DBP15K_<LANG>_EN/{src,tgt,pairs}/
      │  scripts/ea_pipeline.py <zh|ja|fr>
      ▼
out/EA_<LANG>_EN/base.json
      │  scripts/build_ea.py + scripts/ea_template.html + vendor/d3.min.js
      ▼
ea-dbp15k-<lang>-en.html                        （3 个离线实体对齐页面）

out/*/base.json（只读 meta 字段）
      │  scripts/build_index.py
      ▼
index.html

浏览器（拖拽 / 选文件 / zip）
      │  POST /api/inspect  →  upload_demo/analyzer.py: inspect_files
      │  POST /api/analyze  →  upload_demo/analyzer.py: analyze
      ▼
upload_demo/server.py 内存（最多 8 份结果）
      │  GET /api/result/<id>
      ▼
upload_demo/web/lp.html | ea.html（fetch 结果渲染；由 build_views.py 从 scripts/ 模板派生）
```

## 2. 目录与模块职责

### 2.1 `scripts/`（离线页面流水线）

| 文件 | 职责 | 输入 → 输出 |
|---|---|---|
| `prepare_data.py` | 把 `data/` 下各来源的原始文件整理成统一格式；WN 系用 NLTK WordNet 按 synset offset 还原名称（按关系词性投票消歧） | 原始 CSV / txt → `data/<DS>/{train,valid,test}.txt`、`names.json`、`defs.json` |
| `datasets.py` | 5 个链路预测数据集的配置：目录、论文、关系中文注释（`FB15K_GLOSS` / `WN_GLOSS` / `YAGO_GLOSS`）、子图种子、epochs、以及给页面用的图注文案 | 配置常量，被 `pipeline.py`、`build_ds.py`、`build_index.py` 引用 |
| `pipeline.py <KEY>` | 通用链路预测流水线：解析 → 统计与质量检查 → 2 跳子图 + Louvain → NumPy TransE 训练与过滤评测 → 全图 Louvain → t-SNE 采样投影 | `data/<KEY>/*` → `out/<KEY>/{base,scatter,transe_metrics}.json`、`emb.npz` |
| `template_gen.html` | 链路预测页面模板：`__TITLE__`、`__H1__`、`__LEAD__`、`__CHIPS__`、`__DATA__`、`__D3__` 占位符；内联 CSS 与渲染 JS | 模板 |
| `build_ds.py [KEY…]` | 读 `out/<KEY>/*.json` 与 d3，注入模板生成页面（`PAGES` 字典里含 FB15k / WN18RR / WN18 / YAGO3-10） | → `<slug>-kg-viz.html` |
| `ea_pipeline.py <zh\|ja\|fr>` | 实体对齐流水线：解析 `ent_ids` / `rel_ids` / `triples` / `att_triples` / `train,valid,test_links` / `translated_name.json`；统计两侧规模、度分布、关系频次、名称相似度、度数散点、样例对；构建双图对齐子图（种子对 + 两侧 2 跳 + 对齐补全） | `data/DBP15K_<LANG>_EN/` → `out/EA_<LANG>_EN/base.json` |
| `ea_template.html` | 实体对齐页面模板（占位符同上 + `__FOOT__`） | 模板 |
| `build_ea.py` | 读 `out/EA_*/base.json` 生成 3 个实体对齐页面 | → `ea-dbp15k-{zh,ja,fr}-en.html` |
| `build_index.py` | 汇总 `out/*/base.json` 的规模数字，生成按任务分区的索引页 | → `index.html` |
| `analyze.py` / `embed.py` / `build.py` / `template.html` | **初版** FB15k-237 单页的三段式脚本：`analyze.py` 产出 `out/base.json`，`embed.py` 产出 `out/emb.npz` / `scatter.json` / `transe_metrics.json`，`build.py` 拼出 `fb15k237-kg-viz.html`。保留作对照，`fb15k237-kg-viz.html` 由它们生成 | `data/FB15k-237` → `fb15k237-kg-viz.html` |
| `shot.js` / `interact.js` / `hover.js` | Playwright 截图与交互冒烟（初版脚本面向 FB15k-237 页面；`shot.js <file>` 可截任意页面） | 输出到 `out/shots/` |

### 2.2 `upload_demo/`

| 文件 | 职责 |
|---|---|
| `server.py` | 标准库 `ThreadingHTTPServer`。`GET /`、`/lp.html`、`/ea.html`、`/d3.min.js`（来自 `vendor/`）、`/api/result/<id>`；`POST /api/inspect`、`/api/analyze`、`/api/example`。请求体是 JSON（文件以文本或 zip 的 base64 传输，不依赖 multipart）。结果存在内存 dict（最多 8 个，FIFO 淘汰） |
| `analyzer.py` | 核心：① `expand_files` 解开 zip（跳过目录、`__MACOSX`、非文本）；② `detect_layout` 探测分隔符（tab / 逗号 / 分号 / 竖线 / 空白，要求 ≥80% 行同列数）与表头（≥2 个已知列名且无纯数字）；③ `inspect_files` 分类每个文件的 kind（triple / pairs / ent_ids / rel_ids / names / trans / attr / json）、侧向（1/2）、划分（train/valid/test），据此判定任务并给出 `role`、`role_lp`、`role_ea`；④ `analyze_lp` / `analyze_ea` 产出与离线模板兼容的 JSON |
| `build_views.py` | 从 `scripts/template_gen.html` → `web/lp.html`、`scripts/ea_template.html` → `web/ea.html` 做定点替换（见 §5）；所有替换都有断言，模板改动导致替换失败会直接报错 |
| `web/index.html` | 上传向导单页（文件读取、base64、inspect、角色表、预览、任务切换、示例按钮） |
| `web/lp.html`、`web/ea.html` | 由 `build_views.py` 生成的结果页，**不要手改**，改模板后重跑脚本 |
| `test_demo.js` | 端到端冒烟：两个示例 + 自定义 CSV（带表头）+ kg1/kg2/pairs；校验 console 无错误、无外部请求；截图写到 `out/shots/upload_demo/` |

### 2.3 其他

- `vendor/d3.min.js`：d3 v7.9.2（BSD-3-Clause），构建时内嵌进离线页面，或由上传 demo 服务在 `/d3.min.js` 提供。
- `data/`：原始与整理后的数据，`.gitignore` 排除（1GB+）。
- `out/`：流水线中间产物、日志、截图与 demo 样例，`.gitignore` 排除（可重建）。

## 3. 核心数据模型

### 3.1 链路预测 `base.json`（`pipeline.py` → 页面 JS 的 `DATA.base`）

```
meta        dataset / paper / family / source / entities / relations
            triples{train,valid,test} / avg_degree / median_degree / max_degree / max_degree_ent
            ent_note / rel_note / rel_cap / deg_cap / ent_cap / scatter_desc / foot
splits      [{name:"Train", n, c:"var(--s1)"}, …]
relations   top[{rel, short, gloss, train, all}] / cardinality[{type, rels}] / max_rel / min_rel_n
degree      ccdf[{k, p}]
top_entities[{name, mid, deg}]
components  {count, largest, largest_pct, sizes}
checks      items[{cls:""|"warn", html}] / dup_cross_split / self_loops / deg1_entities /
            test_unseen_entities / test_unseen_triples / test_unseen_relations
graph       nodes[{id, n, t:类型, c:社区, d:子图度, g:全图度, r:半径, lbl, def?}]
            links[{s, t, r:短名, rt, full}] / seed / seed_name / desc / types / n_comms / comm_sizes
```

`scatter.json`：`points[{x,y,c,d,n,m}]`、`comms[{id,name,size}]`、`perplexity`、`dim`、`topn`、`per`、`rest`。
`transe_metrics.json`：`metrics{MRR,Hits@1,Hits@3,Hits@10,n}`、`dim`、`epochs`、`margin`、`neg`。

上传 demo 的 LP 结果复用同一模型，只把 `scatter` 换成结构投影点（`dim: "hub-PCA"`，`per`、`rest`、`topn`、`note`），且 `meta` 里没有 TransE 文案。

### 3.2 实体对齐 `base.json`（`ea_pipeline.py` / `analyze_ea` → `DATA.base`）

```
meta        task / dataset / lang / left / right / entities[2] / relations[2] / rel_triples[2] /
            attr_triples[2] / pair_splits{train,valid,test} / align_total / align_cov[2] /
            entities_with_attrs[2] / avg_degree[2] / median_degree[2] / max_degree[2] / seed / paper
degree      left[{k,p}] / right[{k,p}]
top_rels    left[{rel, gloss, n}] / right[...]
name_sim    hist[10] / stats{n, median, exact, ge50}
deg_scatter [{x, y, a, b}]
examples    [{a, b, da, db, j}]
graph       nodes[{id:"A<eid>", eid, n, s:"A"|"B", d, g, r, lbl, attrs[], desc, alt?, al?}]
            links[{s, t, r, full}] / align[{a, b, main, split}] / desc / seedA / seedB / n_align_total
```

上传 demo 的 EA 结果额外带 `meta.title / lead / chips / foot / pair_cap / deg_cap / ex_sub`，以及 `name_sim.available / cap / note`（名称不可读时页面改为提示文案）。`web/ea.html` 中左侧依据 `DATA.base.meta` 渲染标题与导语。

## 4. 关键算法与口径

### 4.1 链路预测

- **统计**：实体/关系/度数/频次/质量检查基于 `train+valid+test`；关系基数（`1-1` 判定阈值 1.5，与 `pipeline.py` 一致）基于 `train`。
- **MST 连通分量**：并查集（`_union_find_components`），大图避免整图 `networkx` 构图。
- **子图**（`build_sub`，最多 62 个实体）：
  - 种子：`4 ≤ 度 ≤ HUB_CAP`（`HUB_CAP = max(80, P99.5)`）的实体里，按 `关系种类数 × ln(度)` 排序试 28 个候选（大图 12 个），取「实体数 ≥ 28 且 边/点 ≤ 5」中密度最接近 1.8 的；选完后跳数记 `0/1/2`。
  - 1 跳：按关系类型各取度数最高 4 个，合计上限 16；2 跳：按「被多少个已选节点连到」排序补满；跳过 `度 > HUB_CAP` 的巨型枢纽；同一对实体间多条边合并成一条。
  - 社区：子图上的 `networkx.algorithms.community.louvain_communities(seed=3)`。
- **TransE**（`pipeline.py`；初版 `embed.py` 同类）：
  - L2 距离、`margin=1.0`、`dim=100`、batch 4096、Adagrad 式累积平方梯度（`eps=1e-8`）；每步对每个三元组均匀采样 1 个负样本、50% 替换头、50% 替换尾；头替换端步长符号为 `+LR*b`、尾替换端为 `-LR*b`，关系梯度为 `a-b`；每轮结束将实体向量 L2 归一化。
  - 评测：valid 抽样 1,000 条查询，过滤设置（把已知真值从候选集排除）计算 MRR / Hits@1/3/10；结果只是流程验证，**不是 SOTA**。
  - 轮数：FB15k 80、FB15k-237 / WN18RR / WN18 120、YAGO3-10 100。
- **全图 Louvain + t-SNE**：`networkx` Louvain（`seed=42`）取前 8 个社区；每社区取 140（度数最高一半 + 随机一半），其余社区随机补 80 → `sklearn.manifold.TSNE(perplexity=30, max_iter=750)` → 归一化到 [0,1]；社区名取社区内度数最高 2 个实体拼接。
- **上传 demo 的结构投影**：全图 Louvain 社区（>45 万训练边时限制在度数最高的 3 万实体上，`note` 字段提示）；样本 = 8 个社区各 90（top45 + 随机 45）+ 其余 60；特征 = 前 24 种关系的边占比（按度数归一）+ `log1p(度)` + 关系多样性 + `log1p(邻居平均度)`；逐列标准化后 SVD 取前 2 维，按 2%–98% 分位裁剪归一化到 [0,1]。不训练嵌入模型。

### 4.2 实体对齐

- **种子对**：在 `6 ≤ min(两侧度) ≤ 80` 的对齐对里取 `min(度)` 最大、度之和最小的那对（都相同时退回 `min(度)` 最大）。
- **两侧子图**：每侧最多 18 个实体（`MAX_SIDE`），`hub_cap=300`，1 跳按关系各取 3、上限 10；2 跳补满；然后做 2 轮「对齐补全」——把已选节点的对齐伙伴补进对侧（上限 `CAP_SIDE=22`）。
- **对齐链接**：落在两侧子图内且 `a2b` 映射成立的对齐对；`main` 标记种子对，`split` 按 `train/valid/test_links` 归属（未划分的记为 `train`）。
- **名称相似度**：左侧名 = `translated_name.json`（有则用）否则 `ent_ids` 的 URI 尾段；右侧名 = 英文 `ent_ids` 尾段或实体 id；NFKD 去重音 → 小写 → `[a-z0-9]+` 词元集合的 Jaccard。统计：`exact`（≥0.999）、`ge50`（≥0.5）、`median` 与 10 段直方图。若两侧名多为纯数字（无法读名）则上传页 `available=false` 只显示提示。

## 5. 模板与派生页（`upload_demo/build_views.py`）

离线页面与上传结果页共用同一套视觉与图表代码，派生脚本对原模板做以下定点替换（每处 `assert` 唯一命中）：

**`lp.html` ← `template_gen.html`**

1. `<title>` / `h1` / `lead` / `chips` 改为 id 占位，由 `meta.title / lead / chips` 在运行时填充，并追加「← 上传另一个数据集」链接；
2. `__DATA__` 内嵌脚本移除，d3 改为 `<script src="/d3.min.js"></script>`；开头改成从 `/api/result/<id>` fetch，取 `B = res.base`、`S = res.scatter`；
3. 第 04 节整体换为「结构投影 · Louvain 社区 × 连接模式」，删去 TransE 指标区块，保留散点交互代码，页脚改为通用说明；
4. 划分条过滤 `n=0` 的段；散点图说明追加 `S.note`，并把 t-SNE 的措辞改为 PCA。

**`ea.html` ← `ea_template.html`**

1. 同样的标题/导语/chips 占位与 fetch 包装（`B = res.base`）；
2. `st-tric` 仅在属性三元组非 0 时显示「另有属性三元组」；对齐对说明改用服务端 `meta.pair_cap`；
3. 度分布说明改用 `meta.deg_cap`；名称相似度卡片的副标题、坐标轴与说明改为通用文案，不可用时显示 `name_sim.note`；
4. 样例卡片副标题用 `meta.ex_sub`，`j` 不可用时显示 `—`。

**注意**：上传结果页的 HTML 含模板全部 CSS 与 JS（约 41KB），只依赖 `vendor/d3.min.js`、`/api/result/<id>` 与 `/lp.html`、`/ea.html` 路由。改了 `scripts/template_*.html` 后务必重跑 `python3 upload_demo/build_views.py`。

## 6. 上传 demo 的服务端要点

- 请求与相应都是 JSON：分析两次（inspect 拿预览与角色，analyze 带 `mapping` 重传文件内容），不引入 multipart；
- `expand_files` 负责 zip 解压（`zipfile`，跳过 `__MACOSX`、`._*`、`.DS_Store`、目录与空文件）；总文本上限 120MB，单文件由前端限制 60MB，最多 60 个文件；
- `_specs_from_request` 用 `(files, mapping)` 重建带角色/分隔符/表头/列序的 spec；角色最终取值 `mapping[name]`，否则用自动猜测；
- `analyze()` 返回：LP → `{task:"lp", base, scatter}`；EA → `{task:"ea", base}`；错误以 `AnalyzeError` → HTTP 400 JSON `{error}`；
- `server.py` 结果缓存 `RESULTS`（`MAX_RESULTS=8`，FIFO），`/api/result/<id>` 过期返回 404；
- 内置示例 `analyzer.example_payload("fb15k237" | "dbp15k_zh")` 直接从 `data/` 取文件并带角色，免上传跑通两条链路。

## 7. 验证方式

| 层面 | 方法 |
|---|---|
| 离线页面 | `NODE_PATH=<node_modules> node scripts/shot.js <file>`：截图 + 收集 console 错误（Chromium 来自 Playwright 缓存） |
| 上传 demo | `python3 upload_demo/server.py` 后 `NODE_PATH=<node_modules> node upload_demo/test_demo.js`：示例 LP/EA + 自定义上传，断言 `console issues: none` 与 `external requests: 0` |
| 单模块 | `python3 upload_demo/analyzer.py fb15k237` 或 `downloaded 的 data` 直接跑一遍打印统计摘要；`python3 -c "import ast; ast.parse(...)"` 语法检查 |

## 8. 规模与耗时参考（本机）

| 操作 | 数据 | 耗时 |
|---|---|---|
| `pipeline.py FB15k-237` 全流程（含 120 epochs TransE + t-SNE） | 14.5k 实体 / 31 万三元组 | 约 2–5 分钟（TransE 为 NumPy 实现） |
| `ea_pipeline.py zh` | 1.9 万实体 / 16 万三元组 / 1.5 万对齐对 | 约 1 秒 |
| 上传 demo `analyze`：FB15k-237 示例（全量统计 + 子图 + Louvain + 结构投影） | 同上 | 约 2.5–3 秒 |
| 上传 demo `analyze`：DBP15K ZH 示例 | 同上 | 约 0.6 秒 |

> 备注：`data/` 不随仓库分发；没有 `data/` 时上传 demo 的示例按钮不可用（其余上传功能仍正常），离线页面仍可直接打开。
