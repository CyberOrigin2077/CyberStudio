"""测试夹具：每个测试使用独立的实验库与 vault（固定隐藏参数种子），互不干扰。"""
from __future__ import annotations

import os
import runpy
from pathlib import Path

import pytest

from cyberstudio.config import resolve_principal
from cyberstudio.seed import ensure_tokens
from cyberstudio.service import Cyber
from cyberstudio.store import Store

# 解耦的回归：CYBER_TEST_BLOCK=sim2sim pytest tests/unit tests/acceptance，当这份内容没有装（子进程也一样），它自己的测试跳过
if BLOCKED := [x for x in os.environ.get("CYBER_TEST_BLOCK", "").split(",") if x]:
    _BLOCK_DIR = Path(__file__).resolve().parent / "import_block"
    runpy.run_path(str(_BLOCK_DIR / "sitecustomize.py"))
    os.environ["PYTHONPATH"] = os.pathsep.join(filter(None, [str(_BLOCK_DIR), os.environ.get("PYTHONPATH")]))
    collect_ignore = BLOCKED            # tests/ 下与它同名的目录


class Env:
    def __init__(self, home, vault):
        self.home, self.vault = home, vault
        self.store = Store(home)

    def svc(self, role="researcher", session="test"):
        return Cyber(store=self.store, principal=resolve_principal(role, session, store=self.store))


@pytest.fixture()
def env(tmp_path, monkeypatch):
    home, vault = tmp_path / "var", tmp_path / "vault"
    monkeypatch.setenv("CYBER_HOME", str(home))
    monkeypatch.setenv("CYBER_VAULT", str(vault))
    monkeypatch.delenv("CYBER_ROLE", raising=False)
    monkeypatch.delenv("CYBER_TOKEN", raising=False)
    monkeypatch.delenv("CYBER_STRICT_TOKENS", raising=False)
    ensure_tokens()
    e = Env(home, vault)
    e.svc("platform").init(seed=7)
    yield e
    e.store.close()


def fixture_b(**kw):
    from singlefinger import pipelines
    args = dict(template="fixture-linear-v1", hidden="hidden/fixture-h1", probe_ids=["step-mcp-s", "chirp-low"],
                max_nfev=25, multistart=1, tune_nfev=6, eval_episodes=1)
    args.update(kw)
    return pipelines.pipeline_b(**args)


def fixture_a(**kw):
    from singlefinger import pipelines
    args = dict(template="fixture-linear-v1", render=False, max_nfev=6, n_train_refs=1)
    args.update(kw)
    return pipelines.pipeline_a(**args)
