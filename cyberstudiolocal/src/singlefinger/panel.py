"""面板要认的名字：数组的通道、两条管线的步骤、评测的角色与算法（用在 cyberstudio/server.py）。"""
from __future__ import annotations

NAMES = {
    # 数组名 → 各列的名字
    "channels": {
        "q_obs": ["mcp", "pip", "dip"], "q_true": ["mcp", "pip", "dip"], "qd": ["mcp", "pip", "dip"],
        "residual": ["mcp", "pip", "dip"], "q_a": ["mcp", "pip", "dip"], "q_b": ["mcp", "pip", "dip"],
        "cmd": ["mcp", "pip"], "applied": ["mcp", "pip"], "reference": ["mcp", "pip"], "act_force": ["mcp", "pip"],
        "tip": ["x", "y", "z"],
    },
    # 管线拓扑节点 → 实际 DAG 节点与算子（叠加真实状态用）
    "pipelines": {
        "a": {
            "ego": {"ops": ["fixture.human_episode"], "nodes": ["episode"]},
            "retarget": {"ops": ["mock.interaction", "mock.retarget"], "nodes": ["interaction", "reference"]},
            "reference": {"ops": ["builtin.reference.replay"], "nodes": ["replay"]},
            "train": {"ops": ["mock.mimic.train"], "nodes": ["train"]},
            "execute": {"ops": ["builtin.policy.execute"], "nodes": ["execute"]},
            "bench": {"ops": ["builtin.bench.score", "builtin.bench.evaluate", "builtin.skill.register"],
                      "nodes": ["score", "evaluate", "register"]},
            "feedback": {"ops": [], "nodes": [], "kinds": ["FeedbackReport", "FailureReport"]},
        },
        "b": {
            "probe": {"ops": ["builtin.probe.design"], "nodes": ["probes", "holdout_probes"]},
            "source": {"ops": ["builtin.target.probe"], "nodes": ["source_obs"]},
            "hidden": {"ops": ["builtin.target.probe", "builtin.sysid.active_fit"], "nodes": ["hidden_obs", "holdout_obs", "fit"]},
            "diagnose": {"ops": ["builtin.sysid.compare"], "nodes": ["compare"]},
            "fit": {"ops": ["builtin.sysid.fit", "builtin.sysid.active_fit", "builtin.sysid.holdout",
                            "builtin.controller.tune"], "nodes": ["fit", "holdout", "ctrl_nominal", "ctrl_fit", "ctrl"]},
            "freeze": {"ops": ["builtin.candidate.freeze"], "nodes": ["freeze"]},
            "audit": {"ops": ["builtin.audit.evaluate"], "nodes": ["audit"]},
            "mock": {"ops": ["builtin.mock.rehearsal"], "nodes": ["mock"]},
            "real": {"ops": [], "nodes": [], "target": "real/cyberhand"},
        },
    },
    # 评测节点在管线中的角色（总览“修正前 / 修正后”、性能演进分组用）
    "eval_roles": {"eval_nominal": "before", "eval_fit": "after", "evaluate": "pipeline_a", "score": "pipeline_a_single"},
    # 管线 B 独立验收：协议任务与默认验收环境（builtin.audit.evaluate 的 audit_target 默认值）
    "audit_task": "T0", "audit_target": "audit/finger-a1",
    "real_target": "real/cyberhand",
    # 模型留出检验的算法（实验摘要的 holdout_code_version 只按它的代码版本序号给出）
    "holdout_algorithm": "builtin.sysid.holdout",
    # 多种子控制评测的算法（“评测代码第 N 版”的当前版本按它给出）
    "eval_algorithm": "builtin.bench.evaluate",
}
