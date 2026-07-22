"""赛前合规预检。

默认读取 ``config/preflight.json``，检查项目结构、流水线配置、原始数据、
敏感信息风险和提交物约束，并在 ``results/automation`` 生成机器可读与人类可读报告。
"""

from __future__ import annotations

import argparse
import fnmatch
import importlib.util
import json
import re
import sys
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = PROJECT_ROOT / "config" / "preflight.json"
DEFAULT_OUTPUT_DIR = PROJECT_ROOT / "results" / "automation"
TEXT_SUFFIXES = {
    ".cfg", ".csv", ".env", ".ini", ".json", ".md", ".py", ".toml",
    ".tsv", ".txt", ".yaml", ".yml",
}


@dataclass(frozen=True)
class Check:
    check_id: str
    status: str
    message: str
    path: str | None = None


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="执行赛前合规检查并生成报告。")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument(
        "--strict",
        action="store_true",
        help="把 WARN 也视为未通过；适合最终提交前使用。",
    )
    return parser.parse_args()


def load_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"配置文件顶层必须是 JSON 对象：{path}")
    return value


def safe_path(root: Path, relative: str) -> Path:
    if not isinstance(relative, str) or not relative.strip():
        raise ValueError("路径必须是非空字符串。")
    candidate = (root / relative).resolve()
    try:
        candidate.relative_to(root.resolve())
    except ValueError as exc:
        raise ValueError(f"路径超出项目根目录：{relative}") from exc
    return candidate


def relative_text(path: Path) -> str:
    return path.relative_to(PROJECT_ROOT).as_posix()


def is_excluded(relative: str, patterns: list[str]) -> bool:
    lowered = relative.lower()
    return any(fnmatch.fnmatch(lowered, pattern.lower()) for pattern in patterns)


def check_required_paths(config: dict[str, Any]) -> list[Check]:
    checks: list[Check] = []
    for kind, key in (("文件", "required_files"), ("目录", "required_directories")):
        for relative in config.get(key, []):
            try:
                path = safe_path(PROJECT_ROOT, relative)
            except (TypeError, ValueError) as exc:
                checks.append(Check(f"structure.{key}", "FAIL", str(exc), str(relative)))
                continue
            exists = path.is_file() if key == "required_files" else path.is_dir()
            checks.append(
                Check(
                    f"structure.{key}",
                    "PASS" if exists else "FAIL",
                    f"必需{kind}{'存在' if exists else '缺失'}：{relative}",
                    relative,
                )
            )
    for relative in config.get("recommended_files", []):
        try:
            path = safe_path(PROJECT_ROOT, relative)
        except (TypeError, ValueError) as exc:
            checks.append(Check("structure.recommended_files", "FAIL", str(exc), str(relative)))
            continue
        checks.append(
            Check(
                "structure.recommended_files",
                "PASS" if path.is_file() else "WARN",
                f"建议文件{'存在' if path.is_file() else '尚未准备'}：{relative}",
                relative,
            )
        )
    return checks


def nested_value(value: dict[str, Any], dotted_key: str) -> Any:
    current: Any = value
    for part in dotted_key.split("."):
        if not isinstance(current, dict) or part not in current:
            return None
        current = current[part]
    return current


