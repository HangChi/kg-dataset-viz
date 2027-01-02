<p align="left">
  <img src="assets/logo.svg" width="52" height="52" alt="KG Dataset Viz Logo">
</p>

# 知识图谱公开数据集可视化

把 8 个常用的知识图谱公开数据集做成**可交互的离线单文件网页**：5 个链路预测（图谱补全）数据集 + 3 个实体对齐数据集；另附一个可以**上传任意数据集**做可视化的本地小 demo。

直接打开 [`index.html`](index.html) 即可浏览全部页面：顶部先对比「链路预测 vs 实体对齐」两类任务的差别，再分别进入 5 + 3 个数据集。所有离线页面都内嵌了 d3 v7.9.2 与数据，双击即开、无外部请求。

> **数据声明**：本项目仅用于学术研究、教学与学习交流。页面与 Release 附件中的数据集（FB15k-237、FB15k、WN18RR、WN18、YAGO3-10、DBP15K）**版权归各自原作者所有，仅供研究使用，不得用于商业用途**；完整说明见 [`NOTICE.md`](NOTICE.md)。

## 文档导航

| 文档 | 内容 |
|---|---|
| [docs/USAGE.md](docs/USAGE.md) | **使用说明**：离线页面怎么读、交互图怎么操作、上传 demo 的完整步骤、支持的文件格式、常见问题排查 |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | 架构与实现：数据流、模块职责、`base.json` 数据模型、算法与阈值、模板派生机制 |
| [docs/datasets.md](docs/datasets.md) | 8 个数据集的来源、磁盘布局、规模、统计口径与参考指标 |
| [NOTICE.md](NOTICE.md) | **第三方数据声明**：各数据集版权归属、使用限制（仅供研究、禁止商用） |
| [CONTRIBUTING.md](CONTRIBUTING.md) | 贡献指南：环境、修改流程、验证清单、如何新增数据集、提交规范 |
| [CHANGELOG.md](CHANGELOG.md) | 变更记录 |
| [LICENSE](LICENSE) | MIT（代码与文档）；第三方数据集与 d3 遵循各自许可，版权归原作者 |

## 数据集一览

| 任务 | 数据集 | 实体 / 关系 | 三元组（train / valid / test） | 页面 |
|---|---|---|---|---|
| 链路预测 | FB15k-237 | 14,541 / 237 | 272,115 / 17,535 / 20,466 | `fb15k237-kg-viz.html` |
| 链路预测 | FB15k | 14,951 / 1,345 | 483,142 / 50,000 / 59,071 | `fb15k-kg-viz.html` |
| 链路预测 | WN18RR | 40,943 / 11 | 86,835 / 3,034 / 3,134 | `wn18rr-kg-viz.html` |
| 链路预测 | WN18 | 40,943 / 18 | 141,442 / 5,000 / 5,000 | `wn18-kg-viz.html` |
| 链路预测 | YAGO3-10 | 123,183 / 37 | 1,079,040 / 5,000 / 5,000 | `yago310-kg-viz.html` |
| 实体对齐 | DBP15K ZH-EN | 19,388 / 19,572 | 左 70,414 · 右 95,142 · 对齐对 15,000 | `ea-dbp15k-zh-en.html` |
| 实体对齐 | DBP15K JA-EN | 19,814 / 19,780 | 左 77,214 · 右 93,484 · 对齐对 15,000 | `ea-dbp15k-ja-en.html` |
| 实体对齐 | DBP15K FR-EN | 19,661 / 19,993 | 左 105,998 · 右 115,722 · 对齐对 15,000 | `ea-dbp15k-fr-en.html` |

来源、字段、统计口径与参考指标见 [`docs/datasets.md`](docs/datasets.md)。

**两类页面的结构**

- 链路预测：01 数据集总览（规模、划分条）→ 02 结构画像（关系频次、度分布 CCDF、关系基数、质量检查、度数 Top8）→ 03 交互式图谱（d3 力导向子图，可搜索、悬停、切换社区着色）→ 04 TransE 嵌入的 t-SNE 投影（按 Louvain 社区着色，图例可点击）。
- 实体对齐：01 总览（左右两图规模、对齐对划分）→ 02 结构与对齐特征（两侧关系频次、度分布对比、**名称相似度直方图 / name bias**、对齐实体度数散点、样例对）→ 03 双图对齐视图（左蓝右橙、绿色虚线为对齐链接、点击节点看对齐伙伴 / 属性 / 邻居）。

## 目录结构

