"""目标适配器（S05 Target Adapter）：Source / Hidden Target / Independent Audit / Mock Hardware / Real。

- Source：可读、可版本化修改的开发仿真；返回全部（含特权）观测，可渲染画面。
- Hidden：参数真值、噪声种子只存在于 vault；按预算受理探测/评测，只返回契约允许的观测；
  每次实际调用都扣预算，余额不足时拒绝并记账；创建时公开参数承诺摘要。
- Audit：只受理 auditor 角色、只评测已冻结候选；向科研端只给汇总，逐例明细仅 auditor 可读。
- Mock：硬件协议替身（能力发现、时钟、超时、中止、日志回收），只产生接口证据。
- Real：真机到位前一律 unavailable。
"""
from __future__ import annotations

import json
import os
import secrets
from pathlib import Path

import numpy as np

from .config import Principal, vault_dir
from .ids import digest, utcnow
from .physics import SensorModel, get_template
from .physics.probes import generate, validate_probe
from .schemas import ChannelSpec, ProbeSpec, TargetCapabilities
from .security import PermissionDenied, check

DEFAULT_SENSOR = {"noise_std": 0.003, "quantization": float(2 * np.pi / 4096)}
RESEARCH_ALLOWANCE = {"hidden_probes": 400.0, "hidden_episodes": 400.0}


class TargetError(Exception):
    def __init__(self, category: str, message: str, fields: list | None = None, return_to: str = ""):
        self.category, self.message, self.fields, self.return_to = category, message, fields or [], return_to
        super().__init__(message)


# ---------------------------------------------------------------- vault

def _vault_path(target_id: str, store=None) -> Path:
    from .config import recorded_vault
    return recorded_vault(store) / "targets" / (target_id.replace("/", "__") + ".json")


def _write_secret(target_id: str, secret: dict, store=None) -> None:
    p = _vault_path(target_id, store)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(secret, indent=2, ensure_ascii=False))
    os.chmod(tmp, 0o600)
    os.replace(tmp, p)


def _load_secret(target_id: str, store=None) -> dict:
    """从登记的 vault 读取秘密，并核对创建时公开的承诺摘要：被替换或篡改的秘密一律拒绝使用。"""
    p = _vault_path(target_id, store)
    if not p.exists():
        raise TargetError("unavailable", f"目标 {target_id} 的 vault 记录缺失（隐藏/审计服务未初始化或不可达）")
    secret = json.loads(p.read_text())
    if store is not None:
        t = store.target(target_id)
        if t is None or not t.get("commitment") or digest(secret) != t["commitment"]:
            raise TargetError("integrity", f"目标 {target_id} 的秘密与公开承诺摘要不符（vault 被替换或篡改），拒绝使用")
    return secret


def _sample_hidden_params(template_id: str, rng: np.random.Generator) -> dict:
    """模板自己有抽法就用它的，没有就在先验范围里均匀地抽。"""
    tpl = get_template(template_id)
    if tpl.sample_hidden is not None:
        return tpl.sample_hidden(rng)
    return {s.name: float(rng.uniform(*s.range)) if s.scale == "linear"
            else float(np.exp(rng.uniform(np.log(s.range[0]), np.log(s.range[1])))) for s in tpl.param_specs}


def capabilities(target_id: str, role: str, template_id: str, status: str, commitment: str = "",
                 notes: str = "") -> dict:
    tpl = get_template(template_id)
    cmds = [ChannelSpec(name=a, units="rad", rate_hz=100.0, range=list(tpl.command_limits[a]), max_rate=12.0)
            for a in tpl.actuators]
    obs = [ChannelSpec(name=f"q_{j}", units="rad", rate_hz=100.0,
                       resolution=DEFAULT_SENSOR["quantization"] if role != "source" else None) for j in tpl.joints]
    priv = ["q_true", "qd", "act_force", "tip", "qpos_full", "params", "render"] if role == "source" else []
    caps = TargetCapabilities(
        target_id=target_id, role=role, status=status, template=template_id, commands=cmds, observations=obs,
        privileged_observations=priv, max_probe_s=8.0,
        budget_resources=["hidden_probes", "hidden_episodes"] if role == "hidden" else [],
        commitment=commitment, evidence_kind="real" if role == "real" else ("mock" if role == "mock" else tpl.evidence_kind),
        notes=notes)
    return caps.model_dump(mode="json")