def check_competition(config: dict[str, Any]) -> list[Check]:
    checks: list[Check] = []
    competition_path = PROJECT_ROOT / "competition.json"
    try:
        competition = load_json(competition_path)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        return [Check("competition.load", "FAIL", f"无法读取 competition.json：{exc}", "competition.json")]

    for field in config.get("required_project_fields", []):
        value = nested_value(competition, field)
        ok = value is not None and value != ""
        checks.append(
            Check(
                "competition.required_field",
                "PASS" if ok else "FAIL",
                f"项目字段 {field} {'已填写' if ok else '缺失或为空'}",
                "competition.json",
            )
        )

    deadline = nested_value(competition, "project.deadline")
    if deadline:
        try:
            parsed = datetime.fromisoformat(str(deadline))
            ok = parsed.tzinfo is not None
            checks.append(
                Check(
                    "competition.deadline",
                    "PASS" if ok else "WARN",
                    "截止时间格式有效且含时区。" if ok else "截止时间未含时区，跨设备运行可能产生歧义。",
                    "competition.json",
                )
            )
        except ValueError:
            checks.append(Check("competition.deadline", "FAIL", "截止时间不是有效的 ISO 时间。", "competition.json"))
    else:
        checks.append(Check("competition.deadline", "WARN", "尚未设置比赛截止时间。", "competition.json"))

    stages = competition.get("stages")
    if not isinstance(stages, list):
        return checks + [Check("competition.stages", "FAIL", "stages 必须是列表。", "competition.json")]

    seen: set[str] = set()
    for index, stage in enumerate(stages, start=1):
        if not isinstance(stage, dict):
            checks.append(Check("competition.stage", "FAIL", f"第 {index} 个阶段不是对象。", "competition.json"))
            continue
        stage_id = stage.get("id")
        if not stage_id or stage_id in seen:
            checks.append(Check("competition.stage_id", "FAIL", f"第 {index} 个阶段 id 缺失或重复：{stage_id!r}", "competition.json"))
        else:
            seen.add(str(stage_id))
        for field in ("script", "inputs", "outputs"):
            values = [stage.get(field)] if field == "script" else stage.get(field, [])
            if field != "script" and not isinstance(values, list):
                checks.append(Check("competition.stage_path", "FAIL", f"阶段 {stage_id!r} 的 {field} 必须是列表。", "competition.json"))
                continue
            for relative in values:
                try:
                    path = safe_path(PROJECT_ROOT, relative)
                except (TypeError, ValueError) as exc:
                    checks.append(Check("competition.stage_path", "FAIL", f"阶段 {stage_id!r}：{exc}", str(relative)))
                    continue
                if field == "script":
                    checks.append(
                        Check(
                            "competition.stage_script",
                            "PASS" if path.is_file() else "FAIL",
                            f"阶段 {stage_id!r} 的脚本{'存在' if path.is_file() else '缺失'}：{relative}",
                            relative,
                        )
                    )
    return checks


def check_dependencies(config: dict[str, Any]) -> list[Check]:
    checks: list[Check] = []
    competition_path = PROJECT_ROOT / "competition.json"
    try:
        packages = load_json(competition_path).get("required_packages", [])
    except (OSError, json.JSONDecodeError, ValueError):
        return checks
    for package in packages:
        ok = isinstance(package, str) and importlib.util.find_spec(package) is not None
        checks.append(
            Check(
                "environment.package",
                "PASS" if ok else "FAIL",
                f"Python 依赖 {package} {'可用' if ok else '不可用'}",
            )
        )
    return checks


def check_raw_data(config: dict[str, Any]) -> list[Check]:
    raw_config = config.get("raw_data", {})
    relative = raw_config.get("path", "data/raw")
    try:
        directory = safe_path(PROJECT_ROOT, relative)
    except (TypeError, ValueError) as exc:
        return [Check("data.raw", "FAIL", str(exc), str(relative))]
    if not directory.is_dir():
        return [Check("data.raw", "FAIL", f"原始数据目录缺失：{relative}", relative)]

    ignored_names = {".gitkeep", "readme.md"}
    files = [path for path in directory.rglob("*") if path.is_file() and path.name.lower() not in ignored_names]
    required = bool(raw_config.get("require_nonempty", False))
    status = "PASS" if files else ("FAIL" if required else "WARN")
    message = f"原始数据目录包含 {len(files)} 个文件。" if files else "原始数据目录为空；模板演练可忽略，正式赛题必须放入原始附件。"
    checks = [Check("data.raw", status, message, relative)]

    temporary_suffixes = {".crdownload", ".part", ".tmp"}
    temporary = [path for path in files if path.suffix.lower() in temporary_suffixes or path.name.startswith("~$")]
    for path in temporary:
        checks.append(Check("data.incomplete_file", "WARN", "发现可能未下载完成或被占用的原始文件。", relative_text(path)))
    return checks


