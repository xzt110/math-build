"""对 data/raw 中常见表格做通用、只读的数据体检。

输出：
    results/data_audit.xlsx
    results/data_audit_summary.json

该脚本不修改原始文件，也不自动填补或删除数据。自动发现只能指出风险，
缺失与异常如何处理仍需结合题意、单位和变量角色决定。
"""

from __future__ import annotations

import argparse
import json
from copy import copy
from pathlib import Path
from typing import Any, Iterable

import numpy as np
import pandas as pd


PROJECT_ROOT = Path(__file__).resolve().parent.parent
SUPPORTED_SUFFIXES = {".csv", ".tsv", ".xls", ".xlsx"}
MISSING_TOKENS = ["", " ", "-", "--", "NA", "N/A", "null", "NULL"]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="通用表格数据体检。")
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=PROJECT_ROOT / "data" / "raw",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=PROJECT_ROOT / "results",
    )
    return parser.parse_args()


def read_csv(path: Path) -> pd.DataFrame:
    separator = "\t" if path.suffix.lower() == ".tsv" else ","
    last_error: Exception | None = None
    for encoding in ["utf-8-sig", "utf-8", "gb18030"]:
        try:
            return pd.read_csv(path, sep=separator, encoding=encoding, low_memory=False)
        except UnicodeDecodeError as exc:
            last_error = exc
    if last_error is not None:
        raise last_error
    raise RuntimeError(f"无法读取 {path}")


def tables(path: Path) -> Iterable[tuple[str, pd.DataFrame]]:
    if path.suffix.lower() in {".csv", ".tsv"}:
        yield "<table>", read_csv(path)
        return

    excel = pd.ExcelFile(path)
    for sheet_name in excel.sheet_names:
        yield str(sheet_name), pd.read_excel(path, sheet_name=sheet_name)


def example_values(series: pd.Series, limit: int = 3) -> str:
    values = series.dropna().astype(str).drop_duplicates().head(limit).tolist()
    return " | ".join(value[:80] for value in values)


