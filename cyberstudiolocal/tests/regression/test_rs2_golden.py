"""RS-2（单指系统辨识）的金标准回归：在新建的实验库里跑一遍，和 rs2_golden.json 逐位比对（scripts/rs2_fingerprint.py）。

默认的全量测试不跑；改动正式算法的执行路径、里程碑交付时必须跑：
    .venv/bin/python -m pytest -m regression
执行环境与金标准不同（Python、numpy、scipy、MuJoCo 的版本或平台）时失败并列出不同的项，不跳过。
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.regression


def test_rs2_matches_the_golden_values():
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "rs2_fingerprint.py"),
                        "--check", str(ROOT / "tests" / "regression" / "rs2_golden.json")],
                       capture_output=True, text=True, timeout=1800)
    assert r.returncode == 0, r.stdout + r.stderr
