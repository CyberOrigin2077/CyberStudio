"""Sim2Sim 随包安装的文件与入口点（原来在 tests/unit/test_install.py，核心的测试不认识具体内容）。"""
from __future__ import annotations

import tomllib

from cyberstudio import providers
from tests.unit.test_install import ROOT, check_package_data


def test_shipped_files_are_covered_by_package_data():
    check_package_data("sim2sim", ["capabilities", "baselines", "skills", "upstream", "web"])


def test_registered_as_a_first_party_provider(env):
    eps = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["entry-points"]["cyberstudio.providers"]
    assert eps["sim2sim"] == "sim2sim.provider"
    found = providers.discover()
    assert "sim2sim" in found and found["sim2sim"].value == "sim2sim.provider", \
        "入口点没有登记：改了 pyproject.toml 之后要重新安装（uv pip install -e .）"
    assert providers.first_party(found["sim2sim"])
    d = providers.describe(env.svc("platform"), "sim2sim")
    assert d["title"] and d["capabilities"] and {"name", "ok", "detail", "hint", "optional"} <= set(d["checks"][0])
    assert d["package"].startswith("cyberstudio ") and d["third_party"] is False