def audit_table(
    file_name: str,
    sheet_name: str,
    frame: pd.DataFrame,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    frame = frame.mask(frame.isin(MISSING_TOKENS), np.nan)
    duplicate_rows = int(frame.duplicated().sum())
    table_record = {
        "file": file_name,
        "sheet": sheet_name,
        "rows": int(len(frame)),
        "columns": int(frame.shape[1]),
        "duplicate_rows": duplicate_rows,
        "all_empty_rows": int(frame.isna().all(axis=1).sum()),
        "all_empty_columns": int(frame.isna().all(axis=0).sum()),
    }

    columns: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    for raw_column in frame.columns:
        column = str(raw_column)
        series = frame[raw_column]
        missing_count = int(series.isna().sum())
        non_missing = int(series.notna().sum())
        unique_count = int(series.nunique(dropna=True))
        numeric = pd.to_numeric(series, errors="coerce")
        numeric_rate = float(numeric.notna().mean()) if len(series) else 0.0

        record: dict[str, Any] = {
            "file": file_name,
            "sheet": sheet_name,
            "column": column,
            "dtype": str(series.dtype),
            "non_missing": non_missing,
            "missing_count": missing_count,
            "missing_pct": round(missing_count / max(len(series), 1) * 100, 3),
            "unique_count": unique_count,
            "numeric_parse_pct": round(numeric_rate * 100, 3),
            "examples": example_values(series),
            "numeric_min": None,
            "numeric_median": None,
            "numeric_mean": None,
            "numeric_max": None,
            "numeric_std": None,
        }

        numeric_valid = numeric.dropna()
        if numeric_rate >= 0.8 and not numeric_valid.empty:
            record.update(
                {
                    "numeric_min": float(numeric_valid.min()),
                    "numeric_median": float(numeric_valid.median()),
                    "numeric_mean": float(numeric_valid.mean()),
                    "numeric_max": float(numeric_valid.max()),
                    "numeric_std": (
                        float(numeric_valid.std()) if len(numeric_valid) >= 2 else None
                    ),
                }
            )

        columns.append(record)

        if non_missing == 0:
            issues.append(
                {"file": file_name, "sheet": sheet_name, "column": column,
                 "severity": "high", "issue": "全空列"}
            )
        elif unique_count <= 1:
            issues.append(
                {"file": file_name, "sheet": sheet_name, "column": column,
                 "severity": "medium", "issue": "常量列或仅一个有效取值"}
            )
        if missing_count / max(len(series), 1) >= 0.5:
            issues.append(
                {"file": file_name, "sheet": sheet_name, "column": column,
                 "severity": "medium", "issue": "缺失率不低于 50%"}
            )

    if duplicate_rows:
        issues.append(
            {"file": file_name, "sheet": sheet_name, "column": "<row>",
             "severity": "medium", "issue": f"发现 {duplicate_rows} 条完全重复行"}
        )

    return table_record, columns, issues


def format_workbook(writer: pd.ExcelWriter) -> None:
    for worksheet in writer.book.worksheets:
        worksheet.freeze_panes = "A2"
        worksheet.auto_filter.ref = worksheet.dimensions
        for cell in worksheet[1]:
            font = copy(cell.font)
            font.bold = True
            cell.font = font
        for cells in worksheet.columns:
            values = [str(cell.value or "") for cell in cells[:200]]
            width = min(max(max(map(len, values), default=0) + 2, 10), 45)
            worksheet.column_dimensions[cells[0].column_letter].width = width


def main() -> None:
    args = parse_args()
    input_dir = args.input_dir.resolve()
    output_dir = args.output_dir.resolve()
    if not input_dir.is_dir():
        raise FileNotFoundError(f"找不到原始数据目录：{input_dir}")

    files = sorted(
        path for path in input_dir.rglob("*")
        if path.is_file() and path.suffix.lower() in SUPPORTED_SUFFIXES
    )
    if not files:
        raise FileNotFoundError(f"没有找到可审计的 CSV/TSV/Excel：{input_dir}")

    inventory: list[dict[str, Any]] = []
    table_records: list[dict[str, Any]] = []
    column_records: list[dict[str, Any]] = []
    issue_records: list[dict[str, Any]] = []

    for path in files:
        relative = str(path.relative_to(input_dir))
        inventory.append(
            {"file": relative, "suffix": path.suffix.lower(), "bytes": path.stat().st_size}
        )
        print(f"审计：{relative}")
        try:
            for sheet_name, frame in tables(path):
                table_record, columns, issues = audit_table(relative, sheet_name, frame)
                table_records.append(table_record)
                column_records.extend(columns)
                issue_records.extend(issues)
        except Exception as exc:
            issue_records.append(
                {"file": relative, "sheet": "<read>", "column": "<file>",
                 "severity": "high", "issue": f"读取失败：{type(exc).__name__}: {exc}"}
            )

    output_dir.mkdir(parents=True, exist_ok=True)
    workbook = output_dir / "data_audit.xlsx"
    summary_file = output_dir / "data_audit_summary.json"

    with pd.ExcelWriter(workbook, engine="openpyxl") as writer:
        pd.DataFrame(inventory).to_excel(writer, sheet_name="files", index=False)
        pd.DataFrame(table_records).to_excel(writer, sheet_name="tables", index=False)
        pd.DataFrame(column_records).to_excel(writer, sheet_name="columns", index=False)
        pd.DataFrame(issue_records).to_excel(writer, sheet_name="issues", index=False)
        format_workbook(writer)

    summary = {
        "input_directory": str(input_dir),
        "file_count": len(files),
        "table_count": len(table_records),
        "column_profile_count": len(column_records),
        "issue_count": len(issue_records),
        "high_issue_count": sum(item["severity"] == "high" for item in issue_records),
        "note": "自动审计只发现候选问题，不会自动修改原始数据。",
    }
    summary_file.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(f"\n审计工作簿：{workbook}")
    print(f"审计摘要：{summary_file}")


if __name__ == "__main__":
    main()
