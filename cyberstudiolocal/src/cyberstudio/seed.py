"""`cyber init`：幂等初始化实验库、vault、内置算法与名义 Twin；任务协议、隐藏/审计目标等由各份内容自己登记。"""
from __future__ import annotations

import os
import secrets
from pathlib import Path

from . import content
from .config import vault_dir
from .ids import utcnow
from .physics import TEMPLATES
from .registry import ensure_builtins


def ensure_tokens() -> dict[str, str]:
    d = vault_dir() / "tokens"
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(vault_dir(), 0o700)
    out = {}
    for role in ("platform", "auditor", "owner"):
        p = d / f"{role}.token"
        if not p.exists():
            p.write_text(secrets.token_urlsafe(24))
            os.chmod(p, 0o600)
        out[role] = str(p)
    return out


def nominal_twin(store, template_id: str, by: str = "platform") -> str:
    ref = f"twin/{template_id}"
    if store.get_ref(ref):
        return store.get_ref(ref)["artifact_id"]
    tpl = TEMPLATES[template_id]
    spec = {"schema_version": "TwinSpec.v1", "template": template_id, "label": f"{template_id}/nominal",
            "params": tpl.nominal(), "parent": None, "origin": "nominal",
            "fit_summary": {}, "notes": "机械先验名义值（CAD/经验）；隐藏目标与之存在未知偏差",
            "pending": [{"field": "params", "owner": "机械团队",
                         "question": "实物传动比、绳路、张力/行程边界、电机与传感器映射"}]}
    env = store.put_artifact(kind="TwinSpec", payload=spec, run_id="", attempt=0, node="seed", output_name=ref,
                             evidence_kind=tpl.evidence_kind, content_schema="TwinSpec.v1",
                             provenance={"algorithm": "seed@1", "evidence_kind": tpl.evidence_kind, "principal": by},
                             summary={"label": spec["label"], "origin": "nominal", "params": spec["params"]},
                             emit_event=False)
    store.set_ref(ref, env["artifact_id"], by, "名义模型（init）")
    return env["artifact_id"]


def record_credentials(store) -> None:
    """首次初始化时把 vault 路径与角色令牌摘要登记进实验库；之后认证只认这些摘要（不随调用方环境改变）。"""
    from .config import token_hash
    if not store.meta("vault_path"):
        store.meta("vault_path", str(vault_dir()))
    vault = Path(store.meta("vault_path"))
    for role in ("platform", "auditor", "owner"):
        key = f"token_sha256:{role}"
        if store.meta(key):
            continue
        p = vault / "tokens" / f"{role}.token"
        if p.exists():
            store.meta(key, token_hash(p.read_text().strip()))


def init(store, *, by: str = "platform", seed: int | None = None) -> dict:
    tokens = ensure_tokens()
    record_credentials(store)
    changed = ensure_builtins(store, by)
    twins = {tid: nominal_twin(store, tid, by) for tid in TEMPLATES}
    added = {"tasks_added": [], "targets_added": []}
    for step in content.INIT:
        for k, v in (step(store, by=by, seed=seed) or {}).items():
            added[k] = added.get(k, []) + v
    if not store.meta("initialized_at"):
        store.meta("initialized_at", utcnow())
    return {"home": str(store.home), "vault": str(vault_dir()), "tokens": tokens, "builtins_registered": changed,
            "twins": twins, **added}
