"""算法登记：校验清单 → 返回不可变版本 ID；配置补丁按声明的类型/范围/权限做字段级校验。"""
from __future__ import annotations

import os
import shlex
from pathlib import Path

from pydantic import ValidationError

from . import content, ops
from .assets import AssetConflict
from .config import SOURCE_ROOT, Principal
from .ids import digest, sha256_bytes
from .ops import BUILTINS
from .ops.jobenv import runtime_env_digest
from .schemas import AlgorithmManifest, field_errors
from .security import check


def validate_manifest(doc: dict) -> tuple[AlgorithmManifest | None, list[dict]]:
    try:
        m = AlgorithmManifest.model_validate(doc)
    except ValidationError as e:
        return None, field_errors(e)
    errs = []
    ep = m.entrypoint
    if not (ep.startswith("cmd:") or (":" in ep and not ep.startswith("cmd"))):
        errs.append({"field": "entrypoint", "message": "需为 module:function 或 cmd:<命令行>", "got": ep})
    for name, spec in m.config.items():
        if spec.default is not None:
            e = _check_value(name, spec.model_dump(), spec.default)
            if e:
                errs.append(e | {"field": f"config.{name}.default"})
    return (m if not errs else None), errs


# 只有正式算法可以产出的产物类型：外部/科研算法若能伪造它们，就能冒充评测、审计或冻结记录
RESERVED_KINDS = {"AuditReport", "AuditDetail", "EvaluationReport", "FreezeManifest", "TaskSpec"}


def default_base_dir() -> Path:
    """登记时没有给出清单所在目录：源码检出里按仓库根目录解析相对路径（历史约定），装成包时按当前目录。"""
    return SOURCE_ROOT or Path.cwd()


def base_dir_of(store, algo_ref: str) -> Path | None:
    """登记时记下的清单所在目录。子进程入口在这里启动，进程内入口从这里导入模块。"""
    raw = _location(store, algo_ref).get("base_dir")
    return Path(raw) if raw else None


def _location(store, algo_ref: str) -> dict:
    aid, _, version = algo_ref.partition("@")
    return (store.asset("implementation", aid, version) or {}).get("location") or {}


def _entry_files(m: dict, base_dir: Path) -> list[str]:
    """入口在哪些文件里：Python 入口是模块的文件，子进程入口是命令行里点名的文件。"""
    ep = m["entrypoint"]
    if ep.startswith("cmd:"):
        return [str(p.resolve()) for p in (base_dir / word for word in shlex.split(ep[len("cmd:"):])) if os.path.isfile(p)]
    mod = ep.split(":")[0].replace(".", "/")
    roots = dict.fromkeys(r for r in (base_dir, SOURCE_ROOT) if r)
    found = [p for p in (r / x for r in roots for x in (f"{mod}.py", f"{mod}/__init__.py")) if os.path.isfile(p)]
    return [str(found[0].resolve())] if found else []


def _locate(m: dict, base_dir: Path) -> tuple[list[str], list[dict]]:
    """参与代码摘要的文件（绝对路径）与问题。登记时就要说得清代码在哪里，否则版本号担保不了内容，运行时也没法核对。"""
    declared = [str((base_dir / rel).resolve()) for rel in m.get("code_paths", [])]
    cmd = m["entrypoint"].startswith("cmd:")
    try:
        entry = _entry_files(m, base_dir)
    except ValueError as e:
        return [], [{"field": "entrypoint", "message": f"命令行写得不对：{e}", "got": m["entrypoint"]}]
    if cmd and not declared:
        return [], [{"field": "code_paths", "message": "子进程入口要写明 code_paths（代码摘要按这些文件算）", "got": []}]
    if not cmd and not entry:
        return [], [{"field": "entrypoint", "message": "找不到入口所在的文件：模块要在清单所在的目录里", "got": m["entrypoint"]}]
    missing = [p for p in declared if not os.path.isfile(p)]
    if missing:
        return [], [{"field": "code_paths", "message": "code_paths 中有不存在的文件", "got": missing[:5]}]
    left = [p for p in entry if declared and p not in declared]
    if left:
        return [], [{"field": "code_paths", "message": "code_paths 漏了" + ("命令行里点名的文件" if cmd else "入口所在的文件"), "got": left}]
    return declared or entry, []


def _digest_paths(paths: list[str]) -> str:
    parts = []
    for p in paths:
        try:
            parts.append(sha256_bytes(Path(p).read_bytes()))
        except OSError:
            parts.append("missing:" + p)
    return sha256_bytes("|".join(parts).encode()) if parts else ""


def code_paths_of(store, algo_ref: str) -> list[str]:
    """登记时记下的、参与代码摘要的文件（绝对路径）。进程内的内置实现没有这一项。"""
    return _location(store, algo_ref).get("code_paths") or []