def create_hidden(store, target_id: str, template_id: str, *, role: str = "hidden", seed: int | None = None,
                  base_secret_of: str | None = None, perturb: dict | None = None, sensor: dict | None = None,
                  by: str = "platform", allowance: dict | None = None) -> dict:
    """生成隐藏参数并写入 vault，只把承诺摘要与公开能力登记到实验库。"""
    seed = seed if seed is not None else secrets.randbits(48)
    rng = np.random.default_rng(seed)
    if base_secret_of:
        params = dict(_load_secret(base_secret_of, store)["params"])
    else:
        params = _sample_hidden_params(template_id, rng)
    tpl = get_template(template_id)
    for k, op in (perturb or {}).items():
        lo, hi = tpl.spec(k).range
        v = params[k] * op["scale"] if "scale" in op else params[k] + op.get("add", 0.0)
        params[k] = float(np.clip(v, lo, hi))
    secret = {"target_id": target_id, "role": role, "template": template_id, "params": params,
              "sensor": sensor or DEFAULT_SENSOR, "noise_seed": int(rng.integers(0, 2 ** 31)),
              "eval_seeds": [int(x) for x in rng.integers(1000, 9999, size=3)],
              "perturbation": perturb or {}, "base": base_secret_of, "created_at": utcnow()}
    _write_secret(target_id, secret, store)
    commitment = digest(secret)
    notes = {"hidden": "预算内探测；只返回关节编码器读数与指令回执", "audit": "独立保留环境；只受理冻结候选"}[role]
    store.put_target(target_id, role, template_id, "available" if role == "hidden" else "sealed", commitment,
                     capabilities(target_id, role, template_id, "available" if role == "hidden" else "sealed",
                                  commitment, notes), notes)
    if role == "hidden" and not base_secret_of:      # 派生目标不单独发额度，扣基目标的账本
        for res, amt in (allowance or RESEARCH_ALLOWANCE).items():
            store.ensure_ledger(f"target:{target_id}/research:{res}", f"target:{target_id}", res, amt, by,
                                "科研会话共享额度")
            store.ensure_ledger(f"target:{target_id}/platform:{res}", f"target:{target_id}", res, 100000.0, by,
                                "平台组额度")
    return {"target_id": target_id, "commitment": commitment}


# ---------------------------------------------------------------- budget

def _scope(principal: Principal) -> str:
    return "platform" if principal.role == "platform" else "research"


def budget_root(store, target_id: str) -> str:
    """派生目标（如扰动族）与其基目标共用隐藏参数，必须共用同一份探测/评测额度，否则可经已知变换绕过预算。"""
    seen, cur = set(), target_id
    while cur not in seen:
        seen.add(cur)
        try:
            base = _load_secret(cur, store).get("base")
        except TargetError:
            break
        if not base:
            break
        cur = base
    return cur


def consume(store, principal: Principal, target_id: str, resource: str, amount: float, *, run_id: str,
            node: str, idem: str, reason: str) -> dict:
    root = budget_root(store, target_id)
    items = [(f"target:{root}/{_scope(principal)}:{resource}", amount)]
    run_led = f"run:{run_id}:{resource}"
    if store.ledger(run_led):
        items.insert(0, (run_led, amount))
    ok, short_l, remaining = store.debit_many(items, run_id=run_id, node=node, principal=principal.name,
                                              reason=reason, idem=idem)
    if short_l == "__duplicate__":
        store.log_access(principal, f"target.{resource}", target_id, False, f"重复的请求键 {idem}")
        raise TargetError("integrity", f"重复的{reason}请求（{idem}）：同一尝试内不允许重新采样")
    if not ok:
        store.log_access(principal, f"target.{resource}", target_id, False, f"预算不足：{short_l}")
        raise TargetError("budget_exhausted", f"预算已用尽（{short_l}），本次{reason}被拒绝并记账",
                          [{"field": "budget", "ledger": short_l, "remaining": remaining.get(short_l)}])
    return {"ledgers": remaining, "debited": amount, "resource": resource}


def _nonce(store, target_id: str) -> int:
    key = f"nonce:{target_id}"
    with store.tx():
        cur = int(store.meta(key) or 0) + 1
        store.meta(key, str(cur))
    return cur


# ---------------------------------------------------------------- probe / episode

def probe_source(template_id: str, params: dict, probe: ProbeSpec, cancel=None) -> dict:
    tpl = get_template(template_id)
    errs = validate_probe(probe, tpl.actuators, tpl.command_limits)
    if errs:
        raise TargetError("invalid_input", "探测未通过安全校验", errs, return_to="research")
    cmd = generate(probe, tpl.actuators)
    q0 = np.array([probe.q0[a] for a in tpl.actuators])
    r = tpl.simulate(params, q0_cmd=q0, duration_s=probe.duration_s, rate_hz=probe.rate_hz, settle_s=probe.settle_s,
                     cmd=cmd, cancel=cancel)
    out = r.arrays(privileged=True)
    out["q_obs"] = r.q_true  # Source 无传感噪声；如需可在实验中声明传感模型
    return out


