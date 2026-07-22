"""创建一个干净、可自动运行的新赛题项目。

示例：
    python code/00_new_competition.py --name test_2026 --deadline 2026-08-10T20:00:00+08:00

默认创建在当前项目的 competitions/ 下。若目标目录非空，脚本会拒绝覆盖。
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
from pathlib import Path


SOURCE_ROOT = Path(__file__).resolve().parent.parent


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="创建新的数学建模赛题目录。")
    parser.add_argument("--name", required=True, help="项目名称，例如 practice_a。")
    parser.add_argument("--deadline", required=True, help="ISO 时间，例如 2026-08-10T20:00:00+08:00。")
    parser.add_argument(
        "--target",
        type=Path,
        help="目标目录；默认 competitions/<name>。",
    )
    return parser.parse_args()


def safe_slug(name: str) -> str:
    slug = re.sub(r"[^0-9A-Za-z_-]+", "_", name.strip()).strip("_")
    if not slug:
        raise ValueError("项目名称至少需要包含一个字母、数字、下划线或连字符。")
    return slug


def main() -> None:
    args = parse_args()
    slug = safe_slug(args.name)
    target = (args.target or SOURCE_ROOT / "competitions" / slug).resolve()

    if target.exists() and any(target.iterdir()):
        raise FileExistsError(f"目标目录不是空目录，拒绝覆盖：{target}")

    directories = [
        "code", "config", "data/raw", "data/interim", "data/processed",
        "models", "paper", "references", "results/figures", "results/automation",
    ]
    for directory in directories:
        (target / directory).mkdir(parents=True, exist_ok=True)

    shutil.copy2(SOURCE_ROOT / "code" / "00_run_pipeline.py", target / "code")
    shutil.copy2(SOURCE_ROOT / "code" / "00_preflight.py", target / "code")
    shutil.copy2(SOURCE_ROOT / "code" / "01_generic_data_audit.py", target / "code")
    shutil.copy2(SOURCE_ROOT / "code" / "02_generic_baseline.py", target / "code")
    shutil.copy2(
        SOURCE_ROOT / "code" / "03_validate_and_innovate.py", target / "code"
    )
    shutil.copytree(
        SOURCE_ROOT / "code" / "templates",
        target / "code" / "templates",
        dirs_exist_ok=True,
    )
    shutil.copy2(
        SOURCE_ROOT / "config" / "modeling.example.json",
        target / "config" / "modeling.example.json",
    )
    shutil.copy2(
        SOURCE_ROOT / "config" / "validation.example.json",
        target / "config" / "validation.example.json",
    )
    shutil.copy2(
        SOURCE_ROOT / "config" / "README.md",
        target / "config" / "README.md",
    )
    shutil.copy2(
        SOURCE_ROOT / "config" / "preflight.json",
        target / "config" / "preflight.json",
    )
    shutil.copy2(SOURCE_ROOT / "requirements.txt", target / "requirements.txt")
    for template in sorted((SOURCE_ROOT / "paper").glob("*模板.md")):
        shutil.copy2(template, target / "paper" / template.name)

    config = {
        "project": {
            "name": args.name,
            "mode": "solo-72h",
            "deadline": args.deadline,
        },
        "required_packages": ["numpy", "openpyxl", "pandas", "sklearn", "xlrd"],
        "stages": [
            {
                "id": "generic_data_audit",
                "phase": "audit",
                "enabled": True,
                "description": "扫描全部原始表格并生成只读数据体检",
                "script": "code/01_generic_data_audit.py",
                "inputs": ["data/raw"],
                "outputs": ["results/data_audit.xlsx", "results/data_audit_summary.json"],
            },
            {
                "id": "generic_baseline",
                "phase": "model",
                "enabled": False,
                "description": "建立回归或分类经典基线",
                "script": "code/02_generic_baseline.py",
                "inputs": [
                    "data/processed/model_input.csv",
                    "config/modeling.json",
                ],
                "outputs": [
                    "results/baseline_metrics.json",
                    "results/baseline_predictions.csv",
                    "models/baseline_best.joblib",
                ],
            },
            {
                "id": "validate_and_innovate",
                "phase": "model",
                "enabled": False,
                "description": "验证适用性并公平比较经典与创新模型",
                "script": "code/03_validate_and_innovate.py",
                "inputs": [
                    "data/processed/model_input.csv",
                    "config/modeling.json",
                    "config/validation.json",
                ],
                "outputs": [
                    "results/model_validation.json",
                    "results/model_validation.md",
                    "results/model_comparison.csv",
                    "models/validated_best.joblib",
                ],
            }
        ],
    }
    (target / "competition.json").write_text(
        json.dumps(config, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    readme = f"""# {args.name}

截止时间：`{args.deadline}`  
工作模式：单人 72 小时数学建模

## 第一次使用

1. 把赛题附件原样放入 `data/raw/`。
2. 填写 `paper/01_题目分析模板.md`。
3. 在项目根目录执行：

```powershell
python code/00_run_pipeline.py preflight
python code/00_run_pipeline.py doctor
python code/00_run_pipeline.py run --stage audit --dry-run
python code/00_run_pipeline.py run --stage audit
python code/00_run_pipeline.py snapshot
```

4. 根据数据审计结果编写清洗和建模脚本，并登记到 `competition.json`。

表格回归/分类问题可先复制 `config/modeling.example.json` 为
`config/modeling.json`，再运行 `code/02_generic_baseline.py` 建立比较基线。
需要判断模型是否适合作为论文主模型时，再复制 `validation.example.json`
并运行 `code/03_validate_and_innovate.py`。

原始数据不得手工覆盖。自动审计不会替你决定缺失、异常和目标变量的处理方式。
"""
    (target / "README.md").write_text(readme, encoding="utf-8")

    gitignore = """.venv/
__pycache__/
*.pyc
data/interim/*
data/processed/*
models/*.joblib
results/automation/run_history.jsonl
"""
    (target / ".gitignore").write_text(gitignore, encoding="utf-8")

    print(f"新赛题项目已创建：{target}")
    print("下一步：把附件放入 data/raw，然后运行 doctor 和 audit。")


if __name__ == "__main__":
    main()
