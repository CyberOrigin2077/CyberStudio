"""把 sim2sim 提供的能力登记到 CyberStudio，给出按能力提交运行的规格，以及它的命令行与面板。只在 CyberAgent 虚拟环境里导入。

这是平台的一个内容提供方（入口点组 cyberstudio.providers，见 cyberstudio/providers.py）：
`cyber provider list` 能看到它的现状，`cyber --as platform provider setup sim2sim` 执行登记；sim2sim 的代码更新后再执行一次，
刷新代码摘要。清单在 capabilities/*.json，里面只写执行环境的名字（runtime.env），解释器路径登记在本机实验库里。

`cyber sim2sim …`（cli）与面板的 #lab/sim2sim（panel，网页在 web/）也从这里接进平台。
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from . import paths

CAP_DIR = paths.PACKAGE_DIR / "capabilities"
SKILLS_DIR = paths.PACKAGE_DIR / "skills"
BASELINE_DIR = paths.PACKAGE_DIR / "baselines"
WEB_DIR = paths.PACKAGE_DIR / "web"
RUNTIME = "dex-supermimic"                   # 本机 CPU 环境：部署侧评测
REMOTE_RUNTIME = "dex-supermimic-gpu"        # 带 GPU 的执行环境（通常在另一台主机上）：训练
DEPLOY_EVAL = "builtin.sim2sim.reorient-deploy-eval"
TRAIN = "ext.dex-supermimic.train"
EXPORT = "ext.dex-supermimic.export"
# 适配器从环境里读的可选设置（adapters/cyber_ops.py、cyber_export.py）：平台进程里设了，就原样带给本机的作业
PASS_ENV = ("SIM2SIM_RUNS_DIR", "SIM2SIM_BUNDLE_ROOTS", "SIM2SIM_WORKERS", "MUJOCO_GL")
SETUP_CMD = "cyber --as platform provider setup sim2sim"

PROVIDER = {
    "title": "Wuji Hand 方块翻转（Dex-SuperMimic）",
    "summary": "公开参考手上的策略训练、导出与部署侧评测。平台的第一份真实验证内容，不是平台本身",
    "capabilities": ["s2s/policy-training", "s2s/policy-export", "s2s/policy-evaluation"],
    "options": {"upstream": "已有的上游检出目录（里面要有按 uv.lock 建好的 .venv）",
                "fetch": "写 1：联网拉取上游源码、公开权重并建环境（约数 GB，需要 uv 与 git）",
                "content": "一个目录，里面有冻结基线依赖的产物包（按运行编号命名的子目录）"},
}


def manifests() -> list[dict]:
    return [json.loads(p.read_text()) for p in sorted(CAP_DIR.glob("*.json"))]


def default_python() -> Path:
    return paths.upstream_python()


def _runtime(svc, name: str) -> dict | None:
    return {e["name"]: e for e in svc.runtime_envs()}.get(name)


def upstream_dir(svc) -> Path:
    """上游检出在哪：登记执行环境时记下的目录优先，否则是默认位置。"""
    rt = _runtime(svc, RUNTIME) or {}
    recorded = (rt.get("env") or {}).get("SIM2SIM_UPSTREAM")
    return Path(recorded) if recorded else paths.upstream()


def _baselines() -> list[dict]:
    return [json.loads(p.read_text()) for p in sorted(BASELINE_DIR.glob("*.json"))]


def status(svc) -> dict:
    """只读：这份内容现在能不能用，缺什么、怎么补。评测与导出需要前四项；训练另外需要带 GPU 的执行环境。"""
    store, checks = svc.store, []

    def add(name, ok, detail="", hint="", optional=False):
        checks.append({"name": name, "ok": bool(ok), "detail": detail, "hint": "" if ok else hint, "optional": optional})

    up = upstream_dir(svc)
    add("上游检出", (up / "uv.lock").is_file(), str(up),
        f"{SETUP_CMD} --opt upstream=<已有的检出目录>，或 --opt fetch=1（联网下载，约数 GB）")
    rt = _runtime(svc, RUNTIME)
    add(f"本机执行环境 {RUNTIME}", rt is not None and Path(rt["python"]).exists(),
        rt["python"] if rt else "未登记", SETUP_CMD)
    missing = [f"{d['algorithm_id']}@{d['version']}" for d in manifests()
               if store.algorithm(f"{d['algorithm_id']}@{d['version']}") is None]
    add("能力清单", not missing, "缺 " + "、".join(missing) if missing else f"{len(manifests())} 项已登记", SETUP_CMD)
    lacking = [f"s2s/{k}/{b['baseline_id']}" for b in _baselines() for k in ("baseline", "protocol", "policy")
               if store.get_ref(f"s2s/{k}/{b['baseline_id']}") is None]
    add("冻结基线与评测协议", not lacking,
        "缺 " + "、".join(lacking) if lacking else "、".join(b["baseline_id"] for b in _baselines()),
        f"{SETUP_CMD} --opt content=<含基线产物包的目录>")
    gpu = _runtime(svc, REMOTE_RUNTIME)
    add(f"训练用的执行环境 {REMOTE_RUNTIME}", gpu is not None,
        f"{gpu.get('host', '')}:{gpu.get('workdir', '')}" if gpu else "未登记（只影响训练）",
        "cyber --as platform sim2sim setup-remote <ssh 主机别名> <主机上的工作目录>", optional=True)
    return {"ready": all(c["ok"] for c in checks if not c["optional"]), "checks": checks}


def _fetch() -> dict:
    """联网拉取上游源码、公开权重并建环境（随包的脚本；固定的 commit 与摘要在脚本里核对）。输出直接显示在终端。"""
    import subprocess
    import sys
    dest = paths.third_party()
    dest.mkdir(parents=True, exist_ok=True)
    script = paths.PACKAGE_DIR / "upstream" / "fetch_dex_supermimic.sh"
    rc = subprocess.run(["bash", str(script), str(dest)], stdout=sys.stderr).returncode
    if rc != 0:
        raise RuntimeError(f"拉取上游失败（退出码 {rc}），见上面的输出")
    return {"dest": str(dest)}


def _ensure_runtime(svc, upstream: Path | None) -> dict:
    """本机执行环境：已登记且没有指定新的检出目录就保留（旧登记里没有要透传的变量名，补上）；否则在检出里的解释器存在时登记。
    搜索路径只含 sim2sim（见 paths.pythonpath），数据根目录与检出位置通过环境变量交给上游解释器。"""
    cur = _runtime(svc, RUNTIME)
    if cur and upstream is None:
        lacking = [n for n in PASS_ENV if n not in cur["pass_env"]]
        if lacking and not cur.get("host"):
            try:
                return svc.set_runtime_env(RUNTIME, cur["python"], cur["pythonpath"], cur.get("note", ""), env=cur["env"],
                                           pass_env=cur["pass_env"] + lacking, secret_env=cur["secret_env"]) | {"action": "updated"}
            except ValueError:               # 人改过、照现在的规矩登记不回去的，不动它
                pass
        return cur | {"action": "kept"}
    up = upstream or paths.upstream()
    py = (up / ".venv" / "bin" / "python") if upstream else default_python()
    if not py.exists():
        return {"name": RUNTIME, "action": "missing", "python": "",
                "hint": f"{SETUP_CMD} --opt upstream=<已有的检出目录>，或 --opt fetch=1（联网下载，约数 GB）"}
    return svc.set_runtime_env(RUNTIME, py, [str(paths.ensure_pythonpath())],
                               env={"SIM2SIM_ROOT": str(paths.root()), "SIM2SIM_UPSTREAM": str(up)}, pass_env=PASS_ENV,
                               note="Dex-SuperMimic 上游锁定环境（MuJoCo 版本与训练时一致）") | {"action": "set"}


def _install_content(svc, src: Path) -> list[dict]:
    """把冻结基线依赖的产物包从 src 复制到本机的产物包目录、导入实验库，并登记基线。已有的不重复做。
    评测要用到模型包与策略导出包；参考运行的包可有可无（基线文件里已经带着逐回合的参考结果）。"""
    import shutil

    from .integrate import baseline_register, import_bundle, manifest_artifact
    if not src.is_dir():
        raise FileNotFoundError(f"没有这个目录：{src}")
    dest, out = paths.runs(), []
    dest.mkdir(parents=True, exist_ok=True)
    for doc in _baselines():
        bid = doc["baseline_id"]
        wanted = [(doc["model"]["bundle"], True), (doc["policy"]["export_bundle"], True),
                  (doc["reference"]["deploy_run"], False)]
        missing = []
        for rid, required in wanted:
            if not (dest / rid / "manifest.json").exists():
                if not (src / rid / "manifest.json").exists():
                    if required:
                        missing.append(rid)
                    continue
                shutil.copytree(src / rid, dest / rid)
            if not manifest_artifact(svc.store, rid):
                import_bundle(svc.store, svc.principal, dest / rid)
        if missing:
            out.append({"baseline": bid, "ok": False, "missing": missing})
            continue
        if svc.store.get_ref(f"s2s/baseline/{bid}") is None:
            baseline_register(svc.store, svc.principal, bid)
        out.append({"baseline": bid, "ok": True})
    return out


def setup(svc, upstream: str | None = None, fetch: str | bool | None = None, content: str | None = None, **unknown) -> dict:
    """svc：平台身份的 cyberstudio.service.Cyber。重复执行是安全的。

    默认只做登记：执行环境（检出里的解释器存在时）、全部清单、技能目录、命名引用。
    upstream 指到别处已有的检出；fetch 联网拉取上游；content 安装冻结基线依赖的产物包。后两个不会默认执行。"""
    if unknown:
        raise ValueError(f"不认识的选项：{sorted(unknown)}。可用的：{sorted(PROVIDER['options'])}")
    out: dict = {}
    if str(fetch or "").lower() in ("1", "true", "yes", "y"):
        out["fetch"] = _fetch()
    up = Path(upstream).expanduser().resolve() if upstream else None
    if up is not None and not (up / "uv.lock").is_file():
        raise FileNotFoundError(f"{up} 不像 Dex-SuperMimic 的检出（没有 uv.lock）")
    out["runtime"] = _ensure_runtime(svc, up)
    caps = []
    for doc in manifests():
        r = svc.register(doc, base_dir=CAP_DIR)
        caps.append({"algorithm_id": doc["algorithm_id"], "version": doc["version"], "capability": doc.get("capability", ""),
                     **{k: r.get(k) for k in ("ok", "algo_ref", "code_digest", "errors") if k in r}})
    out["capabilities"] = caps
    out["skills"] = svc.register_skills_dir("sim2sim", SKILLS_DIR) if SKILLS_DIR.is_dir() else None
    if content:
        out["content"] = _install_content(svc, Path(content).expanduser().resolve())
    out["refs"] = ensure_refs(svc)
    return out


def ensure_refs(svc) -> list[str]:
    """给每个已登记的冻结基线补两个命名引用，运行规格可以直接写 ref:<名字>，不必知道产物 id：
    s2s/protocol/<基线> → 评测协议（Source 产物包的清单）；s2s/policy/<基线> → 基线的策略导出包。"""
    from .integrate import manifest_artifact
    store, out = svc.store, []
    for r in store.refs("s2s/baseline/"):
        bid = r["name"].rsplit("/", 1)[1]
        bl = store.read_json(r["artifact_id"])
        for kind, run in (("protocol", (bl.get("model") or {}).get("bundle")), ("policy", (bl.get("policy") or {}).get("export_bundle"))):
            aid = manifest_artifact(store, run) if run else None
            if aid:
                store.set_ref(f"s2s/{kind}/{bid}", aid, svc.principal.name, reason=f"基线 {bid} 的{'评测协议' if kind == 'protocol' else '策略导出包'}")
                out.append(f"s2s/{kind}/{bid}")
    return out


def deploy_eval_spec(store, *, baseline_id: str = "wuji-reorient-v1", candidate_id: str | None = None,
                     policy_run: str | None = None, perturb: dict | None = None, obs_delay: int = 0, act_delay: int = 0,
                     limit: int | None = None, seed: int = 0) -> dict:
    """Deploy 评测的运行规格（RunSpec.v1）：协议取冻结基线登记的 Source 产物包，策略默认取基线的导出包，
    控制器默认是基线。名义条件下顺带与基线的参考结果逐回合比对。输入都以实验库里的产物引用，进入血缘与缓存键。"""
    from .integrate import baseline_get, candidate_get, manifest_artifact
    bl = baseline_get(store, baseline_id)
    if bl is None:
        raise KeyError(f"基线 {baseline_id} 还没有登记（cyber --as platform sim2sim baseline register {baseline_id}）")
    src_run, pol_run = bl["model"]["bundle"], policy_run or bl["policy"]["export_bundle"]
    arts = {"source": manifest_artifact(store, src_run), "policy": manifest_artifact(store, pol_run)}
    for name, run in (("source", src_run), ("policy", pol_run)):
        if not arts[name]:
            raise KeyError(f"产物包 {run} 还没有导入实验库（cyber sim2sim import <产物包目录>）")
    inputs = {k: f"artifact:{v}" for k, v in arts.items()}
    if candidate_id and candidate_id != "baseline":
        if candidate_get(store, candidate_id) is None:
            raise KeyError(f"候选 {candidate_id} 未登记（cyber sim2sim candidate register <文件>）")
        inputs["controller"] = f"ref:s2s/candidate/{candidate_id}"
    nominal = not (perturb or obs_delay or act_delay)
    config = {"obs_delay": int(obs_delay), "act_delay": int(act_delay), "baseline": baseline_id if nominal else ""}
    if perturb:
        config["perturb"] = perturb
    if limit is not None:
        config["limit"] = int(limit)
    who = candidate_id or "baseline"
    return {"schema_version": "RunSpec.v1", "title": f"Deploy 评测 · {who}" + ("" if nominal else " · 扰动"),
            "pipeline": "s2s.eval", "seed": int(seed),
            "nodes": [{"id": "eval", "op": DEPLOY_EVAL, "inputs": inputs, "config": config}],
            "tags": {"capability": "s2s/policy-evaluation", "baseline": baseline_id, "controller": who}}


def setup_remote(svc, host: str, workdir: str, *, python_version: str = "3.13", gpu: str = "auto") -> dict:
    """在一台带 GPU 的主机上建 Dex-SuperMimic 的执行环境，并在本机登记为 dex-supermimic-gpu。

    步骤：同步上游源码（不含 .venv、.git、日志）与 sim2sim 包 → 在主机上用 uv 按 uv.lock 建环境（主机上要有 uv，
    依赖从软件源下载到主机自己的 uv 缓存）→ 自检能否导入并看到显卡 → 登记执行环境。重复执行是安全的。
    gpu 写 auto 表示每次启动作业时选编号最小的空闲卡。"""
    import shlex

    from cyberstudio.ops.jobs import Remote
    if not workdir.startswith("/"):
        raise ValueError("workdir 要用主机上的绝对路径")
    UPSTREAM, code = upstream_dir(svc), paths.PACKAGE_DIR
    if not (UPSTREAM / "uv.lock").exists():
        raise FileNotFoundError(f"本机没有上游检出：{UPSTREAM}")
    r, w = Remote(host), workdir.rstrip("/")
    q = shlex.quote
    r.must(f"mkdir -p {q(w)}/envs/dex_supermimic {q(w)}/src/sim2sim {q(w)}/cache/warp {q(w)}/jobs", what="创建目录")
    r.push_dir(UPSTREAM, f"{w}/envs/dex_supermimic", delete=True,
               excludes=(".git/", ".venv/", "logs/", "__pycache__/", ".DS_Store", "*.pyc"))
    r.push_dir(code, f"{w}/src/sim2sim", delete=True, excludes=("__pycache__/", ".DS_Store", "*.pyc"))
    check = r.must(f"""
