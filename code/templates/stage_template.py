"""自定义流水线阶段模板。

复制本文件并重命名为编号脚本，例如 03_problem1_model.py。
完成后把脚本、输入和输出登记到 competition.json。
"""

from __future__ import annotations

from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
INPUT_FILE = PROJECT_ROOT / "data" / "processed" / "model_input.csv"
OUTPUT_FILE = PROJECT_ROOT / "results" / "replace_me.txt"


def validate_inputs() -> None:
    if not INPUT_FILE.is_file():
        raise FileNotFoundError(f"找不到输入：{INPUT_FILE}")


def main() -> None:
    validate_inputs()
    raise NotImplementedError(
        "请根据当前问题实现本阶段，并明确生成 OUTPUT_FILE。"
    )


if __name__ == "__main__":
    main()
