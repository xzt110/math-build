from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "code" / "00_preflight.py"
SPEC = importlib.util.spec_from_file_location("preflight_module", SCRIPT)
assert SPEC and SPEC.loader
preflight = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = preflight
SPEC.loader.exec_module(preflight)


class PreflightTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(dir=SCRIPT.parents[1] / "tests")
        self.root = Path(self.temporary.name)
        self.original_root = preflight.PROJECT_ROOT
        preflight.PROJECT_ROOT = self.root
        for relative in (
            "code",
            "config",
            "data/raw",
            "data/processed",
            "models",
            "paper",
            "references",
            "results/automation",
            "results/figures",
        ):
            (self.root / relative).mkdir(parents=True, exist_ok=True)
        (self.root / "code" / "stage.py").write_text("print('ok')\n", encoding="utf-8")
        (self.root / "data" / "raw" / "input.csv").write_text("x\n1\n", encoding="utf-8")
        (self.root / "competition.json").write_text(
            json.dumps(
                {
                    "project": {
                        "name": "test",
                        "mode": "unit-test",
                        "deadline": "2026-08-10T20:00:00+08:00",
                    },
                    "required_packages": [],
                    "stages": [
                        {
                            "id": "stage",
                            "script": "code/stage.py",
                            "inputs": ["data/raw/input.csv"],
                            "outputs": ["results/output.json"],
                        }
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (self.root / "paper" / "final.pdf").write_bytes(b"%PDF-test")

    def tearDown(self) -> None:
        preflight.PROJECT_ROOT = self.original_root
        self.temporary.cleanup()

    def write_config(self, **overrides: object) -> Path:
        config = {
            "required_files": ["competition.json", "code/stage.py"],
            "required_directories": ["data/raw", "results/automation"],
            "recommended_files": [],
            "required_project_fields": ["project.name", "project.mode"],
            "raw_data": {"path": "data/raw", "require_nonempty": True},
            "security": {
                "enabled": True,
                "forbidden_name_globs": [".env", "*.pem", "*.key"],
                "exclude_globs": [],
            },
            "submission": {
                "paths": ["paper/final.pdf"],
                "allowed_extensions": [".pdf"],
                "max_single_file_mb": 1,
                "max_total_mb": 1,
                "max_files": 1,
            },
        }
        config.update(overrides)
        path = self.root / "config" / "preflight.json"
        path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
        return path

    def run_preflight(self, config: Path, strict: bool = False):
        return preflight.run(config, self.root / "results" / "automation", strict)

    def test_valid_project_passes(self) -> None:
        report, exit_code = self.run_preflight(self.write_config())
        self.assertEqual(0, exit_code)
        self.assertEqual("PASS", report["verdict"])
        self.assertEqual(0, report["summary"]["FAIL"])
        self.assertTrue((self.root / "results" / "automation" / "preflight_report.md").is_file())

    def test_path_escape_is_blocked(self) -> None:
        report, exit_code = self.run_preflight(self.write_config(required_files=["../outside.txt"]))
        self.assertEqual(1, exit_code)
        self.assertEqual("BLOCKED", report["verdict"])
        self.assertTrue(any(check["check_id"] == "structure.required_files" for check in report["checks"]))

    def test_suspicious_secret_file_is_blocked(self) -> None:
        (self.root / ".env").write_text("EXAMPLE=value\n", encoding="utf-8")
        report, exit_code = self.run_preflight(self.write_config())
        self.assertEqual(1, exit_code)
        self.assertTrue(any(check["check_id"] == "security.risky_filename" for check in report["checks"]))

    def test_strict_mode_blocks_warning(self) -> None:
        report, exit_code = self.run_preflight(self.write_config(submission={"paths": []}), strict=True)
        self.assertEqual(1, exit_code)
        self.assertEqual("BLOCKED", report["verdict"])
        self.assertGreater(report["summary"]["WARN"], 0)


if __name__ == "__main__":
    unittest.main()
