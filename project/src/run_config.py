"""Locate the public package and restrict new experimental output to runs/."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = ROOT / "artifacts"


def run_directory():
    value = os.environ.get("VIS06_RUN_DIR")
    if not value:
        raise SystemExit("请设置 VIS06_RUN_DIR，例：runs/run-01")
    parent = (ROOT / "runs").resolve()
    target = (ROOT / value).resolve()
    if parent != ROOT / "runs" or target == parent or not target.is_relative_to(parent):
        raise SystemExit("VIS06_RUN_DIR 必须是仓库 runs/ 下的子目录。")
    return target