def probe_hidden(store, principal: Principal, target_id: str, probe: ProbeSpec, *, run_id: str, node: str,
                 attempt: int, index: int, cancel=None) -> tuple[dict, dict]:
    check(store, principal, "target.hidden.probe", target_id)
    tinfo = store.target(target_id)
    if tinfo is None or tinfo["role"] != "hidden":
        raise TargetError("unavailable", f"{target_id} 不是可探测的隐藏目标")
    secret = _load_secret(target_id, store)
    tpl = get_template(secret["template"])
    errs = validate_probe(probe, tpl.actuators, tpl.command_limits)
    if errs:
        raise TargetError("invalid_input", "探测未通过目标侧安全校验", errs, return_to="research")
    receipt = consume(store, principal, target_id, "hidden_probes", 1.0, run_id=run_id, node=node,
                      idem=f"{run_id}:{attempt}:{node}:probe{index}", reason=f"探测 {probe.probe_id}")
    rng = np.random.default_rng([secret["noise_seed"], _nonce(store, target_id)])
    cmd = generate(probe, tpl.actuators)
    q0 = np.array([probe.q0[a] for a in tpl.actuators])
    r = tpl.simulate(secret["params"], q0_cmd=q0, duration_s=probe.duration_s, rate_hz=probe.rate_hz,
                     settle_s=probe.settle_s, cmd=cmd, sensor=SensorModel(**{k: v for k, v in secret["sensor"].items()
                                                                            if k in ("noise_std", "quantization")}),
                     rng=rng, cancel=cancel)
    allowed = {"t": r.t, "cmd": r.cmd, "q_obs": r.q_obs}      # 契约允许的观测；特权量不出目标侧
    receipt |= {"target_id": target_id, "probe_id": probe.probe_id, "duration_s": probe.duration_s,
                "commitment": tinfo["commitment"], "at": utcnow()}
    return allowed, receipt


def episode_hidden(store, principal: Principal, target_id: str, controller_pkg: dict, reference: dict, *,
                   run_id: str, node: str, attempt: int, index: int, cancel=None) -> tuple[dict, dict]:
    check(store, principal, "target.hidden.episode", target_id)
    tinfo = store.target(target_id)
    if tinfo is None or tinfo["role"] != "hidden":
        raise TargetError("unavailable", f"{target_id} 不是隐藏目标")
    secret = _load_secret(target_id, store)
    tpl = get_template(secret["template"])
    if tpl.run_episode is None:
        raise TargetError("unavailable", f"模板 {tpl.template_id} 没有说怎么跑一个回合，不能在 {target_id} 上评测")
    receipt = consume(store, principal, target_id, "hidden_episodes", 1.0, run_id=run_id, node=node,
                      idem=f"{run_id}:{attempt}:{node}:ep{index}", reason=f"评测 episode {reference['reference_id']}")
    rng = np.random.default_rng([secret["noise_seed"], 7, _nonce(store, target_id)])
    vals = np.asarray(reference["values"], dtype=float)
    if not np.all(np.isfinite(vals)):
        raise TargetError("invalid_input", "参考含 NaN/Inf，目标侧拒绝执行", [{"field": "reference.values"}])
    traj = tpl.run_episode(tpl, secret["params"], controller_pkg, reference,
                           sensor=SensorModel(secret["sensor"]["noise_std"], secret["sensor"]["quantization"]),
                           rng=rng, cancel=cancel, safety=True)
    allowed = {k: traj[k] for k in ("t", "cmd", "q_obs", "reference")}
    return allowed, receipt | {"target_id": target_id, "commitment": tinfo["commitment"],
                               "safety_interventions": int(traj["safety_interventions"][0])}


def audit_secret_for(store, principal: Principal, audit_id: str) -> dict:
    """仅供 audit 算子在 auditor 身份下调用。"""
    check(store, principal, "target.audit.run", audit_id)
    tinfo = store.target(audit_id)
    if tinfo is None or tinfo["role"] != "audit":
        raise TargetError("unavailable", f"{audit_id} 不是审计环境")
    return _load_secret(audit_id, store) | {"commitment": tinfo["commitment"]}


def secret_for_platform_eval(store, principal: Principal, target_id: str) -> dict:
    """平台评测执行端（非科研）读取隐藏参数以批量执行评测 episode。科研身份不可调用。"""
    if principal.role not in ("platform", "auditor") or not principal.authenticated:
        store.log_access(principal, "vault.read", target_id, False, "仅评测执行端可加载隐藏参数")
        raise PermissionDenied("vault.read", principal, "仅评测执行端可加载隐藏参数")
    return _load_secret(target_id, store)