def secret_patterns() -> dict[str, re.Pattern[str]]:
    private_key_marker = "-" * 5 + "BEGIN " + "(?:RSA |EC |OPENSSH )?PRIVATE KEY" + "-" * 5
    return {
        "private_key": re.compile(private_key_marker),
        "openai_key": re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{20,}\b"),
        "github_token": re.compile(r"\bgh[oprsu]_[A-Za-z0-9]{30,}\b"),
        "aws_access_key": re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    }


def check_secrets(config: dict[str, Any]) -> list[Check]:
    security = config.get("security", {})
    if not security.get("enabled", True):
        return [Check("security.scan", "INFO", "敏感信息扫描已在配置中关闭。")]

    excludes = list(security.get("exclude_globs", []))
    default_excludes = [
        ".git/*", ".git/**", ".venv/*", ".venv/**", "__pycache__/*", "**/__pycache__/**",
        "results/automation/preflight_report.json", "results/automation/preflight_report.md",
    ]
    excludes.extend(default_excludes)
    forbidden_names = list(security.get("forbidden_name_globs", []))
    allowed_names = {name.lower() for name in security.get("allowed_names", [".env.example"])}
    max_bytes = int(security.get("max_text_file_bytes", 1_000_000))
    findings: list[Check] = []
    scanned = 0

    for path in PROJECT_ROOT.rglob("*"):
        if not path.is_file():
            continue
        relative = relative_text(path)
        if is_excluded(relative, excludes):
            continue
        lowered_name = path.name.lower()
        if lowered_name not in allowed_names and any(fnmatch.fnmatch(lowered_name, pattern.lower()) for pattern in forbidden_names):
            findings.append(Check("security.risky_filename", "FAIL", "发现疑似凭据文件；报告不会显示文件内容。", relative))
        if path.suffix.lower() not in TEXT_SUFFIXES or path.stat().st_size > max_bytes:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        scanned += 1
        for label, pattern in secret_patterns().items():
            if pattern.search(text):
                findings.append(Check("security.secret_content", "FAIL", f"发现疑似 {label}；报告不会显示匹配内容。", relative))

    if findings:
        return findings
    return [Check("security.scan", "PASS", f"已扫描 {scanned} 个文本文件，未发现常见密钥特征。")]


def check_submission(config: dict[str, Any]) -> list[Check]:
    submission = config.get("submission", {})
    configured_paths = submission.get("paths", [])
    if not configured_paths:
        return [Check("submission.rules", "WARN", "尚未配置最终提交物路径和赛事限制。", "config/preflight.json")]

    checks: list[Check] = []
    files: list[Path] = []
    for relative in configured_paths:
        try:
            path = safe_path(PROJECT_ROOT, relative)
        except (TypeError, ValueError) as exc:
            checks.append(Check("submission.path", "FAIL", str(exc), str(relative)))
            continue
        if not path.exists():
            checks.append(Check("submission.path", "FAIL", f"提交物缺失：{relative}", relative))
        elif path.is_file():
            files.append(path)
        else:
            files.extend(item for item in path.rglob("*") if item.is_file())

    allowed = {str(value).lower() for value in submission.get("allowed_extensions", [])}
    if allowed:
        for path in files:
            if path.suffix.lower() not in allowed:
                checks.append(Check("submission.extension", "FAIL", f"提交物扩展名不在允许列表：{path.suffix or '(无扩展名)'}", relative_text(path)))

    max_single_mb = submission.get("max_single_file_mb")
    if max_single_mb is not None:
        limit = float(max_single_mb) * 1024 * 1024
        for path in files:
            if path.stat().st_size > limit:
                checks.append(Check("submission.file_size", "FAIL", f"单文件超过 {max_single_mb} MB 限制。", relative_text(path)))

    max_total_mb = submission.get("max_total_mb")
    total_bytes = sum(path.stat().st_size for path in files)
    if max_total_mb is not None and total_bytes > float(max_total_mb) * 1024 * 1024:
        checks.append(Check("submission.total_size", "FAIL", f"提交物总大小超过 {max_total_mb} MB 限制。"))

    max_files = submission.get("max_files")
    if max_files is not None and len(files) > int(max_files):
        checks.append(Check("submission.file_count", "FAIL", f"提交物文件数 {len(files)} 超过限制 {max_files}。"))

    if not any(check.status == "FAIL" for check in checks):
        checks.append(Check("submission.summary", "PASS", f"已检查 {len(files)} 个提交文件，总大小 {total_bytes / 1024 / 1024:.2f} MB。"))
    return checks


