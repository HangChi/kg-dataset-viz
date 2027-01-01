# 变更记录

格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本号遵循 [语义化版本](https://semver.org/lang/zh-CN/)。

## [0.1.0] - 2027-01-02

首个公开版本：8 个知识图谱公开数据集的离线可视化页面 + 本地上传 demo。

### 新增

- **离线页面（链路预测，5 个）**：`fb15k237-kg-viz.html`、`fb15k-kg-viz.html`、`wn18rr-kg-viz.html`、`wn18-kg-viz.html`、`yago310-kg-viz.html`
  - 总览、结构画像（关系频次 / 度分布 CCDF / 关系基数 / 质量检查 / 度数 Top8）、d3 力导向交互子图（Louvain 社区着色、搜索、详情面板）、简化 TransE 嵌入的 t-SNE 投影
- **离线页面（实体对齐，3 个）**：`ea-dbp15k-zh-en.html`、`ea-dbp15k-ja-en.html`、`ea-dbp15k-fr-en.html`
  - 两侧规模对照、对齐对划分、关系频次 / 度分布对比、名称相似度直方图（name bias）、对齐实体度数散点、样例对、左右分栏双图对齐视图
- **索引页**：`index.html`，顶部对比「链路预测 vs 实体对齐」两类任务，下面按 A / B 两区列出 8 个数据集
- **上传 demo**：`upload_demo/`
  - 本地 HTTP 服务（`server.py`，标准库，默认 `127.0.0.1:8765`）
  - 格式嗅探与分析（`analyzer.py`）：支持链路预测 / 实体对齐常见文件布局、CSV 表头、zip 解压
  - 上传向导 `web/index.html` 与结果页 `web/lp.html`、`web/ea.html`（由 `build_views.py` 从模板派生）
  - 结构投影：全图 Louvain 社区 + 关系类型画像 / 度数特征做 PCA（不训练嵌入模型）
  - 端到端冒烟脚本 `test_demo.js`（Playwright）
- **流水线脚本**：`scripts/` 下的数据准备、通用链路预测流水线、实体对齐流水线、模板与构建脚本
- **文档**：`README.md`、`NOTICE.md`、`docs/USAGE.md`、`docs/ARCHITECTURE.md`、`docs/datasets.md`、`CONTRIBUTING.md`、`CHANGELOG.md`、`LICENSE`
- **数据声明**：新增 `NOTICE.md`，并在 `README.md`、`LICENSE`、`docs/datasets.md`、`index.html` 页脚与 Release 说明中注明——数据集版权归各自原作者所有，仅供学术研究使用，不得用于商业用途
- **数据发布包（Release 附件）**：`kg-dataset-viz-data-lp.zip`（约 37MB，5 个链路预测数据集整理后的文件）与 `kg-dataset-viz-data-ea.zip`（约 136MB，DBP15K 三个语言对流水线所需全部文件），附 `SHA256SUMS.txt`；解压到 `data/` 即可运行 `scripts/` 流水线

### 说明

- `data/`（原始数据与整理后的数据，本机约 1.2GB）与 `out/`（流水线中间产物与截图）通过 `.gitignore` 排除，不随 git 仓库分发；`data/` 可从上面的 Release 附件获取
- d3 v7.9.2 放在 `vendor/d3.min.js`，构建离线页面时内嵌进 HTML