set -e
cd {q(w)}/envs/dex_supermimic
UV=$(command -v uv || echo "$HOME/.local/bin/uv")
[ -x "$UV" ] || {{ echo "主机上没有 uv" >&2; exit 3; }}
"$UV" sync --frozen --python {q(python_version)} >&2
.venv/bin/python -c "import torch, mujoco, mjlab, dex_supermimic; print('torch', torch.__version__, '| cuda', torch.cuda.is_available(), '| 显卡数', torch.cuda.device_count(), '| mujoco', mujoco.__version__)"
""", timeout=5400, what="建环境").strip().splitlines()[-1]
    env = svc.set_runtime_env(
        REMOTE_RUNTIME, f"{w}/envs/dex_supermimic/.venv/bin/python", [f"{w}/src"], host=host, workdir=w,
        sync=[{"src": str(code), "dst": "src/sim2sim"}],
        env={"CUDA_VISIBLE_DEVICES": gpu, "OMP_NUM_THREADS": "2", "WARP_CACHE_PATH": f"{w}/cache/warp",
             "MUJOCO_GL": "egl", "DEX_SUPERMIMIC_DIR": f"{w}/envs/dex_supermimic"},
        pass_env=("LD_LIBRARY_PATH",),           # 作业不带主机登录环境的其他变量；显卡相关的库路径照旧取主机自己的
        note=f"Dex-SuperMimic 上游锁定环境（GPU），在 {host} 上")
    return {"host": host, "workdir": w, "check": check, "runtime": env}


def train_spec(*, task: str = "hand2-reorient", seed: int = 42, max_iterations: int = 8000,
               wm_only_iters: int | None = None, save_interval: int | None = None, log_interval: int | None = None,
               num_envs: int | None = None) -> dict:
    """训练的运行规格（RunSpec.v1）。没给的参数用上游默认值。"""
    config = {"upstream_task": task, "seed": int(seed), "max_iterations": int(max_iterations)}
    for k, v in (("wm_only_iters", wm_only_iters), ("save_interval", save_interval), ("log_interval", log_interval),
                 ("num_envs", num_envs)):
        if v is not None:
            config[k] = int(v)
    return {"schema_version": "RunSpec.v1", "title": f"训练 · {task} · {max_iterations} 次迭代 · 种子 {seed}",
            "pipeline": "s2s.train", "seed": int(seed),
            "nodes": [{"id": "train", "op": TRAIN, "config": config}],
            "tags": {"capability": "s2s/policy-training", "task": task}}


def import_checkpoint(store, principal, path: str | Path, *, note: str = "") -> dict:
    """把一个已有的检查点文件登记成产物（PolicyCheckpoint），之后就能作为导出、评测的输入。内容相同的文件只登记一次。"""
    from cyberstudio.security import check
    from .bundle import sha256_file
    check(store, principal, "run.submit", resource=str(path))
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"没有这个检查点文件：{p}")
    sha = sha256_file(p)
    name = f"s2s/checkpoint/{sha[:16]}"
    cur = store.get_ref(name)
    if cur:
        return {"artifact_id": cur["artifact_id"], "sha256": sha, "duplicate": True}
    art = store.put_artifact(kind="PolicyCheckpoint", payload=p.read_bytes(), run_id="", attempt=0, node="import",
                             output_name=p.name, evidence_kind="sim", media_type="application/octet-stream",
                             provenance={"source": "file", "file": p.name, "imported_by": principal.name, "note": note},
                             summary={"file": p.name, "sha256": sha[:16], "bytes": p.stat().st_size}, emit_event=False)
    store.set_ref(name, art["artifact_id"], principal.name, reason=note or f"导入检查点 {p.name}")
    return {"artifact_id": art["artifact_id"], "sha256": sha, "duplicate": False}


def _eval_node(store, baseline_id: str, policy_src: str) -> dict:
    from .integrate import baseline_get, manifest_artifact
    bl = baseline_get(store, baseline_id)
    if bl is None:
        raise KeyError(f"基线 {baseline_id} 还没有登记（cyber --as platform sim2sim baseline register {baseline_id}）")
    src = manifest_artifact(store, bl["model"]["bundle"])
    if not src:
        raise KeyError(f"产物包 {bl['model']['bundle']} 还没有导入实验库（cyber sim2sim import <产物包目录>）")
    return {"id": "eval", "op": DEPLOY_EVAL, "inputs": {"source": f"artifact:{src}", "policy": policy_src},
            "config": {"obs_delay": 0, "act_delay": 0, "baseline": baseline_id}}


def export_eval_spec(store, checkpoint_artifact: str, *, baseline_id: str = "wuji-reorient-v1", seed: int = 0) -> dict:
    """已有检查点 → 导出 → 评测（两项能力串成一份运行规格；评测的策略输入就是导出节点的输出）。"""
    return {"schema_version": "RunSpec.v1", "title": f"导出并评测 · 检查点 {checkpoint_artifact[:14]}",
            "pipeline": "s2s.export-eval", "seed": int(seed),
            "nodes": [{"id": "export", "op": EXPORT, "inputs": {"checkpoint": f"artifact:{checkpoint_artifact}"}},
                      _eval_node(store, baseline_id, "export.bundle")],
            "tags": {"baseline": baseline_id}}


def train_export_eval_spec(store, *, baseline_id: str = "wuji-reorient-v1", **train) -> dict:
    """训练 → 导出 → 评测：三项能力、两个执行环境（训练在带 GPU 的主机上，导出与评测在本机），一份运行规格。
    节点之间只靠产物相连：检查点从训练主机取回后交给导出，导出包再交给评测。"""
    t = train_spec(**train)
    cfg = t["nodes"][0]["config"]
    return {"schema_version": "RunSpec.v1",
            "title": f"训练→导出→评测 · {cfg['upstream_task']} · {cfg['max_iterations']} 次迭代 · 种子 {cfg['seed']}",
            "pipeline": "s2s.train-export-eval", "seed": t["seed"],
            "nodes": [t["nodes"][0],
                      {"id": "export", "op": EXPORT, "inputs": {"checkpoint": "train.checkpoint"}},
                      _eval_node(store, baseline_id, "export.bundle")],
            "tags": {"baseline": baseline_id, "task": cfg["upstream_task"]}}


# ------------------------------------------------------------------ 命令行：cyber sim2sim …
def _parser() -> argparse.ArgumentParser:
    x = argparse.ArgumentParser(prog="cyber sim2sim")
    x.add_argument("action", choices=["import", "list", "case", "case-put", "case-new", "feedback", "report", "baseline",
                                      "candidate", "grant", "probe", "holdout-eval", "tool-request", "tool-requests",
                                      "setup", "eval", "setup-remote", "train", "train-eval", "export-eval"])
    x.add_argument("--task", default=None, help="train：任务（默认 hand2-reorient）")
    x.add_argument("--seed", type=int, default=None, help="train：随机种子（默认 42）")
    x.add_argument("--iterations", type=int, default=None, help="train：训练迭代次数（默认 8000）")
    x.add_argument("--wm-only", type=int, default=None, help="train：开头只训练世界模型的迭代数")
    x.add_argument("--save-interval", type=int, default=None, help="train：中间检查点的间隔")
    x.add_argument("--log-interval", type=int, default=None, help="train：日志与进度的间隔")
    x.add_argument("--baseline", default=None, help="eval：冻结基线 id（默认 wuji-reorient-v1），协议取它登记的 Source 产物包")
    x.add_argument("--policy-run", default=None, help="eval：策略导出包的 run_id（已导入实验库）；不给即基线的策略")
    x.add_argument("--perturb", default=None, help='eval：动力学扰动 JSON，例如 {"friction": 0.7}')
    x.add_argument("--obs-delay", type=int, default=0, help="eval：观测延迟（控制步）")
    x.add_argument("--act-delay", type=int, default=0, help="eval：执行延迟（控制步）")
    x.add_argument("--limit", type=int, default=None, help="eval：只评前 N 个回合（调试用）")
    x.add_argument("--detach", action="store_true", help="eval / train：提交后立即返回，在后台执行")
    x.add_argument("args", nargs="*")
    x.add_argument("--no-episodes", action="store_true", help="导入时不登记逐回合数组")
    x.add_argument("--author", default=None)
    x.add_argument("--about", default=None)
    x.add_argument("--reason", default=None)
    x.add_argument("--out-file", default=None)
    x.add_argument("--policy", default=None, help="holdout-eval：策略导出包目录（如 CyberResearch 的 tools/eval.py 导出的 S02 包）；不给即冻结基线的策略")
    x.add_argument("--out-dir", default=None, help="probe / holdout-eval：产物包输出目录（默认 var/sim2sim/probes、var/sim2sim/holdout）")
    x.add_argument("--body", default=None)
    x.add_argument("--case", default=None)
    x.add_argument("--priority", default=None, choices=["P0", "P1", "P2"])
    return x


def cli(argv: list[str], ctx) -> None:
    """Sim2Sim 实验室：import <产物包…> | list | case [<id>] | case-put <json> | feedback <id> <文字> | report <id>"""
    a = _parser().parse_args(argv)
    from . import integrate as I
    s, out, show_run = ctx.svc, ctx.out, ctx.show_run
    args = list(a.args or [])
    if a.action == "import":
        rows = [I.import_bundle(s.store, s.principal, p, with_episodes=not a.no_episodes) for p in args]
        out(rows, lambda rs: [print(f"✓ {r['run_id']}  {r.get('experiment', '')}  回合 {r.get('episodes', 0)}"
                                    + ("（已导入，跳过）" if r.get("duplicate") else "")) for r in rs])
    elif a.action == "list":
        out(I.imported_runs(s.store),
            lambda rs: [print(f"{r['run_id']}  {r['experiment_id']:14s} {r['status']:9s} {r['title']}") for r in rs])
    elif a.action == "case":
        if not args:
            out(I.case_list(s.store), lambda rs: [print(f"{r['case_id']}  v{r['version']}  {r['status']}  {r['title']}")
                                                  for r in rs])
        else:
            doc = I.case_get(s.store, args[0])
            if doc is None:
                raise KeyError(f"没有这个 Research Case：{args[0]}")
            out(doc)
    elif a.action == "case-put":
        doc = json.loads(Path(args[0]).read_text())
        out(I.case_put(s.store, s.principal, doc, reason=a.reason or "更新"))
    elif a.action == "feedback":
        if len(args) < 2:
            raise ValueError("用法：cyber sim2sim feedback <case_id> <反馈文字> [--author 名字] [--about 条目]")
        out(I.case_feedback(s.store, s.principal, args[0], a.author or s.principal.name, " ".join(args[1:]),
                            about=a.about or ""))
    elif a.action == "report":
        from .analysis import report as R
        doc = I.case_get(s.store, args[0])
        if doc is None:
            raise KeyError(f"没有这个 Research Case：{args[0]}")
        md = R.markdown(doc)
        if a.out_file:
            Path(a.out_file).write_text(md)
            print(f"✓ 已写出 {a.out_file}")
        else:
            print(md)
    elif a.action == "baseline":
        # baseline register <id>（平台）| baseline show <id>
        if len(args) != 2 or args[0] not in ("register", "show"):
            raise ValueError("用法：cyber sim2sim baseline register|show <基线 id>")
        if args[0] == "register":
            out(I.baseline_register(s.store, s.principal, args[1]))
        else:
            doc = I.baseline_get(s.store, args[1])
            if doc is None:
                raise KeyError(f"基线 {args[1]} 未登记")
            out({k: v for k, v in doc.items() if k != "reference"} | {"reference": {
                k: v for k, v in doc["reference"].items() if k != "per_episode"}})
    elif a.action == "candidate":
        # candidate register <文件> | list | show <id>
        sub = args[0] if args else "list"
        if sub == "register" and len(args) == 2:
            out(I.candidate_register(s.store, s.principal, args[1]))
        elif sub == "show" and len(args) == 2:
            doc = I.candidate_get(s.store, args[1])
            if doc is None:
                raise KeyError(f"候选 {args[1]} 未登记")
            out(doc)
        elif sub == "list":
            out(I.candidate_list(s.store), lambda rs: [print(f"{r['candidate_id']:24s} {json.dumps(r['params'], ensure_ascii=False):40s} {r['registered_by']}  {(r['rationale'] or '')[:40]}") for r in rs])
        else:
            raise ValueError("用法：cyber sim2sim candidate register <文件> | list | show <id>")
    elif a.action == "grant":
        if len(args) != 2:
            raise ValueError("用法：cyber --as platform sim2sim grant <hidden/wuji-reorient-h1|holdout-opt> <数量>")
        out(I.grant(s.store, s.principal, args[0], float(args[1]), a.reason or ""))
    elif a.action == "probe":
        if len(args) != 1:
            raise ValueError("用法：cyber sim2sim probe <HiddenProbeRequest.v1 文件> [--out-dir 目录]")
        out(I.hidden_probe(s.store, s.principal, args[0], out_root=a.out_dir))
    elif a.action == "holdout-eval":
        out(I.holdout_eval(s.store, s.principal, args[0] if args else "baseline", policy_bundle=a.policy,
                           out_root=a.out_dir))
    elif a.action == "tool-request":
        if not args:
            raise ValueError("用法：cyber sim2sim tool-request <标题> [--body 说明] [--case 案例] [--priority P0|P1|P2]")
        out(I.tool_request(s.store, s.principal, " ".join(args), a.body or "", case_id=a.case or "",
                           priority=a.priority or "P1"))
    elif a.action == "tool-requests":
        out(I.tool_requests(s.store), lambda rs: [print(f"{m['item_id']}  {m['status']:8s} {m['title']}") for m in rs])
    elif a.action == "case-new":
        # 写出一个研究案例模板（不登记），研究会话填写后用 case-put 登记
        if len(args) != 2:
            raise ValueError("用法：cyber sim2sim case-new <case_id> <输出文件>")
        tpl = I.case_template(args[0])
        Path(args[1]).write_text(json.dumps(tpl, ensure_ascii=False, indent=2))
        print(f"✓ 已写出模板 {args[1]}")
    elif a.action == "setup":
        # 平台：登记执行环境与 sim2sim 提供的能力清单；sim2sim 代码更新后再执行一次以刷新代码摘要
        def show(r):
            rt = r["runtime"]
            print(f"执行环境 {rt['name']}：" + {"kept": "已登记，保留", "set": "已登记", "missing": "未登记"}[rt["action"]]
                  + (f"  {rt['python']}" if rt.get("python") else f"\n  {rt.get('hint', '')}"))
            for c in r["capabilities"]:
                print(("✓ " if c.get("ok") else "✗ ") + f"{c['algorithm_id']}@{c['version']}  {c['capability']}"
                      + ("" if c.get("ok") else f"  {c.get('errors')}"))
            if r.get("skills"):
                print(f"技能目录：{r['skills']['path']}")
            if r.get("refs"):
                print("命名引用：" + "、".join(r["refs"]))
        out(setup(s), show)
    elif a.action == "eval":
        # Deploy 评测经通用运行器执行：cyber sim2sim eval [<候选 id>] [--policy-run <导出包 run_id>] [--perturb JSON] …
        spec = deploy_eval_spec(s.store, baseline_id=a.baseline or "wuji-reorient-v1",
                                candidate_id=args[0] if args else None, policy_run=a.policy_run,
                                perturb=json.loads(a.perturb) if a.perturb else None, obs_delay=a.obs_delay,
                                act_delay=a.act_delay, limit=a.limit)
        out(s.run(spec, detach=a.detach), show_run)
    elif a.action == "setup-remote":
        # 平台：在带 GPU 的主机上建执行环境并登记为 dex-supermimic-gpu：cyber --as platform sim2sim setup-remote <主机> <工作目录>
        if len(args) != 2:
            raise ValueError("用法：cyber --as platform sim2sim setup-remote <ssh 主机别名> <主机上的工作目录（绝对路径）>")
        out(setup_remote(s, args[0], args[1]),
            lambda r: print(f"✓ {r['host']}:{r['workdir']}\n  {r['check']}\n  已登记执行环境 {r['runtime']['name']}"))
    elif a.action == "train":
        # 训练经通用运行器提交到带 GPU 的执行环境：cyber sim2sim train [--task …] [--seed N] [--iterations N] [--detach]
        spec = train_spec(task=a.task or "hand2-reorient", seed=42 if a.seed is None else a.seed,
                          max_iterations=a.iterations or 8000, wm_only_iters=a.wm_only,
                          save_interval=a.save_interval, log_interval=a.log_interval)
        out(s.run(spec, detach=a.detach), show_run)
    elif a.action == "train-eval":
        # 训练 → 导出 → 评测，一份运行规格：cyber sim2sim train-eval [--iterations N] [--seed N] [--detach]
        spec = train_export_eval_spec(s.store, baseline_id=a.baseline or "wuji-reorient-v1",
                                      task=a.task or "hand2-reorient", seed=42 if a.seed is None else a.seed,
                                      max_iterations=a.iterations or 8000, wm_only_iters=a.wm_only,
                                      save_interval=a.save_interval, log_interval=a.log_interval)
        out(s.run(spec, detach=a.detach), show_run)
    elif a.action == "export-eval":
        # 已有的检查点文件 → 登记为产物 → 导出 → 评测：cyber sim2sim export-eval <检查点文件> [--detach]
        if len(args) != 1:
            raise ValueError("用法：cyber sim2sim export-eval <检查点文件 .pt>")
        ck = import_checkpoint(s.store, s.principal, args[0])
        sub = s.run(export_eval_spec(s.store, ck["artifact_id"], baseline_id=a.baseline or "wuji-reorient-v1"),
                    detach=a.detach)
        out(sub | {"checkpoint": ck}, show_run)


# ------------------------------------------------------------------ 面板：#lab/sim2sim
def _lab_page(store, lab_dir: Path) -> dict:
    """整页的数据：labdata 整理好的结果、研究案例、已导入的产物包、优化研发线。"""
    from .integrate import PIPELINE, optimization_view
    lab_path = lab_dir / "lab.json"
    cases = []
    for r in store.refs("case/"):
        ok, _ = store.verify_artifact(r["artifact_id"])
        doc = store.read_json(r["artifact_id"]) if ok else None
        if isinstance(doc, dict):              # 文件缺失或损坏的案例不列，不影响其余
            cases.append({**doc, "_version": r["version"], "_updated_at": r["updated_at"]})
    runs = [dict(r) for r in store.q("SELECT run_id, experiment_id, title, status, created_at, ended_at, evidence_kind FROM runs "
                                     "WHERE pipeline=? ORDER BY created_at", (PIPELINE,))]
    try:                                       # 优化研发线：基线、候选与各级评测、预算、工具需求（只读实验库）
        opt = optimization_view(store)
    except Exception as e:  # noqa: BLE001 - 这一块出错不影响页面其余部分
        opt = {"error": f"{type(e).__name__}: {e}"[:300]}
    return {"lab": json.loads(lab_path.read_text()) if lab_path.is_file() else None, "cases": cases, "imported_runs": runs,
            "optimization": opt}


def _panel_get(svc, seg: list[str]):
    """只读接口 /api/ext/sim2sim：整页的数据；/pair/<回合>：一个配对回合的时序；/media/<文件>.mp4：同步回放的视频。"""
    from cyberstudio.providers import NotFound
    lab = Path(svc.store.home) / "sim2sim" / "lab"
    if not seg:
        return _lab_page(svc.store, lab)
    kind, name = seg if len(seg) == 2 else ("", "")
    if kind == "pair" and re.fullmatch(r"\d{1,4}", name):
        path = lab / "pairs" / f"ep{int(name):03d}.json"
        if not path.is_file():
            raise NotFound("这个配对回合没有整理好的时序数据")
        return json.loads(path.read_text())
    if kind == "media" and re.fullmatch(r"[a-z0-9_]{1,64}\.mp4", name):
        return lab / "media" / name
    raise NotFound("未找到")


panel = {
    "title": "Sim2Sim 实验室",
    "workspace": "lab",
    "nav": {"tag": "S2S", "label": "Wuji Hand 2 · 方块翻转", "note": "公开参考手 · 冻结策略跨后端对照"},
    "web": WEB_DIR, "files": ("sim2sim.js", "sim2sim.css"), "page": "sim2sim.js", "style": "sim2sim.css",
    "docs": {"sim2sim-lab": ("SIM2SIM_LAB.md", "Sim2Sim 实验室：设计、协议与接入")},
    "get": _panel_get,
}
