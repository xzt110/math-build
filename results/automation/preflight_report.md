# Preflight 合规检查报告

- 生成时间：2026-07-22T17:04:02+08:00
- 最终结论：**PASS**
- PASS：28；WARN：3；FAIL：0；INFO：0
- 严格模式：否

## 检查明细

| 状态 | 检查项 | 路径 | 说明 |
|---|---|---|---|
| PASS | structure.required_files | `competition.json` | 必需文件存在：competition.json |
| PASS | structure.required_files | `requirements.txt` | 必需文件存在：requirements.txt |
| PASS | structure.required_files | `README.md` | 必需文件存在：README.md |
| PASS | structure.required_files | `code/00_run_pipeline.py` | 必需文件存在：code/00_run_pipeline.py |
| PASS | structure.required_directories | `code` | 必需目录存在：code |
| PASS | structure.required_directories | `config` | 必需目录存在：config |
| PASS | structure.required_directories | `data/raw` | 必需目录存在：data/raw |
| PASS | structure.required_directories | `data/processed` | 必需目录存在：data/processed |
| PASS | structure.required_directories | `models` | 必需目录存在：models |
| PASS | structure.required_directories | `paper` | 必需目录存在：paper |
| PASS | structure.required_directories | `references` | 必需目录存在：references |
| PASS | structure.required_directories | `results/automation` | 必需目录存在：results/automation |
| PASS | structure.required_directories | `results/figures` | 必需目录存在：results/figures |
| PASS | structure.recommended_files | `paper/01_题目分析模板.md` | 建议文件存在：paper/01_题目分析模板.md |
| PASS | structure.recommended_files | `paper/02_建模实验日志模板.md` | 建议文件存在：paper/02_建模实验日志模板.md |
| PASS | structure.recommended_files | `paper/03_论文提纲模板.md` | 建议文件存在：paper/03_论文提纲模板.md |
| PASS | competition.required_field | `competition.json` | 项目字段 project.name 已填写 |
| PASS | competition.required_field | `competition.json` | 项目字段 project.mode 已填写 |
| WARN | competition.deadline | `competition.json` | 尚未设置比赛截止时间。 |
| PASS | competition.stage_script | `code/01_generic_data_audit.py` | 阶段 'generic_data_audit' 的脚本存在：code/01_generic_data_audit.py |
| PASS | competition.stage_script | `code/02_generic_baseline.py` | 阶段 'generic_baseline' 的脚本存在：code/02_generic_baseline.py |
| PASS | competition.stage_script | `code/03_validate_and_innovate.py` | 阶段 'validate_and_innovate' 的脚本存在：code/03_validate_and_innovate.py |
| PASS | environment.package | `-` | Python 依赖 joblib 可用 |
| PASS | environment.package | `-` | Python 依赖 numpy 可用 |
| PASS | environment.package | `-` | Python 依赖 openpyxl 可用 |
| PASS | environment.package | `-` | Python 依赖 pandas 可用 |
| PASS | environment.package | `-` | Python 依赖 sklearn 可用 |
| PASS | environment.package | `-` | Python 依赖 xlrd 可用 |
| WARN | data.raw | `data/raw` | 原始数据目录为空；模板演练可忽略，正式赛题必须放入原始附件。 |
| PASS | security.scan | `-` | 已扫描 31 个文本文件，未发现常见密钥特征。 |
| WARN | submission.rules | `config/preflight.json` | 尚未配置最终提交物路径和赛事限制。 |

## 使用说明

- `FAIL` 会阻止通过，必须修复或按赛事规则调整配置。
- `WARN` 在日常模式只提醒；最终提交前建议加 `--strict`，届时警告也会阻止通过。
- 本工具只能执行已配置的通用检查，不能替代对当届赛事规则原文的人工核对。
