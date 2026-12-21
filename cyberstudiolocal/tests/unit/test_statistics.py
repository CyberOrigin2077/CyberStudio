"""对照里的样本怎么算、结论能说到哪：由评测协议写明，平台照着标，不另设统一的门槛（P-37）。"""
from __future__ import annotations

from cyberstudio.experiments import _paired_metric_stats
from cyberstudio.schemas import validate_doc

NODE = "eval:sim"


def _episodes(values: dict[str, list]) -> dict:
    n = max(map(len, values.values()))
    return {f"{NODE}:e{i}": {"metrics": {m: v[i] for m, v in values.items() if i < len(v)}} for i in range(n)}


def test_the_protocol_says_how_many_are_enough():
    a, b = _episodes({"err": [5.0] * 10, "pinch": [9.0] * 3}), _episodes({"err": [4.0] * 10, "pinch": [1.0, 2.0, 3.0]})
    plain = _paired_metric_stats(a, b, sorted(a))[NODE]
    assert plain["pinch"]["strength"] == "interval" and "sample" not in plain["pinch"], "协议没有要求，就不拦也不降"
    rules = {NODE: {"sample": "个 1 秒片段", "independent": False, "scope": "这一段录像", "enough": 5,
                    "by_metric": {"pinch": {"sample": "次捏合", "enough": 0}}}}
    got = _paired_metric_stats(a, b, sorted(a), rules)[NODE]
    assert (got["err"]["n"], got["err"]["sample"], got["err"]["strength"]) == (10, "个 1 秒片段", "interval")
    assert (got["pinch"]["n"], got["pinch"]["sample"], got["pinch"]["strength"]) == (3, "次捏合", "descriptive")
    assert got["pinch"]["scope"] == "这一段录像" and got["pinch"]["independent"] is False
    assert {k: v for k, v in got["pinch"].items() if k in ("n", "ci95", "mean_delta")} == {
        k: plain["pinch"][k] for k in ("n", "ci95", "mean_delta")}, "数照给，只多一句它有多可靠"
    one = _paired_metric_stats(dict(list(a.items())[:1]), b, sorted(a)[:1])[NODE]
    assert one["err"]["strength"] == "descriptive", "只有一个样本，没有区间"


def test_the_report_carries_it():
    doc = {"schema_version": "EvaluationReport.v1", "task_id": "t", "task_version": 1, "task_status": "draft", "task_digest": "x", "domain": "sim",
           "split": "test", "controller": "c", "evidence_kind": "sim", "n_valid": 1, "n_success": 1, "success_rate": 1.0}
    assert not validate_doc(doc)[1], "老的报告没有这一项，照样合规"
    ok = doc | {"statistics": {"sample": "个回合", "enough": 5, "scope": "仿真", "by_metric": {"m": {"sample": "次捏合"}}}}
    assert not validate_doc(ok)[1]
    assert validate_doc(doc | {"statistics": {"min_pairs": 5}})[1], "写错的项要说"