def render_markdown(report: dict[str, Any]) -> str:
    summary = report["summary"]
    lines = [
        "# Preflight 合规检查报告",
        "",
        f"- 生成时间：{report['generated_at']}",
        f"- 最终结论：**{report['verdict']}**",
        f"- PASS：{summary['PASS']}；WARN：{summary['WARN']}；FAIL：{summary['FAIL']}；INFO：{summary['INFO']}",
        f"- 严格模式：{'是' if report['strict'] else '否'}",
        "",
        "## 检查明细",
        "",
        "| 状态 | 检查项 | 路径 | 说明 |",
        "|---|---|---|---|",
    ]
    for check in report["checks"]:
        message = check["message"].replace("|", "\\|").replace("\n", " ")
        path = (check["path"] or "-").replace("|", "\\|")
        lines.append(f"| {check['status']} | {check['check_id']} | `{path}` | {message} |")
    lines.extend(
        [
            "",
            "## 使用说明",
            "",
            "- `FAIL` 会阻止通过，必须修复或按赛事规则调整配置。",
            "- `WARN` 在日常模式只提醒；最终提交前建议加 `--strict`，届时警告也会阻止通过。",
            "- 本工具只能执行已配置的通用检查，不能替代对当届赛事规则原文的人工核对。",
        ]
    )
    return "\n".join(lines) + "\n"


def run(config_path: Path, output_dir: Path, strict: bool) -> tuple[dict[str, Any], int]:
    config_path = config_path.resolve()
    output_dir = output_dir.resolve()
    try:
        config_path.relative_to(PROJECT_ROOT.resolve())
        output_dir.relative_to(PROJECT_ROOT.resolve())
    except ValueError as exc:
        raise ValueError("配置和输出目录必须位于项目根目录内。") from exc

    config = load_json(config_path)
    checks = [
        *check_required_paths(config),
        *check_competition(config),
        *check_dependencies(config),
        *check_raw_data(config),
        *check_secrets(config),
        *check_submission(config),
    ]
    summary = {status: sum(check.status == status for check in checks) for status in ("PASS", "WARN", "FAIL", "INFO")}
    blocked = summary["FAIL"] > 0 or (strict and summary["WARN"] > 0)
    report = {
        "schema_version": 1,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "project_root": ".",
        "config": relative_text(config_path),
        "strict": strict,
        "verdict": "BLOCKED" if blocked else "PASS",
        "summary": summary,
        "checks": [asdict(check) for check in checks],
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "preflight_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (output_dir / "preflight_report.md").write_text(render_markdown(report), encoding="utf-8")
    return report, 1 if blocked else 0


def main() -> None:
    args = parse_args()
    try:
        report, exit_code = run(args.config, args.output_dir, args.strict)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        raise SystemExit(f"Preflight 无法执行：{exc}") from exc

    summary = report["summary"]
    print(
        f"Preflight {report['verdict']}：PASS {summary['PASS']} / "
        f"WARN {summary['WARN']} / FAIL {summary['FAIL']} / INFO {summary['INFO']}"
    )
    print(f"报告：{args.output_dir.resolve() / 'preflight_report.md'}")
    raise SystemExit(exit_code)


if __name__ == "__main__":
    main()
