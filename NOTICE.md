# 第三方数据声明（NOTICE）

本仓库的**代码、页面模板与文档**以 [MIT License](LICENSE) 发布；但仓库页面展示、`scripts/` 流水线处理以及 [Release](https://github.com/HangChi/kg-dataset-viz/releases/tag/v0.1.0) 附件分发的**数据集不是本项目的作品**，其版权归各自原作者所有。

## 数据集归属

| 数据集 | 原始工作 | 仓库中的形式 |
|---|---|---|
| FB15k-237 | Toutanova & Chen, 2015 | `fb15k237-kg-viz.html`；Release `lp` 包内的整理后文本 |
| FB15k | Bordes et al., 2013 | `fb15k-kg-viz.html`；Release `lp` 包内的整理后文本 |
| WN18RR | Dettmers et al., 2018（原始 WN18 来自 Bordes et al., 2014） | `wn18rr-kg-viz.html`；Release `lp` 包内的整理后文本 |
| WN18 | Bordes et al., 2014 | `wn18-kg-viz.html`；Release `lp` 包内的整理后文本 |
| YAGO3-10 | Mahdisoltani et al., 2015 | `yago310-kg-viz.html`；Release `lp` 包内的整理后文本 |
| DBP15K（ZH-EN / JA-EN / FR-EN） | Sun et al., 2017 / 2018 | `ea-dbp15k-*-en.html`；Release `ea` 包内的原始文件（含属性三元组与描述） |

各数据集的原始发布来源与引用见 [`docs/datasets.md`](docs/datasets.md) 的「文献」一节。

## 使用限制

- 上述数据集**仅供学术研究、教学与学习交流使用，不得用于商业用途**。
- 如需商用，请自行联系各数据集原作者 / 发布方取得授权，并遵守其原始许可与引用要求。
- Release 附件只是把原数据集整理成便于复现本项目的格式，不代表本项目对数据主张任何权利；若原作者认为再分发不妥，请提出，我们会立即删除相关附件。
- 本仓库代码对数据的统计、可视化与简化 TransE 结果仅用于演示流程，不代表原数据集或原论文的结论。

## 第三方库

- d3.js v7.9.2（BSD-3-Clause），位于 `vendor/d3.min.js`，构建离线页面时内嵌进 HTML。
