# 贡献指南

欢迎提 issue 或 PR！这个仓库的目标是：**把知识图谱公开数据集做成不依赖环境、打开就能看的交互页面**，并保留一条可复现的分析流水线。改动前请先读 [`docs/USAGE.md`](docs/USAGE.md)（产品行为）与 [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)（实现结构）。

## 1. 开发环境

| 用途 | 需要什么 |
|---|---|
| 看页面 / 改文档 | 浏览器 + 任意文本编辑器，不需要 Python |
| 跑离线页面流水线 | Python 3.10+（在 3.13 上开发）、`pip install -r requirements.txt`、`python3 -m nltk.downloader wordnet`、按 [`docs/datasets.md`](docs/datasets.md) 把数据放到 `data/` |
| 跑上传 demo | 同上（`numpy`、`networkx`），但**不需要** `data/` 也能上传自己的文件 |
| 跑截图 / 端到端测试 | Node 18+ 与 `playwright`；脚本用的是 Playwright 缓存里的 `chromium_headless_shell`，可用 `executablePath` 指向本机已安装的 Chromium/Chrome |

> `data/`（1GB+）与 `out/`（中间产物、日志、截图）在 `.gitignore` 里，**不要提交**。`.workbuddy/` 是工作区私有目录，也不入库。

## 2. 仓库约定

- 根目录的 `*.html`（8 个数据集页面 + `index.html`）是**构建产物**，由 `scripts/build_*.py` 生成，不要手改；要改样式或交互请改 `scripts/template_gen.html`、`scripts/ea_template.html` 或流水线里的文案字段。
- `upload_demo/web/lp.html`、`ea.html` 同样是生成物（`upload_demo/build_views.py` 从上面两个模板派生），不要直接改；`upload_demo/web/index.html` 是手写页面，可以直接改。
- 依赖保持精简：Python 只用标准库 + `requirements.txt` 里的包；页面 JS 不用构建工具、不引 CDN，所有离线页面必须**零外部请求**。
- 上传 demo 是"本地服务 + 浏览器"结构，不引入数据库与第三方框架。

## 3. 修改流程

1. 从 `main` 切分支：`git switch -c feat/xxx` 或 `fix/xxx`。
2. 按改动类型找到入口，改完**重新生成**对应产物：

| 想改什么 | 改哪里 | 然后运行 |
|---|---|---|
| 某数据集的图注、关系中文注释、种子、训练轮数 | `scripts/datasets.py`（链路预测）或 `scripts/ea_pipeline.py` 的 `CFG` / `REL_GLOSS` | `python3 scripts/pipeline.py <KEY>` → `python3 scripts/build_ds.py`；实体对齐：`python3 scripts/ea_pipeline.py <zh\|ja\|fr>` → `python3 scripts/build_ea.py` |
| 页面样式 / 交互 / 图表 | `scripts/template_gen.html`、`scripts/ea_template.html` | 同上构建 + `python3 upload_demo/build_views.py`（同步上传结果页） |
| 流水线算法（子图、社区、嵌入、名称相似度…） | `scripts/pipeline.py`、`scripts/ea_pipeline.py` | 重新跑对应 pipeline 与 build |
| 索引页的分组、卡片 | `scripts/build_index.py` | `python3 scripts/build_index.py` |
| 上传 demo 的格式识别 / 统计 / 结构投影 | `upload_demo/analyzer.py` | 重启 `python3 upload_demo/server.py` |
| 上传 demo 的接口 / 路由 | `upload_demo/server.py` | 重启服务 |
| 上传向导页面 | `upload_demo/web/index.html` | 刷新页面即可 |
| 上传结果页的专属文案 | `upload_demo/build_views.py`（替换规则）或 `analyzer.py` 输出字段 | `python3 upload_demo/build_views.py` → 重启服务 |

3. 本地验证（至少跑你改到的那条链路）：

   ```bash
   # 语法检查
   python3 -m py_compile upload_demo/analyzer.py upload_demo/server.py

   # 离线页面截图 + console 错误（Chromium 路径按本机情况调整）
   NODE_PATH=<node_modules> node scripts/shot.js fb15k237-kg-viz.html

   # 上传 demo 端到端（先启动服务）
   python3 upload_demo/server.py &
   NODE_PATH=<node_modules> node upload_demo/test_demo.js
   # 期望最后两行：external requests: 0 / console issues: none
   ```

