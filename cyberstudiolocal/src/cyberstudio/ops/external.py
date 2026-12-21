"""外部算法适配器：团队在自己的仓库开发，平台按 AlgorithmManifest 调用。

- Python 入口 `module:function`：函数签名 fn(ctx: OpContext)，与内置算子相同；
- 子进程入口 `cmd:<命令行>`：平台写 input.json（输入产物的只读路径 + 配置 + 种子），
  调用命令 `<命令行> --input <input.json>`，读取 out/outputs.json 登记产物、指标与事件（按 dedupe 键去重）。
- 执行环境：清单写 `runtime.env = <名字>` 时，命令里的 `python` 换成该环境登记的解释器，并把它登记的搜索路径加进
  PYTHONPATH。名字到解释器的对应关系存在本机实验库里（`cyber --as platform runtime set`），清单不含机器相关的路径。
- 执行环境登记了主机（host）时，作业在那台主机上后台运行，平台轮询进度、响应取消，结束后取回输出（见 jobs.py）。
  同一份清单在这台机器上本地跑、在那台机器上发到 GPU 主机跑，只取决于各自怎么登记这个环境。
- 子进程看得到哪些环境变量，由 jobenv.py 的白名单定，不继承平台进程的环境。
"""
from __future__ import annotations

import importlib
import json
import os
import shlex
import sys
import sysconfig
from pathlib import Path

from ..config import SOURCE_ROOT
from ..schemas import SCHEMAS, validate_doc
from . import jobs
from .common import OpContext, OpFailure, adapter_event
from .jobenv import JobEnv, runtime_env

# 平台自己定义了协议的产物类型（如 RobotReference、EvaluationReport）：这类输出必须带 schema_version 并通过校验。
# 其余类型是实现方自己的格式，平台按不透明内容登记，只记录它声明的 schema_version。
PROTOCOL_KINDS = {name.split(".v")[0] for name in SCHEMAS}


def _base_dir(ctx: OpContext) -> Path | None:
    """这个实现登记时所在的目录（清单的目录）。早先登记、没有记下目录的实现返回 None。"""
    from ..registry import base_dir_of
    return base_dir_of(ctx.store, ctx.algo_ref)


def call_python(entrypoint: str, ctx: OpContext) -> None:
    """执行的必须是登记的那一份代码。两个算法的模块可以同名（各在各的目录里），同一个进程里也可能留着升版本之前的内容，
    所以进来时把要用的模块重新加载，跑完把从清单目录加载的模块清掉，不留给下一个算法。"""
    from ..registry import code_paths_of
    mod_name, _, fn_name = entrypoint.partition(":")
    owner, base, registered = ctx.manifest.get("owner", ""), _base_dir(ctx), set(code_paths_of(ctx.store, ctx.algo_ref))
    for name, f in [(n, _file_of(m)) for n, m in sys.modules.items()]:
        if f in registered or (name == mod_name or name.startswith(mod_name + ".")) and f and not f.startswith(_INSTALLED):
            del sys.modules[name]
    path, loaded = list(sys.path), set(sys.modules)
    sys.path[:0] = [str(r) for r in (base, SOURCE_ROOT) if r]      # 清单所在目录优先；源码检出里再加仓库根目录（research.* 候选）
    importlib.invalidate_caches()
    try:
        try:
            mod = importlib.import_module(mod_name)
            fn = getattr(mod, fn_name)
        except (ImportError, AttributeError) as e:
            raise OpFailure("invalid_input", f"无法加载入口 {entrypoint}: {e}", return_to=owner)
        if os.path.realpath(_file_of(mod)) not in registered:
            raise OpFailure("integrity", f"入口 {entrypoint} 加载到的是 {_file_of(mod)}，不是登记的文件：换一个不重名的模块名",
                            return_to=owner)
        fn(ctx)
    finally:
        sys.path[:] = path
        for name in set(sys.modules) - loaded:
            rel = name.replace(".", "/")
            if base and not name.startswith("cyberstudio") and os.path.realpath(_file_of(sys.modules[name])) in {
                    str(base / f"{rel}.py"), str(base / rel / "__init__.py")}:
                del sys.modules[name]


_INSTALLED = tuple({sysconfig.get_path(k) + os.sep for k in ("stdlib", "platstdlib", "purelib", "platlib")})      # 装着的包不能重新加载


def _file_of(mod) -> str:
    """模块的文件。直接看 __dict__：有的模块一取属性就会触发导入。"""
    return getattr(mod, "__dict__", {}).get("__file__") or ""


def _runtime(ctx: OpContext) -> dict | None:
    """清单声明的执行环境 → 本机登记的内容（解释器、搜索路径、主机等）。没有声明时返回 None，用平台自己的解释器。"""
    name = (ctx.manifest.get("runtime") or {}).get("env") or ""
    if not name:
        return None
    env = runtime_env(ctx.store, name)
    if not env:
        raise OpFailure("invalid_input", f"执行环境 {name!r} 没有在本机登记："
                                         f"cyber --as platform runtime set {name} --python <解释器路径>",
                        [{"field": "runtime.env", "message": "未登记", "got": name}], return_to="platform")
    if not env.get("host") and not Path(env["python"]).exists():
        raise OpFailure("invalid_input", f"执行环境 {name!r} 登记的解释器不存在：{env['python']}",
                        [{"field": "runtime.env", "message": "解释器不存在", "got": env["python"]}], return_to="platform")
    return env | {"name": name}


