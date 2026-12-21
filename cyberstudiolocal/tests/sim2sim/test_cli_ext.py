"""`cyber sim2sim …`：命令行由 Sim2Sim 自己带，写法、输出与退出码和它还在核心里时一样。"""
from __future__ import annotations

import json
import subprocess
import sys

import pytest

from cyberstudio.cli import main
from cyberstudio.service import Cyber
from sim2sim import provider as P


@pytest.fixture()
def cyber(env, capsys):
    def run(*args, rc=0):
        try:
            main(["--home", str(env.home), *map(str, args)])
            code = 0
        except SystemExit as e:
            code = e.code or 0
        got = capsys.readouterr()
        assert code == rc, (args, code, got.err)
        return got
    return run


def test_help_and_usage_errors_do_not_touch_the_library(tmp_path, capsys):
    home = tmp_path / "还没有的库"
    for argv, code in ((["--help"], 0), ([], 2), (["没有这个动作"], 2), (["list", "--nope"], 2)):
        with pytest.raises(SystemExit) as e:
            main(["--home", str(home), "sim2sim", *argv])
        got = capsys.readouterr()
        assert e.value.code == code and "usage: cyber sim2sim [-h]" in got.out + got.err
    assert not home.exists()


def test_listing_commands_does_not_import_the_provider():
    code = ("import sys; from cyberstudio.cli import build_parser; p = build_parser(); assert 'sim2sim' in p.format_help(); "
            "from cyberstudio import server; assert not [m for m in sys.modules if m.split('.')[0] == 'sim2sim'], '只该读元数据'")
    subprocess.run([sys.executable, "-c", code], check=True, timeout=60)


def test_global_options_outputs_and_exit_codes(cyber):
    assert json.loads(cyber("--json", "sim2sim", "list").out) == [] and cyber("sim2sim", "list").out == ""
    assert "task.freeze" in cyber("sim2sim", "baseline", "register", "wuji-reorient-v1", rc=3).err          # 研究者
    got = json.loads(cyber("--as", "platform", "--json", "sim2sim", "grant", "holdout-opt", "3").out)
    assert got["ledger_id"] == "budget:s2s:holdout-opt:evals" and got["remaining"] == 3
    assert "没有这个 Research Case" in cyber("sim2sim", "case", "nope", rc=2).err
    assert "用法：cyber sim2sim export-eval" in cyber("--as", "platform", "--json", "sim2sim", "export-eval", rc=2).err
    assert "holdout-opt" in cyber("budget", "--target", "holdout-opt").out


def test_case_commands_round_trip(cyber, tmp_path):
    tpl = tmp_path / "c.json"
    assert "已写出模板" in cyber("sim2sim", "case-new", "c1", tpl).out
    doc = json.loads(tpl.read_text()) | {"title": "演示"}
    tpl.write_text(json.dumps(doc, ensure_ascii=False))
    assert json.loads(cyber("sim2sim", "case-put", tpl, "--reason", "创建").out)["version"] == 1
    cyber("sim2sim", "feedback", "c1", "请", "补充", "--author", "同事A")
    assert "c1  v2" in cyber("sim2sim", "case").out
    assert "同事A" in cyber("sim2sim", "report", "c1").out


def test_eval_arguments_reach_the_run_in_any_order(cyber, monkeypatch):
    seen = {}
    monkeypatch.setattr(P, "deploy_eval_spec", lambda store, **kw: seen.update(kw) or {"spec": 1})
    monkeypatch.setattr(Cyber, "run", lambda self, spec, detach=False: seen.update(spec=spec, detach=detach, who=self.principal.name)
                        or {"run_id": "run-x", "status": "submitted"})
    out = cyber("--session", "s1", "sim2sim", "--limit", "3", "eval", "c1", "--perturb", '{"friction": 0.7}', "--obs-delay", "1", "--detach").out
    assert seen == {"baseline_id": "wuji-reorient-v1", "candidate_id": "c1", "policy_run": None, "perturb": {"friction": 0.7}, "obs_delay": 1,
                    "act_delay": 0, "limit": 3, "spec": {"spec": 1}, "detach": True, "who": "researcher@s1"}
    assert out == "→ 已提交 run-x\n"                              # 与 cyber run 同一种人读写法
    assert json.loads(cyber("--json", "sim2sim", "eval").out) == {"run_id": "run-x", "status": "submitted"}