```
.
├── index.html                   # 总索引：先分区（链路预测 / 实体对齐），再列 8 个数据集
├── fb15k237-kg-viz.html …       # 5 个链路预测页面（离线单文件）
├── ea-dbp15k-*-en.html          # 3 个实体对齐页面（离线单文件）
├── scripts/                     # 数据准备、流水线、模板与构建脚本
│   ├── prepare_data.py          # 把 data/ 下的原始文件整理成统一的 train/valid/test.txt + names.json
│   ├── datasets.py              # 5 个链路预测数据集的元信息 / 关系中文注释 / 子图种子
│   ├── pipeline.py              # 通用链路预测流水线：统计 + 子图 + 简化 TransE + Louvain + t-SNE
│   ├── template_gen.html        # 链路预测页面模板（占位符注入）
│   ├── build_ds.py              # 产出 4 个通用链路预测页面（FB15k / WN18RR / WN18 / YAGO3-10）
│   ├── ea_pipeline.py           # 实体对齐流水线（DBP15K 三个语言对）
│   ├── ea_template.html         # 实体对齐页面模板
│   ├── build_ea.py              # 产出 3 个实体对齐页面
│   ├── build_index.py           # 产出 index.html
│   ├── analyze.py / embed.py / build.py / template.html
│   │                            # 初版 FB15k-237 单页脚本（out/ 根目录 JSON → fb15k237-kg-viz.html）
│   └── shot.js / interact.js / hover.js   # 页面截图与交互冒烟（Playwright）
├── upload_demo/                 # 上传任意数据集的本地 demo
│   ├── server.py                # 本地服务（标准库，默认 127.0.0.1:8765）
│   ├── analyzer.py              # 格式嗅探、解析、链路预测 / 实体对齐统计、结构投影
│   ├── build_views.py           # 从 scripts/ 模板派生 web/lp.html、web/ea.html
│   ├── web/                     # index.html（上传向导）+ lp.html / ea.html（结果页）
│   └── test_demo.js             # 端到端冒烟脚本
├── vendor/d3.min.js             # d3 v7.9.2（构建时内嵌进离线页面）
├── docs/
│   ├── USAGE.md                 # 使用说明（页面操作、上传 demo、FAQ）
│   ├── ARCHITECTURE.md          # 架构、数据模型、算法口径与阈值
│   └── datasets.md              # 数据集来源、字段、统计口径、参考指标
├── README.md / NOTICE.md / CONTRIBUTING.md / CHANGELOG.md / LICENSE
├── requirements.txt
├── data/                        # 原始数据与整理后的数据（.gitignore；可从 Release 附件下载，见下）
└── out/                         # 流水线中间产物与截图（.gitignore，可重新生成）
```

## 快速开始

### 直接看页面

无需任何环境：双击 `index.html`（或单独双击某个 `*-kg-viz.html` / `ea-dbp15k-*.html`）。

### 获取数据集（Release 附件）