def call_subprocess(entrypoint: str, ctx: OpContext) -> None:
    cmd = shlex.split(entrypoint[len("cmd:"):].strip())
    rt = _runtime(ctx)
    remote = bool(ctx.job or rt and rt.get("host"))      # 有要接回来的作业，就不看执行环境现在登记在哪台主机
    ctx.adapter = "cmd-remote" if remote else "cmd"
    if cmd and cmd[0] in ("python", "python3"):
        cmd[0] = rt["python"] if rt else sys.executable
    work = ctx.store.run_dir(ctx.run_id) / "work" / f"{ctx.node}-a{ctx.attempt}"
    out_dir = work / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    inputs = {}
    for name, aid in ctx.inputs.items():
        if not aid:
            continue
        a = ctx.art(name)
        inputs[name] = {"artifact_id": aid, "kind": a["kind"], "content_schema": a["content_schema"],
                        "media_type": a["media_type"], "sha256": a["sha256"],
                        "path": str(ctx.store.cas.path_for(a["sha256"]))}
    spec = {"schema_version": "AdapterInput.v1", "run_id": ctx.run_id, "attempt": ctx.attempt, "node": ctx.node,
            "seed": ctx.seed, "config": ctx.config, "inputs": inputs, "output_dir": str(out_dir),
            "declared_outputs": ctx.manifest.get("outputs", {})}
    (work / "input.json").write_text(json.dumps(spec, ensure_ascii=False, indent=2))
    env = JobEnv(ctx, rt)
    timeout = float(ctx.manifest.get("timeout_s", 3600))
    try:
        if remote:
            rc = jobs.run_remote(ctx, cmd, env_spec=rt, work=work, out_dir=out_dir, spec=spec, timeout=timeout, env=env)
        else:
            # 工作目录：清单所在目录。早先登记、没有记下目录的实现沿用旧约定（源码检出的仓库根目录）
            cwd = _base_dir(ctx) or SOURCE_ROOT or work
            rc = jobs.run_local(ctx, cmd + ["--input", str(work / "input.json")], cwd=cwd, env=env, work=work,
                                out_dir=out_dir, timeout=timeout)
    finally:
        env.mask.tidy(out_dir)           # 下面登记的摘要、指标、事件都取自 outputs.json：先打码
    if rc != 0:
        err = (work / "stderr.log").read_text(errors="replace") if (work / "stderr.log").exists() else ""
        raise OpFailure("op_error", f"外部适配器退出码 {rc}: {err.strip()[-400:]}",
                        return_to=ctx.manifest.get("owner", ""))
    res_path = out_dir / "outputs.json"
    if not res_path.exists():
        raise OpFailure("op_error", "外部适配器未写出 out/outputs.json", return_to=ctx.manifest.get("owner", ""))
    res = json.loads(res_path.read_text())
    for ev in res.get("events", []):
        type_, payload = adapter_event(str(ev.get("type") or "log"), ev.get("payload") or {})
        ctx.store.add_event(ctx.run_id, ctx.attempt, type_, ctx.node, payload,
                            dedupe_key=f"{ctx.run_id}:{ctx.attempt}:{ctx.node}:ext{ev.get('seq')}")
    declared = ctx.manifest.get("outputs", {})
    missing = [n for n in declared if n not in res.get("outputs", {})]
    if missing:
        raise OpFailure("invalid_input", "外部适配器缺少声明的输出", [{"field": "outputs", "missing": missing}],
                        return_to=ctx.manifest.get("owner", ""))
    ev_kind = res.get("evidence_kind") or ctx.manifest.get("evidence_kind") or "fixture"
    for name, o in res["outputs"].items():
        allowed = set(str(declared.get(name, "")).split("|"))
        if name not in declared or o.get("kind", declared.get(name)) not in allowed:
            raise OpFailure("denied", f"外部适配器输出 {name} 的类型 {o.get('kind')} 与清单声明不一致",
                            return_to=ctx.manifest.get("owner", ""))
        kind = o.get("kind", declared.get(name, "Artifact"))
        p = out_dir / o["path"]
        data = p.read_bytes()
        mt = o.get("media_type", "application/json")
        if mt == "application/json":
            doc = json.loads(data)
            sv = doc.get("schema_version") if isinstance(doc, dict) else None
            if kind in PROTOCOL_KINDS and not sv:
                raise OpFailure("invalid_input", f"输出 {name} 的类型 {kind} 有平台协议，必须带 schema_version",
                                [{"field": f"outputs.{name}.schema_version", "message": "缺失"}],
                                return_to=ctx.manifest.get("owner", ""))
            if sv and (sv in SCHEMAS or kind in PROTOCOL_KINDS):
                _, errs = validate_doc(doc)
                if errs:
                    raise OpFailure("invalid_input", env.mask.text(f"输出 {name} 未通过 {sv} 校验"), env.mask.deep(errs),
                                    return_to=ctx.manifest.get("owner", ""))
            ctx.put(name, kind, doc, evidence_kind=ev_kind, content_schema=env.mask.deep(sv) or "", summary=o.get("summary"))
        else:
            ctx.put(name, kind, data, evidence_kind=ev_kind, media_type=mt, summary=o.get("summary"))
    for k, v in res.get("metrics", {}).items():
        ctx.metric(k, v)
    for k, v in (res.get("metric_units") or {}).items():
        if k in ctx.metrics:
            ctx.metric_units[k] = str(v)
