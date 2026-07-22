# 通用数学建模自动化模板

这是一个面向“单人 72 小时数学建模比赛”的通用项目模板。它不绑定任何具体领域，核心目标是减少机械操作，保持数据、模型、结果和论文之间的可追溯关系。

## 目录结构

```text
├─ code/
│  ├─ 00_new_competition.py       创建一道新赛题
│  ├─ 00_preflight.py             赛前合规检查与报告
│  ├─ 00_run_pipeline.py          检查、状态、运行、断点续跑
│  ├─ 01_generic_data_audit.py    CSV/Excel 通用数据体检
│  ├─ 02_generic_baseline.py      配置驱动的回归/分类基线
│  ├─ 03_validate_and_innovate.py  适用性验证、创新与消融比较
│  └─ templates/                  自定义阶段脚本骨架
├─ config/                        合规、建模与验证配置
├─ data/
│  ├─ raw/                        原始附件，只读留档
│  ├─ interim/                    中间数据
│  └─ processed/                  最终建模数据
├─ models/                        模型与元数据
├─ paper/                         题目分析、实验日志、论文提纲
├─ references/                    题目说明、文献、数据字典
├─ results/
│  ├─ automation/                 状态与运行记录
│  └─ figures/                    论文图表
├─ docs/                          72 小时 SOP 与方法说明
├─ competition.json               流水线阶段配置
└─ requirements.txt               Python 依赖
```

## 第一次使用

检查环境和当前状态：

```powershell
python code/00_run_pipeline.py preflight
python code/00_run_pipeline.py doctor
python code/00_run_pipeline.py status
```

`preflight` 会检查项目结构、流水线路径、依赖、原始数据、常见密钥风险和已配置的提交限制，报告写入
`results/automation/preflight_report.json` 与 `preflight_report.md`。正式提交前请先按当届规则填写
`config/preflight.json` 中的 `submission`，再运行严格检查：

```powershell
python code/00_run_pipeline.py preflight --strict
```

普通模式允许 `WARN`；严格模式把警告也视为未通过。它是通用检查器，不能代替人工阅读当届赛事规则原文。

把题目附件原样放入 `data/raw/`，然后先预演、再执行数据审计：

```powershell
python code/00_run_pipeline.py run --stage audit --dry-run
python code/00_run_pipeline.py run --stage audit
python code/00_run_pipeline.py snapshot
```

数据审计不会自动修改原始附件。根据题意确定清洗策略后，把清洗脚本登记到 `competition.json`。

## 创建独立赛题项目

推荐每道练习题或正式赛题创建独立目录：

```powershell
python code/00_new_competition.py `
  --name practice_01 `
  --deadline 2026-08-10T20:00:00+08:00
```

默认创建到 `competitions/practice_01/`。非空目标目录会拒绝覆盖。

## 通用表格基线

1. 将清洗后的单表保存为 `data/processed/model_input.csv`。
2. 复制 `config/modeling.example.json` 为 `config/modeling.json`。
3. 设置目标列、任务类型、特征和切分策略。
4. 直接运行，或在 `competition.json` 中把 `generic_baseline.enabled` 改为 `true` 后纳入流水线：

```powershell
python code/02_generic_baseline.py --config config/modeling.json
```

基线工具支持：

- 回归：Dummy、Ridge、RandomForest；
- 分类：Dummy、LogisticRegression、RandomForest；
- 随机、时间或独立实体分组留出；
- 数值/类别缺失填补和类别编码；
- 自动输出指标、预测和最佳模型。

基线只是比较起点。时间序列、空间数据、重复测量、优化、机理和评价题必须根据真实场景修改验证与模型。

## 模型适用性与创新验证

复制并填写验证配置：

```powershell
Copy-Item config\validation.example.json config\validation.json
python code/03_validate_and_innovate.py `
  --modeling-config config\modeling.json `
  --validation-config config\validation.json
```

配置完成后，也可把 `validate_and_innovate.enabled` 改为 `true`，再统一执行：

```powershell
python code/00_run_pipeline.py run --stage model --dry-run
python code/00_run_pipeline.py run --stage model
```

验证器不会只看一次测试分数。它会检查：

- 交叉验证平均表现与折间波动；
- 训练—验证差距和最终留出集退化；
- 偏差、残差结构、Bootstrap 置信区间；
- 预测上下界等业务/物理约束；
- 经典模型与创新模型的同切分消融比较。

内置创新候选不是凭空更换算法名称：回归使用 OOF 残差混合和 OOF 自适应融合；分类使用经典模型堆叠。只有创新模型达到最低改善比例，并同时通过稳定性和泛化门槛，报告才认定“创新有效”。详细判定方法见 [模型适用性与创新指南](docs/模型适用性与创新指南.md)。

## 流水线状态

`competition.json` 用脚本、输入和输出描述阶段。统一入口会显示：

- `DONE`：输出完整且未过期；
- `STALE`：代码或输入更新，需要重算；
- `READY`：输入存在但尚无输出；
- `BLOCKED`：缺少输入；
- `BROKEN`：缺少脚本。

默认开启断点续跑。只有确定需要重算时才使用 `--force`：

```powershell
python code/00_run_pipeline.py run --stage all --force
```

完整比赛节奏见 [单人72小时作战SOP](docs/单人72小时作战SOP.md)。
下一轮能力建设顺序与验收标准见 [下一轮升级路线](docs/下一轮升级路线.md)。
