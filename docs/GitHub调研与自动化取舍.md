# GitHub 调研与自动化取舍

调研日期：2026-07-22。

## 借鉴的项目

### Cookiecutter Data Science

项目：[drivendataorg/cookiecutter-data-science](https://github.com/drivendataorg/cookiecutter-data-science)

借鉴：原始数据不可变；中间数据、处理数据、模型、报告和图表分目录；新项目可以由模板创建。

本项目对应实现：`00_new_competition.py` 创建标准目录，`data/raw` 与可再生数据分离。

### DVC

项目：[treeverse/dvc](https://github.com/treeverse/dvc)

借鉴：用输入、输出和命令描述阶段；只重跑受变化影响的步骤；记录实验和指标。

本项目对应实现：`competition.json` 声明脚本、输入和输出；统一入口根据修改时间判断 `DONE / STALE / READY / BLOCKED`；实际运行写入 `results/automation/run_history.jsonl`。

### Kedro

项目：[kedro-org/kedro](https://github.com/kedro-org/kedro)

借鉴：把一次性脚本拆成有明确责任的模块化节点，数据处理与建模分离。

本项目对应实现：脚本按执行顺序编号，并通过自定义 `phase` 分组。每个脚本只完成一个具有明确输入、输出和验证标准的阶段。

### MM-Agent

项目：[usail-hkust/LLM-MM-Agent](https://github.com/usail-hkust/LLM-MM-Agent)

借鉴：数学建模不是单纯训练模型，而是“问题分析 → 数学建模 → 计算求解 → 结果报告”的闭环。

本项目对应实现：论文模板与代码阶段并行；状态快照同时列出流水线和结果文件，防止只完成代码却没有可写入论文的证据。

### Quarto

项目：[quarto-dev/quarto-cli](https://github.com/quarto-dev/quarto-cli)

可借鉴：把 Markdown、公式、代码结果和交叉引用组合为可重复生成的技术文档。

当前决定：暂不作为必需依赖。国赛中文模板、字体和 LaTeX 环境可能在临近提交时产生额外故障。第一阶段先稳定生成 Markdown 状态与结果表；熟练后再增加 Quarto 或 LaTeX 渲染。

## 为什么不直接安装大型框架

你是单人、三天赛制，主要风险是时间和认知切换，不是企业级扩展能力。直接引入 Kedro、DVC、Snakemake 或复杂 Agent 系统会增加：

- 新命令和配置学习成本；
- Python 版本与依赖冲突；
- Windows 路径和终端问题；
- 框架报错时无法快速定位；
- 临近提交才发现论文渲染环境不稳定。

因此当前实现只使用 Python 标准库管理流程，数据分析仍使用项目已经具备的依赖。等你完成至少两次全流程模拟后，再判断是否值得加入 DVC 或 Quarto。

## 自动化边界

适合自动化：

- 文件和字段盘点；
- 缺失率、重复、常量列等机械审计；
- 按依赖顺序运行脚本；
- 检查输入输出和过期状态；
- 记录命令、退出码和运行耗时；
- 汇总结果清单与论文进度。

不能盲目自动化：

- 题意和评价标准解释；
- 目标变量是否允许填补；
- 异常点是真实极端事件还是错误；
- 时间、空间或分组切分方式；
- 模型假设是否符合机制；
- 结果是否具有因果含义；
- 最终论文结论与建议。

这里保留人工检查点，是为了避免自动化快速地产生一份逻辑错误但外观完整的论文。