def code_now(store, algo: dict) -> str | None:
    """实现自己的代码现在的摘要，运行前拿它和登记的核对。没有记下代码在哪里的（早先的登记）返回 None：没法核对。"""
    if algo["algorithm_id"] in BUILTINS:
        return ops.impl_digest(algo["algorithm_id"])
    paths = code_paths_of(store, algo["algo_ref"])
    return _digest_paths(paths) if paths else None


def register(store, principal: Principal, doc: dict, base_dir: Path | None = None) -> dict:
    m, errs = validate_manifest(doc)
    if errs:
        return {"ok": False, "errors": errs}
    ns = m.namespace
    check(store, principal, f"registry.register:{ns}", m.algorithm_id)
    if ns == "research" and principal.role == "researcher":
        sess = principal.session or "anon"
        if not m.algorithm_id.startswith(f"research.{sess}."):
            return {"ok": False, "errors": [{"field": "algorithm_id",
                                             "message": f"科研候选需登记在 research.{sess}.* 命名空间", "got": m.algorithm_id}]}
    md = m.model_dump(mode="json")
    if ns != "builtin" and m.algorithm_id not in BUILTINS:
        errs = []
        package = m.entrypoint.split(":")[0].split(".")[0] if not m.entrypoint.startswith("cmd:") else ""
        if package in content.PACKAGES:
            errs.append({"field": "entrypoint", "message": f"非正式算法不能直接包装平台内部实现（{package}.*）；"
                                                          "请在自己的模块中实现并通过 ctx/SDK 调用公开接口", "got": m.entrypoint})
        if m.evidence_kind == "real":
            errs.append({"field": "evidence_kind", "message": "真机证据只能由平台的 Real 适配器产生", "got": "real"})
        bad = sorted(set(m.outputs.values()) & RESERVED_KINDS)
        if bad:
            errs.append({"field": "outputs", "message": f"保留给正式算法的产物类型 {bad}", "got": bad})
        if errs:
            return {"ok": False, "errors": errs}
    if m.algorithm_id in BUILTINS:
        return {"ok": False, "errors": [{"field": "algorithm_id", "message": "这是平台自带的内置实现，内容随程序走，不能另外登记；"
                                                                             "请换一个自己的标识", "got": m.algorithm_id}]}
    explicit_base = base_dir is not None
    base_dir = (base_dir or default_base_dir()).resolve()
    if ns == "builtin" and not m.entrypoint.startswith("cmd:"):
        # 平台登记的正式实现（例如运行在另一个解释器环境里的评测）只能走子进程入口
        return {"ok": False, "errors": [{"field": "entrypoint", "message": "登记到 builtin.* 的外部实现必须使用 cmd: 子进程入口",
                                         "got": m.entrypoint}]}
    paths, errs = _locate(md, base_dir)
    if errs:
        return {"ok": False, "errors": errs}
    msha, cdig = digest(md), _digest_paths(paths)
    existing = store.algorithm(m.ref)
    if existing and existing["manifest_sha"] == msha and existing["code_digest"] != cdig:
        return {"ok": False, "errors": [{"field": "code_paths", "message": "代码已变化但版本号未变；请升级版本号",
                                         "got": cdig[:12]}]}
    location = {"code_paths": paths} | ({"base_dir": str(base_dir)} if explicit_base else {})
    try:
        ref = store.put_algorithm(md, msha, cdig, principal.name, location=location)
    except AssetConflict as e:
        return {"ok": False, "errors": [{"field": "version", "message": str(e), "got": m.version}]}
    return {"ok": True, "algo_ref": ref, "version_id": f"{ref}#{msha[:10]}", "manifest_sha": msha,
            "code_digest": cdig, "pending": md.get("pending", [])}


def ensure_builtins(store, by: str = "platform") -> list[str]:
    """登记这份程序带的内置实现与核心构建，返回新登记的版本。内容变了、版本号没变的，一个也不登记，报 AssetConflict。"""
    new, changed = [], []
    with store.tx():
        for aid, entry in BUILTINS.items():
            md = AlgorithmManifest.model_validate(entry["manifest"]).model_dump(mode="json")
            ref = f"{aid}@{md['version']}"
            known = store.algorithm(ref) is not None
            try:
                store.put_algorithm(md, digest(md), ops.impl_digest(aid), by)
            except AssetConflict:
                changed.append(ref)
            else:
                new += [] if known else [ref]
        if changed:
            raise AssetConflict(f"这些内置实现的内容变了，版本号没有变，没有登记：{'、'.join(changed)}。"
                                "请在带它们的内容包里升版本号")
        store.add_core_build(ops.core_build(), ops.core_files(), by)
    return new


