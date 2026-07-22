"""数学建模比赛轻量自动化入口。

常用命令：
    python code/00_run_pipeline.py preflight
    python code/00_run_pipeline.py doctor
    python code/00_run_pipeline.py status
    python code/00_run_pipeline.py run --stage all --dry-run
    python code/00_run_pipeline.py run --stage prepare --resume
    python code/00_run_pipeline.py snapshot

兼容旧命令：
    python code/00_run_pipeline.py --list
    python code/00_run_pipeline.py --stage all --dry-run
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_FILE = PROJECT_ROOT / "competition.json"
AUTOMATION_DIR = PROJECT_ROOT / "results" / "automation"
RUN_HISTORY_FILE = AUTOMATION_DIR / "run_history.jsonl"
STATUS_FILE = AUTOMATION_DIR / "status.md"
PREFLIGHT_SCRIPT = PROJECT_ROOT / "code" / "00_preflight.py"
PREFLIGHT_CONFIG = PROJECT_ROOT / "config" / "preflight.json"


def load_config() -> dict[str, Any]:
    if not CONFIG_FILE.is_file():
        raise FileNotFoundError(f"找不到配置文件：{CONFIG_FILE}")

    config = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    if not isinstance(config.get("stages"), list):
        raise ValueError("competition.json 中的 stages 必须是列表。")

    seen: set[str] = set()
    for stage in config["stages"]:
        stage_id = stage.get("id")
        if not stage_id or stage_id in seen:
            raise ValueError(f"阶段 id 缺失或重复：{stage_id!r}")
        seen.add(stage_id)
    return config


def project_path(relative_path: str) -> Path:
    path = (PROJECT_ROOT / relative_path).resolve()
    try:
        path.relative_to(PROJECT_ROOT.resolve())
    except ValueError as exc:
        raise ValueError(f"配置路径超出项目根目录：{relative_path}") from exc
    return path


def all_paths(stage: dict[str, Any], key: str) -> list[Path]:
    return [project_path(item) for item in stage.get(key, [])]


def latest_mtime(path: Path) -> float:
    """文件返回自身时间；目录返回目录及其全部内容中的最新时间。"""
    if path.is_file():
        return path.stat().st_mtime
    values = [path.stat().st_mtime]
    values.extend(item.stat().st_mtime for item in path.rglob("*") if item.exists())
    return max(values)


def stage_state(stage: dict[str, Any]) -> tuple[str, str]:
    if not stage.get("enabled", True):
        return "DISABLED", "配置中尚未启用"
    script = project_path(stage["script"])
    inputs = all_paths(stage, "inputs")
    outputs = all_paths(stage, "outputs")

    if not script.is_file():
        return "BROKEN", f"缺少脚本 {stage['script']}"

    missing_inputs = [path for path in inputs if not path.exists()]
    if missing_inputs:
        return "BLOCKED", f"缺少 {len(missing_inputs)} 个输入"

    if not outputs:
        return "READY", "未声明输出，执行状态无法缓存"

    missing_outputs = [path for path in outputs if not path.exists()]
    if missing_outputs:
        return "READY", f"缺少 {len(missing_outputs)} 个输出"

    newest_dependency = max(
        [script.stat().st_mtime, *[latest_mtime(path) for path in inputs]],
        default=script.stat().st_mtime,
    )
    oldest_output = min(latest_mtime(path) for path in outputs)
    if newest_dependency > oldest_output:
        return "STALE", "脚本或输入比输出更新"

    return "DONE", "输出完整且未过期"


def phase_names(config: dict[str, Any]) -> list[str]:
    return list(dict.fromkeys(stage["phase"] for stage in config["stages"]))


def select_stages(config: dict[str, Any], phase: str) -> list[dict[str, Any]]:
    if phase == "all":
        return [stage for stage in config["stages"] if stage.get("enabled", True)]
    return [
        stage
        for stage in config["stages"]
        if stage["phase"] == phase and stage.get("enabled", True)
    ]


def print_status(config: dict[str, Any]) -> None:
    print(f"项目：{config['project']['name']}")
    deadline = config["project"].get("deadline")
    if deadline:
        deadline_value = datetime.fromisoformat(deadline)
        now = datetime.now(deadline_value.tzinfo)
        remaining = deadline_value - now
        hours = remaining.total_seconds() / 3600
        if hours >= 0:
            print(f"距截止：{hours:.1f} 小时")
        else:
            print(f"截止时间已过 {-hours:.1f} 小时")

    print("\n阶段状态：")
    for index, stage in enumerate(config["stages"], start=1):
        state, reason = stage_state(stage)
        print(
            f"{index:>2}. {state:<7} [{stage['phase']:<7}] "
            f"{stage['id']:<24} {stage['description']}（{reason}）"
        )


def doctor(config: dict[str, Any]) -> int:
    problems: list[str] = []
    print(f"项目根目录：{PROJECT_ROOT}")
    print(f"Python：{sys.version.split()[0]} ({sys.executable})")

    for directory in ["code", "data", "models", "paper", "results"]:
        path = PROJECT_ROOT / directory
        ok = path.is_dir()
        print(f"目录 {directory:<8} {'OK' if ok else 'MISSING'}")
        if not ok:
            problems.append(f"缺少目录 {directory}")

    for package in config.get("required_packages", []):
        ok = importlib.util.find_spec(package) is not None
        print(f"依赖 {package:<18} {'OK' if ok else 'MISSING'}")
        if not ok:
            problems.append(f"缺少依赖 {package}")

    for stage in config["stages"]:
        script = project_path(stage["script"])
        if not script.is_file():
            problems.append(f"缺少脚本 {stage['script']}")

    if problems:
        print("\n环境检查未通过：")
        for problem in problems:
            print(f"- {problem}")
        return 1

    print("\n环境检查通过。")
    return 0


def preflight(strict: bool) -> int:
    """调用独立合规检查器，并把报告保存在自动化结果目录。"""
    command = [
        sys.executable,
        "-X",
        "utf8",
        str(PREFLIGHT_SCRIPT),
        "--config",
        str(PREFLIGHT_CONFIG),
        "--output-dir",
        str(AUTOMATION_DIR),
    ]
    if strict:
        command.append("--strict")
    completed = subprocess.run(command, cwd=PROJECT_ROOT, check=False)
    return completed.returncode


def append_history(record: dict[str, Any]) -> None:
    AUTOMATION_DIR.mkdir(parents=True, exist_ok=True)
    with RUN_HISTORY_FILE.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def run_stages(
    stages: list[dict[str, Any]],
    dry_run: bool,
    resume: bool,
    force: bool,
) -> None:
    if not stages:
        print("所选分组没有已启用阶段；请先检查 competition.json 中的 enabled。")
        return
    for index, stage in enumerate(stages, start=1):
        state, reason = stage_state(stage)

        if resume and not force and state == "DONE":
            print(f"[{index}/{len(stages)}] SKIP {stage['id']}：{reason}")
            continue

        if state in {"BLOCKED", "BROKEN"}:
            raise SystemExit(f"无法执行 {stage['id']}：{reason}")

        script = project_path(stage["script"])
        command = [sys.executable, str(script)]
        print("\n" + "=" * 76)
        print(f"[{index}/{len(stages)}] {stage['id']}：{stage['description']}")
        print("命令：", " ".join(command))
        print(f"当前状态：{state}（{reason}）")

        if dry_run:
            continue

        started_at = datetime.now().astimezone()
        started = time.perf_counter()
        completed = subprocess.run(command, cwd=PROJECT_ROOT, check=False)
        elapsed = time.perf_counter() - started

        record = {
            "stage": stage["id"],
            "started_at": started_at.isoformat(timespec="seconds"),
            "duration_seconds": round(elapsed, 3),
            "return_code": completed.returncode,
            "command": command,
        }
        append_history(record)

        if completed.returncode != 0:
            raise SystemExit(
                f"步骤失败：{stage['id']}，退出码 {completed.returncode}。"
                "运行记录已保存，后续步骤已停止。"
            )
        print(f"完成，用时 {elapsed:.1f} 秒。")


def create_snapshot(config: dict[str, Any]) -> Path:
    AUTOMATION_DIR.mkdir(parents=True, exist_ok=True)
    now = datetime.now().astimezone()
    deadline_text = config["project"].get("deadline", "未设置")

    lines = [
        f"# {config['project']['name']} 自动化状态",
        "",
        f"- 生成时间：{now.isoformat(timespec='seconds')}",
        f"- 截止时间：{deadline_text}",
        "- 项目根目录：`.`（运行命令时所在的模板根目录）",
        "",
        "## 流水线状态",
        "",
        "| 阶段 | 分组 | 状态 | 说明 |",
        "|---|---|---|---|",
    ]

    for stage in config["stages"]:
        state, reason = stage_state(stage)
        lines.append(
            f"| {stage['id']} | {stage['phase']} | {state} | {reason} |"
        )

    result_files = sorted(
        path for path in (PROJECT_ROOT / "results").rglob("*") if path.is_file()
    )
    lines.extend(["", "## 当前结果文件", ""])
    if result_files:
        for path in result_files:
            relative = path.relative_to(PROJECT_ROOT)
            lines.append(f"- `{relative}`（{path.stat().st_size:,} bytes）")
    else:
        lines.append("- 暂无结果文件。")

    STATUS_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return STATUS_FILE


def build_parser(config: dict[str, Any]) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="数学建模比赛轻量自动化入口。")
    subparsers = parser.add_subparsers(dest="command")

    preflight_parser = subparsers.add_parser(
        "preflight",
        help="执行结构、配置、敏感信息和提交物合规检查。",
    )
    preflight_parser.add_argument(
        "--strict",
        action="store_true",
        help="把警告也视为未通过；最终提交前使用。",
    )
    subparsers.add_parser("doctor", help="检查目录、依赖和脚本。")
    subparsers.add_parser("status", help="显示所有阶段的新鲜度和阻塞状态。")
    subparsers.add_parser("snapshot", help="生成 Markdown 状态快照。")
    subparsers.add_parser("list", help="列出全部阶段。")

    run_parser = subparsers.add_parser("run", help="执行一个阶段分组。")
    run_parser.add_argument(
        "--stage",
        choices=[*phase_names(config), "all"],
        required=True,
    )
    run_parser.add_argument("--dry-run", action="store_true")
    run_parser.add_argument(
        "--resume",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="跳过输出完整且未过期的步骤（默认开启）。",
    )
    run_parser.add_argument(
        "--force",
        action="store_true",
        help="强制重跑已完成步骤。",
    )
    return parser


def legacy_args(config: dict[str, Any]) -> argparse.Namespace | None:
    if len(sys.argv) >= 2 and sys.argv[1] == "--list":
        return argparse.Namespace(command="list")
    if len(sys.argv) < 2 or sys.argv[1] != "--stage":
        return None

    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--stage", choices=[*phase_names(config), "all"])
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    args.command = "run"
    args.resume = True
    return args


def main() -> None:
    config = load_config()
    args = legacy_args(config) or build_parser(config).parse_args()

    if args.command is None:
        build_parser(config).print_help()
        return
    if args.command == "preflight":
        raise SystemExit(preflight(args.strict))
    if args.command == "doctor":
        raise SystemExit(doctor(config))
    if args.command == "status":
        print_status(config)
        return
    if args.command == "snapshot":
        output = create_snapshot(config)
        print(f"状态快照已生成：{output}")
        return
    if args.command == "list":
        print_status(config)
        return
    if args.command == "run":
        stages = select_stages(config, args.stage)
        run_stages(stages, args.dry_run, args.resume, args.force)
        if args.dry_run:
            print("\n预演完成：没有执行阶段，也没有覆盖数据。")
        else:
            print("\n所选阶段已完成。")
        return

    raise SystemExit(f"未知命令：{args.command}")


if __name__ == "__main__":
    main()
