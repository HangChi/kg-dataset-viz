# 数据集明细

本文件记录 8 个公开数据集的来源、文件布局、规模与统计口径，对应 `scripts/` 中的离线页面流水线与 `upload_demo/` 的示例。

> `data/` 与 `out/` 已加入 `.gitignore`：原始数据集体积在 1GB 以上，不随 git 仓库分发；`out/` 是可重新生成的中间产物。整理好的数据打包在 [Release 附件](https://github.com/HangChi/kg-dataset-viz/releases) 里，解压到 `data/` 即可，见 [§6](#6-预打包下载release)。
>
> **版权与使用限制**：下列数据集均归各自原作者所有，本项目与 Release 附件仅用于学术研究、教学与学习交流，**仅供研究使用，不得用于商业用途**；商用请联系原作者获取授权。完整声明见 [`NOTICE.md`](../NOTICE.md)。

## 1. 总表

### 链路预测（一张图，按三元组划分）

| 数据集 | 实体 | 关系 | train | valid | test | 种子子图 |
|---|---:|---:|---:|---:|---:|---|
| FB15k-237 | 14,541 | 237 | 272,115 | 17,535 | 20,466 | Christopher Nolan |
| FB15k | 14,951 | 1,345 | 483,142 | 50,000 | 59,071 | Christopher Nolan（复用诺兰电影子图） |
| WN18RR | 40,943 | 11 | 86,835 | 3,034 | 3,134 | dog（02084071） |
| WN18 | 40,943 | 18 | 141,442 | 5,000 | 5,000 | dog（02084071） |
| YAGO3-10 | 123,183 | 37 | 1,079,040 | 5,000 | 5,000 | Christopher Nolan |

### 实体对齐（两张图 + 对齐对，按对齐对划分）

| 数据集 | 左图实体 | 右图实体 | 左图三元组 | 右图三元组 | 对齐对（train / valid / test） | 名称完全相同 / Jaccard ≥ 0.5 |
|---|---:|---:|---:|---:|---|---|
| DBP15K ZH-EN | 19,388 | 19,572 | 70,414 | 95,142 | 15,000（3,000 / 1,500 / 10,500） | 28.0% / 38.4% |
| DBP15K JA-EN | 19,814 | 19,780 | 77,214 | 93,484 | 15,000（3,000 / 1,500 / 10,500） | 24.9% / 41.0% |
| DBP15K FR-EN | 19,661 | 19,993 | 105,998 | 115,722 | 15,000（3,000 / 1,500 / 10,500） | 43.6% / 57.8% |

DBP15K 另有属性三元组（字面量）：ZH 379,684 / 567,755，JA 354,619 / 497,230，FR 528,665 / 576,543；结构统计以关系三元组为准，属性三元组与描述在离线页面的节点详情面板中展示。

## 2. 磁盘布局（`data/`）

### 2.1 链路预测

```
data/
├── FB15k_mid2name.txt            # Freebase MID → 可读名（FB15k / FB15k-237 共用）
├── FB15k-237/{train,valid,test}.txt   # 已是 tab 分隔的三元组，可直接用
├── FB15k/{train,valid,test}.txt + names.json
├── WN18RR/{train,valid,test}.txt + names.json + defs.json
├── WN18/{train,valid,test}.txt + names.json + defs.json
├── YAGO3-10/{train,valid,test}.txt + names.json
│
├── VLyb_FB15k/{train,valid,test}.csv   # 原始来源（HuggingFace VLyb/FB15k）
├── VLyb_WN18/{train,valid,test}.csv    # 原始来源（HuggingFace VLyb/WN18）
├── VLyb_YAGO310/{train,valid,test}.csv # 原始来源（HuggingFace VLyb/YAGO3-10）
├── WN18RR.zip / wn18rr_check/WN18RR/   # 原始来源（dgl 镜像的 WN18RR）
└── FB15k-237.zip                        # 原始压缩包
```

`scripts/prepare_data.py` 把上述原始文件统一整理为 `data/<DS>/{train,valid,test}.txt`（每行 `h<TAB>r<TAB>t`）与 `names.json`：

- FB15k / YAGO3-10：直接用 CSV 三元组；FB15k 用 `FB15k_mid2name.txt` 建名称表，YAGO 的名称是实体 ID 把下划线换成空格。
- WN18 / WN18RR：实体是 WordNet 3.0 的 synset offset；用 NLTK `wordnet` 的 `all_synsets()` 按 offset 找候选词义，再按相邻关系的词性（`POS_HINT`）投票消歧，名称取首词位，释义写入 `defs.json`。需要先 `python -m nltk.downloader wordnet`。

### 2.2 实体对齐（DBP15K）

```
data/DBP15K_<LANG>_EN/
├── src/                       # 源语言侧
│   ├── ent_ids_1              # id \t DBpedia URI
│   ├── rel_ids_1              # id \t DBpedia 关系 URI
│   ├── triples_1              # h_id \t r_id \t t_id
│   ├── att_triples_1          # N-Triples 格式属性三元组
│   ├── translated_name.json   # [[id, [拉丁词元...]], ...] 源语言名转写
│   ├── description1.pkl       # 实体描述（pickle，在离线页面节点详情面板中展示）
│   └── rel_triples_whole_1
├── tgt/                       # 英文侧（ent_ids_2 / rel_ids_2 / triples_2 / att_triples_2 / ...）
└── pairs/
    ├── train_links            # 16:1:5 划分，每行 src_id \t tgt_id（ent_ids 的 id）
    ├── valid_links
    ├── test_links
    ├── sup_pairs / ref_pairs
```

`src/triples_1` 里存的是数字 id，`pairs/*_links` 里存的是 DBpedia URI（或 id，解析时按 `ent_ids` 的映射还原）。

## 3. 统计口径

**离线页面（`scripts/pipeline.py`、`scripts/ea_pipeline.py`）**

- 实体 / 关系 / 度分布 / 关系频次 / 质量检查：基于 **train + valid + test 全量三元组**；关系基数（1-1 / 1-N / N-1 / N-N）基于 **train**。
- 度分布：无向度（每作为头或尾出现一次记 1）；CCDF 为 `P(deg ≥ k)`。
- 子图：从种子实体出发的 2 跳邻域（按关系抽取、避开 99.5 分位以上的巨型枢纽）；同一对实体间的多条边合并为一条；社区为子图上 `networkx` 的 Louvain 划分；实体对齐子图在两侧各取 2 跳并对齐补全。
- 嵌入（仅链路预测）：NumPy 从零实现的简化 TransE（L2 距离、margin=1、均匀负采样、dim=100、80–120 epochs），在 valid 上做过滤评测（抽样 1,000 条查询）；随后采样约 1,200 个实体做 t-SNE（perplexity=30），颜色为全图 Louvain 社区。**指标只用于验证训练流程跑通，不代表 SOTA。**
- 实体对齐的名称相似度：左侧用 `translated_name.json` 的转写名（无则用原名），右侧用英文名，两边 NFKD 去重音、取 `[a-z0-9]+` 词元后算 Jaccard。

**上传 demo（`upload_demo/`）**

- 不做 TransE / t-SNE；散点改叫「结构投影」：全图 Louvain 社区 + 「前 24 种关系上的边占比、log 度数、关系多样性、邻居平均度数」特征做 PCA。
- 训练边超过 45 万时，社区只在度数最高的 30,000 个实体上计算，页面会注明。

## 4. 流水线中得到的参考指标

| 数据集 | 过滤 MRR | Hits@10 | 备注 |
|---|---:|---:|---|
| FB15k-237 | 0.202 | 0.328 | 由初版脚本 `scripts/analyze.py` + `embed.py` 产出（内嵌在 `fb15k237-kg-viz.html`） |
| FB15k | 0.189 | 0.322 | 简化 TransE，80 epochs |
| WN18RR | 0.209 | 0.477 | 120 epochs |
| WN18 | 0.374 | 0.670 | 120 epochs；与 WN18RR 对照可见逆向关系泄漏 |
| YAGO3-10 | 0.069 | 0.106 | 100 epochs；123k 实体，明显欠拟合 |

以上结果来自 `out/<KEY>/transe_metrics.json`（`out/` 不入库）。

## 5. 文献

- FB15k：Bordes et al., 2013（Translating Embeddings for Modeling Multi-relational Data）
- FB15k-237：Toutanova & Chen, 2015（Observed versus Latent Features for Knowledge Base and Text Inference）
- WN18：Bordes et al., 2014（A Semantic Matching Energy Function for Learning with Multi-relational Data）；WN18RR：Dettmers et al., 2018（Convolutional 2D Knowledge Graph Embeddings）
- YAGO3-10：Mahdisoltani et al., 2015（YAGO3: A Knowledge Base from Multilingual Wikipedias）
- DBP15K：Sun et al., 2017 / 2018（BootEA / JAPE 系列）

## 6. 预打包下载（Release）

不想自己准备原始文件？[v0.1.0 Release](https://github.com/HangChi/kg-dataset-viz/releases/tag/v0.1.0) 提供两个与上文磁盘布局一致的压缩包，解压到仓库根目录的 `data/` 下即可直接运行 `scripts/` 的流水线：

| 附件 | 大小 | 解压后 | 内容 | 不含（流水线不需要） |
|---|---:|---:|---|---|
| [`kg-dataset-viz-data-lp.zip`](https://github.com/HangChi/kg-dataset-viz/releases/download/v0.1.0/kg-dataset-viz-data-lp.zip) | 约 37MB | 约 139MB | `FB15k-237`、`FB15k`、`WN18RR`、`WN18`、`YAGO3-10` 的 `train/valid/test.txt` + `names.json`（WordNet 含 `defs.json`）+ `FB15k_mid2name.txt` | 上游原始 `VLyb_*` csv、`*.zip`、`wn18rr_check/` |
| [`kg-dataset-viz-data-ea.zip`](https://github.com/HangChi/kg-dataset-viz/releases/download/v0.1.0/kg-dataset-viz-data-ea.zip) | 约 136MB | 约 611MB | `DBP15K_{ZH,JA,FR}_EN` 的 `src/`（`ent_ids_1`、`rel_ids_1`、`triples_1`、`att_triples_1`、`description1.pkl`、`translated_name.json`）、`tgt/` 对应文件、`pairs/`（`*_links`、`sup_pairs`、`ref_pairs`） | `rel_triples_whole_*`、重复的上游 `*_src.zip` / `*_tgt.zip` / `*_pairs.zip` |

```bash
# 仓库根目录
curl -LO https://github.com/HangChi/kg-dataset-viz/releases/download/v0.1.0/SHA256SUMS.txt
curl -LO https://github.com/HangChi/kg-dataset-viz/releases/download/v0.1.0/kg-dataset-viz-data-lp.zip
curl -LO https://github.com/HangChi/kg-dataset-viz/releases/download/v0.1.0/kg-dataset-viz-data-ea.zip
shasum -a 256 -c SHA256SUMS.txt
unzip -q kg-dataset-viz-data-lp.zip -d data/
unzip -q kg-dataset-viz-data-ea.zip -d data/
```

校验值（`SHA256SUMS.txt` 内容）：

```
aa40a810dae4abc0f9dae129ea2f8d19c5df7bdc5c92d89fae1b1f9f1c1a86e5  kg-dataset-viz-data-ea.zip
652fdbce511ce7f2d6eba730d5be35e40e9ae07da1269cefbff79f1e945bc6a4  kg-dataset-viz-data-lp.zip
```

- 两个包根目录各有一份 `README-DATA-LP.txt` / `README-DATA-EA.txt` 说明，不会互相覆盖。
- `lp` 包是 `scripts/prepare_data.py` 的输出，无需再次整理；`ea` 包文件与流水线读取路径一一对应（`scripts/ea_pipeline.py` 里的 `att_triples_*`、`description*.pkl` 都在）。
- 上游原始文件（`VLyb_*` csv、DBP15K 原始 zip）请从各数据集发布页获取；各数据集版权归原作者所有，Release 附件仅供学术研究使用、不得用于商业用途（详见 [`NOTICE.md`](../NOTICE.md)）。