4. 同步文档：行为或命令变了要改 `README.md` / `docs/USAGE.md`；内部结构或阈值变了改 `docs/ARCHITECTURE.md`；数据集明细变了改 `docs/datasets.md`；用户可见的变化记到 `CHANGELOG.md` 的 `Unreleased` 下。
5. 提交：小步、按逻辑分批（不要一个 commit 塞完），消息建议 `<type>(<scope>): <中文摘要>`，正文用要点说明改了什么、为什么。常用 type：`feat` / `fix` / `docs` / `chore` / `refactor`。提交前 `git status` 确认没有带上 `data/`、`out/`、`.workbuddy/`、`__pycache__`。
6. 推分支并发 PR，说明改动点与验证方式（截图或测试输出）。

## 4. 新增一个链路预测数据集

1. 把原始文件放到 `data/<NAME>/` 并在 `docs/datasets.md` 记录来源与规模；
2. `scripts/prepare_data.py` 里加一段整理逻辑，产出 `data/<NAME>/{train,valid,test}.txt` 与 `names.json`（若有词义定义再写 `defs.json`）；
3. `scripts/datasets.py` 的 `DATASETS` 加条目：`dir`、`paper`、`family`、`source`、`gloss`（关系中文注释）、`seed` / `seed_name`、`epochs`、`dim`、`rel_note` / `ent_note` / `rel_cap` / `deg_cap` / `ent_cap` / `scatter_desc` / `foot`；
4. `python3 scripts/pipeline.py <NAME>` 确认 `out/<NAME>/` 三件套生成，检查 `base.json` 里 `graph.seed` 是否存在、子图大小是否合适；
5. `scripts/build_ds.py` 的 `PAGES` 加条目（`slug`、`title`、`h1`、`lead`、`chips`），运行 `python3 scripts/build_ds.py <NAME>`；
6. `scripts/build_index.py` 里把新数据集加入对应分区（A 区），重新生成 `index.html`；
7. 截图检查 + `shot.js` 无 console 错误，更新 README 的数据集表、`docs/datasets.md` 与 `CHANGELOG.md`。

## 5. 新增一个实体对齐数据集

1. 数据放到 `data/<NAME>/`，保持 `src/`、`tgt/`、`pairs/` 的布局（`ent_ids_*`、`rel_ids_*`、`triples_*`、`train/valid/test_links`，可选 `translated_name.json`）；
2. 在 `scripts/ea_pipeline.py` 的 `CFG` 里加语言对配置（目录、种子对候选、最大侧节点数），必要时扩充 `REL_GLOSS`；
3. 跑 `python3 scripts/ea_pipeline.py <KEY>` 与 `python3 scripts/build_ea.py`，在 `build_ea.py` 的 `LANG_NAMES` / `SLUGS` 里登记；
4. 检查双图子图的节点数、对齐链接数与名称相似度是否合理（`base.json` 的 `graph` / `name_sim`）；
5. 更新 `index.html` 的 B 区与相关文档。

> 也可以直接让用户数据走上传 demo（`upload_demo/`）：`analyzer.py` 的 `inspect_files` / `_guess_roles` 已覆盖上述文件布局，新数据格式只需要在那里补一条识别规则与角色映射。

## 6. 代码风格

- Python：脚本直接可执行（`if __name__ == "__main__":`），路径统一用 `ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))` 推导，不要写死绝对路径；面向用户的错误抛 `AnalyzeError`（`upload_demo/analyzer.py`）。
- JS：浏览器原生 ES2017+，无构建、无依赖（除内嵌/本地 d3）；模板里用占位符注入数据，不要引入外部脚本或字体。
- 文案：面向读者用中文；统计口径与"非 SOTA"之类的限定语不要删，避免读者把演示指标当成模型结论。

## 7. 问题反馈

提 issue 时请附上：数据集名称或上传样例（脱敏）、复现步骤、浏览器/系统版本、截图或 console 报错。上传 demo 的问题请同时附上 `server.py` 终端输出里的那几行日志。