`data/` 本机约 1.2GB，不随 git 仓库分发；整理好、可直接喂给流水线的文件已打包放在 [Releases](https://github.com/HangChi/kg-dataset-viz/releases)：

| 附件 | 大小 | 内容 | 解压后 |
|---|---:|---|---:|
| `kg-dataset-viz-data-lp.zip` | 约 37MB | 5 个链路预测数据集的 `train/valid/test.txt` + `names.json`（WordNet 另有 `defs.json`）+ `FB15k_mid2name.txt` | 约 139MB |
| `kg-dataset-viz-data-ea.zip` | 约 136MB | DBP15K 三个语言对的 `src/`、`tgt/`（含 `att_triples_*`、`description*.pkl`、`translated_name.json`）与 `pairs/` | 约 611MB |

```bash
# 在仓库根目录执行，两个包都会解压到 data/ 下
curl -LO https://github.com/HangChi/kg-dataset-viz/releases/download/v0.1.0/kg-dataset-viz-data-lp.zip
curl -LO https://github.com/HangChi/kg-dataset-viz/releases/download/v0.1.0/kg-dataset-viz-data-ea.zip
unzip -q kg-dataset-viz-data-lp.zip -d data/
unzip -q kg-dataset-viz-data-ea.zip -d data/
```

- 只重建一类页面就只装一个包：链路预测页面用 `lp` 包，实体对齐页面用 `ea` 包。
- 校验：在同一目录下载 `SHA256SUMS.txt` 后执行 `shasum -a 256 -c SHA256SUMS.txt`（macOS / Linux 通用；Windows 用 `certutil -hashfile <文件> SHA256` 对照）。
- `lp` 包已是 `scripts/prepare_data.py` 处理后的结果，不需要再跑 `prepare_data.py`；`ea` 包包含 `ea_pipeline.py` 读取的全部文件（属性三元组与描述 pkl 都在），只去掉了流水线未使用的 `rel_triples_whole_*` 与重复的上游 zip。
- 想从上游原始文件重新整理（演示 `prepare_data.py`）请自行获取 `VLyb_*` 等原始文件，来源见 [`docs/datasets.md`](docs/datasets.md)。
- **数据版权归各自原作者所有，Release 附件仅供学术研究与学习交流，不得用于商业用途**；详见 [`NOTICE.md`](NOTICE.md)。

### 重新生成离线页面

```bash
python3 -m pip install -r requirements.txt
python3 -m nltk.downloader wordnet          # 仅 WN18 / WN18RR 需要

# 1) 链路预测
python3 scripts/prepare_data.py             # data/ 原始文件 -> data/<DS>/{train,valid,test}.txt + names.json
python3 scripts/pipeline.py FB15k           # 也支持 WN18RR / WN18 / YAGO3-10 / FB15k-237
python3 scripts/build_ds.py                 # -> fb15k-kg-viz.html 等 4 个页面
# FB15k-237 的单页走初版脚本：
python3 scripts/analyze.py && python3 scripts/embed.py && python3 scripts/build.py

# 2) 实体对齐（需要 data/DBP15K_<LANG>_EN/）
python3 scripts/ea_pipeline.py zh           # zh / ja / fr
python3 scripts/build_ea.py                 # -> ea-dbp15k-{zh,ja,fr}-en.html

# 3) 索引页
python3 scripts/build_index.py              # -> index.html
```

`data/` 的目录约定见 [`docs/datasets.md`](docs/datasets.md#2-磁盘布局data)；没有 `data/` 时脚本无法运行（可从上面的 Release 附件解压获得），但仓库里已提交的离线 HTML 可直接使用。

### 上传自己的数据集

```bash
python3 upload_demo/server.py               # 打开 http://127.0.0.1:8765（PORT=... 可改端口）
```

1. 拖入文件 / 选择文件夹 / 选 zip（单个 ≤ 60MB，最多 60 个），或点「示例」按钮直接看 FB15k-237、DBP15K ZH-EN。
2. 页面会列出每个文件的分隔符、列数、行数、预览与**识别出的角色**（可改下拉）；
3. 确认任务类型（自动 / 手动）后点「开始分析」，跳转到结果页。

支持的文件形态：

| 任务 | 文件 |
|---|---|
| 链路预测 | `train / valid / test.txt`（`h r t`，tab / 逗号 / 空白）；或单个 `triples.txt/.csv`（全部记为 Train）；带表头 `head,relation,tail` 会按表头映射列序 |
| 实体对齐 | DBP15K 风格 `ent_ids_1/2`、`rel_ids_1/2`、`triples_1/2`、`train/valid/test_links`、`translated_name.json`；或简化形式 `kg1.txt` / `kg2.txt` / `pairs.txt` |
| 实体名称（可选） | `names.json`（`{id: 名称}`）或两列文本 `id\t名称` |

- 文件只发给本机服务（127.0.0.1），不出外网；结果只存内存（最多 8 个，重启即清空）。
- 上传 demo **不训练 TransE**，散点是「结构投影」：全图 Louvain 社区 + 前 24 种关系画像 / log 度 / 多样性 / 邻居平均度 → PCA。
- 修改了 `scripts/template_gen.html` 或 `scripts/ea_template.html` 后，需要跑 `python3 upload_demo/build_views.py` 重新派生 `upload_demo/web/lp.html` 与 `ea.html`。
- 端到端测试（需先启动服务）：`NODE_PATH=<含 playwright 的 node_modules> node upload_demo/test_demo.js`，截图输出到 `out/shots/upload_demo/`。

### 页面截图与冒烟

```bash
NODE_PATH=<含 playwright 的 node_modules> node scripts/shot.js fb15k237-kg-viz.html
```

`scripts/shot.js` 用本机缓存的 Playwright chromium-headless-shell 截图并收集 console 错误；`interact.js`、`hover.js` 是初版 FB15k-237 页面的交互冒烟脚本。

## 口径与注意事项

- **两类数据集不能混用**：链路预测按三元组划分、在一张图上补边；实体对齐按对齐对划分、在两张图之间找同一对象。
- 离线页面的统计（度数 / 频次 / 质量检查）基于**全量三元组**，关系基数基于**训练集**；TransE 为 NumPy 从零实现的简化版，指标仅用于验证训练流程，**不代表 SOTA**。
- 子图是为可读性筛选的 2 跳邻域（按关系抽取、避开巨型枢纽、成对正反边合并），不是全图的随机采样。
- 数据源：FB15k / WN18 / YAGO3-10 的文本版取自 HuggingFace `VLyb/*`，WN18RR 与 FB15k-237 取自 dgl 数据镜像，DBP15K 为 Sun et al. 发布的原始包；数据许可与引用信息见 [`docs/datasets.md`](docs/datasets.md#5-文献)。

## 许可证

本仓库的代码、页面模板与文档以 [MIT License](LICENSE) 发布。页面展示、脚本处理及 Release 附件分发的第三方数据集（FB15k-237、FB15k、WN18RR、WN18、YAGO3-10、DBP15K）**版权归各自原作者所有，仅供学术研究与学习交流使用，不得用于商业用途**；商用请自行联系原作者获取授权。第三方库 d3.js 遵循 BSD-3-Clause。完整声明见 [`NOTICE.md`](NOTICE.md)。