# ---------------------------------------------------------------------- 取用
def load(store, algo_ref: str) -> dict | None:
    """登记的实现，加上它靠什么执行：在平台进程里执行的，是平台的核心构建 core_build；子进程实现，是平台里负责起作业的代码
    adapter_build 与执行环境登记的摘要 runtime_digest（没有点名执行环境就是空）。

    规划、执行、缓存键、来源记录与显示都从这里取摘要，所以是同一份。不点名版本时：内置实现用这份程序带的版本，
    别的用最新的（Store.latest）。"""
    if "@" not in algo_ref and algo_ref in BUILTINS:
        algo_ref = f"{algo_ref}@{BUILTINS[algo_ref]['manifest']['version']}"
    row = store.algorithm(algo_ref)
    if row is None:
        return None
    if in_process(row):
        return row | {"core_build": ops.core_build(), "adapter_build": "", "runtime_digest": ""}
    env = (row["manifest"].get("runtime") or {}).get("env") or ""
    return row | {"core_build": "", "adapter_build": ops.adapter_build(),
                  "runtime_digest": runtime_env_digest(store, env) if env else ""}


def current(store) -> list[dict]:
    """每个实现不点名版本时会用的那一个，没有能用的就不列。"""
    rows = (load(store, aid) for aid in dict.fromkeys(a["algorithm_id"] for a in store.algorithms()))
    return [r for r in rows if r and r["status"] == "active"]


def in_process(algo: dict) -> bool:
    """在平台自己的进程里执行（内置实现、Python 入口）：结果也取决于平台的代码。"""
    return algo["algorithm_id"] in BUILTINS or not algo["manifest"].get("entrypoint", "").startswith("cmd:")


def gone(algo: dict) -> str:
    """这个版本的代码还在不在：内置实现只有这份程序带的那一版，别的版本只剩登记记录。在就返回空串，否则返回说明。"""
    own = BUILTINS.get(algo["algorithm_id"])
    if own is None and algo["manifest"].get("entrypoint", "").startswith("builtin:"):
        return f"这份程序里没有 {algo['algorithm_id']}：带它的内容没有加载（cyber doctor 会说为什么）"
    if own is None or own["manifest"]["version"] == algo["version"]:
        return ""
    return (f"{algo['algo_ref']} 的代码已经不在了：这份程序带的是 {own['manifest']['version']}。"
            f"规格里写明 {algo['algorithm_id']}@{own['manifest']['version']}，或做一次完整运行")


def resolve(store, op_ref: str) -> dict:
    row = load(store, op_ref)
    if row is None:
        raise KeyError(f"算法未登记或已禁用：{op_ref}" + ("（内置实现由平台身份执行 cyber init 登记）"
                                                  if op_ref.partition("@")[0] in BUILTINS else ""))
    if row.get("status") != "active":
        raise KeyError(f"算法 {row['algo_ref']} 状态为 {row['status']}（已禁用）")
    return row


def code_id(record: dict) -> str:
    """代码版本的短标识，显示用：来源记录或登记行里的实现内容，加上核心构建。哪个变了都算另一版代码。"""
    code, core = record.get("code_digest") or "", record.get("core_build") or ""
    return digest([code, core])[:12] if core else code[:12]


def _check_value(name: str, spec: dict, v) -> dict | None:
    t = spec["type"]
    if v is None:
        return None
    ok = {"number": isinstance(v, (int, float)) and not isinstance(v, bool),
          "integer": isinstance(v, int) and not isinstance(v, bool),
          "string": isinstance(v, str), "boolean": isinstance(v, bool), "array": isinstance(v, list),
          "object": isinstance(v, dict), "enum": True}[t]
    if not ok:
        return {"field": f"config.{name}", "message": f"类型应为 {t}", "got": v}
    if t == "enum" and v not in (spec.get("choices") or []):
        return {"field": f"config.{name}", "message": f"取值应在 {spec.get('choices')}", "got": v}
    rng = spec.get("range")
    if rng and t in ("number", "integer") and not (rng[0] <= v <= rng[1]):
        return {"field": f"config.{name}", "message": f"越界：允许范围 [{rng[0]}, {rng[1]}] {spec.get('unit', '')}",
                "got": v}
    return None


def check_config(manifest: dict, config: dict, principal: Principal) -> tuple[dict, list[dict]]:
    schema = manifest.get("config", {})
    errs = []
    resolved = {k: s.get("default") for k, s in schema.items()}
    for k, v in (config or {}).items():
        if k not in schema:
            errs.append({"field": f"config.{k}", "message": f"未声明的配置项；可调项 {sorted(schema)}", "got": v})
            continue
        e = _check_value(k, schema[k], v)
        if e:
            errs.append(e)
            continue
        if v != schema[k].get("default") and principal.role not in schema[k].get("tunable_by", []):
            errs.append({"field": f"config.{k}", "message": f"角色 {principal.role} 无权修改（允许：{schema[k].get('tunable_by')}）",
                         "got": v, "owner": schema[k].get("owner", "")})
            continue
        resolved[k] = v
    return resolved, errs
