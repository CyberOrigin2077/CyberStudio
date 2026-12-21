"""内置实现的清单怎么写。内容包用这两个函数造清单，再登记进来（content.py）。"""
from __future__ import annotations

from typing import Callable


def param(type_, default=None, *, range=None, choices=None, unit="", stage="", impact=(), owner="", desc="",
          tunable_by=("researcher", "owner", "platform")):
    """一个可调配置：类型、默认值、范围，影响哪些阶段，谁能改。"""
    d = {"type": type_, "default": default, "unit": unit, "stage": stage, "impact": list(impact), "owner": owner,
         "description": desc, "tunable_by": list(tunable_by)}
    if range is not None:
        d["range"] = list(range)
    if choices is not None:
        d["choices"] = list(choices)
    return d


def builtin(algorithm_id, version, owner, fn: Callable, stage, inputs, outputs, *, modules, config=None, caps=(), optional=(),
            deterministic=True, evidence=None, changelog="", limits=(), pending=()):
    """一个内置实现：清单、执行的函数，和它自己的内容在哪些模块里（modules，写法见 ops.add）。"""
    return {
        "manifest": {
            "schema_version": "AlgorithmManifest.v1", "algorithm_id": algorithm_id, "version": version,
            "revision": "builtin", "owner": owner,
            "entrypoint": f"builtin:{algorithm_id}", "inputs": inputs, "outputs": outputs,   # 执行的函数就是 fn，不按位置找
            "optional_inputs": list(optional), "capabilities": list(caps), "stage": stage, "config": config or {},
            "deterministic": deterministic, "evidence_kind": evidence,
            "changelog": changelog, "known_limits": list(limits), "pending": list(pending)},
        "fn": fn, "modules": tuple(sorted(modules)),
    }
