"""服务层：CLI、Python SDK 与可视化面板共用（同一套权限、记录与证据规则）。"""
from __future__ import annotations

import hashlib
import math
import re
from pathlib import Path
from typing import Any

import numpy as np

from . import experiments, feedback, lessons, memory, modules, projects, registry, runner
from .config import Principal, resolve_principal
from .ids import utcnow
from .org import observations as org
from .physics import TEMPLATES
from .schemas import ExperimentSpec, ProbeSpec, RunSpec
from .security import PermissionDenied, check
from .store import Store


class Cyber:
    def __init__(self, home: str | Path | None = None, role: str | None = None, session: str | None = None,
                 token: str | None = None, store: Store | None = None, principal: Principal | None = None):
        self.store = store or Store(home)
        try:
            self.principal = principal or resolve_principal(role, session, token, store=self.store)
        except BaseException:
            if store is None:                # 自己打开的才关：认证没通过时不留下打开的实验库
                self.store.close()
            raise

    def close(self):
        self.store.close()

    # ------------------------------------------------------------------ init / overview
    def init(self, seed: int | None = None) -> dict:
        from .seed import init
        check(self.store, self.principal, "target.create")
        return init(self.store, by=self.principal.name, seed=seed)

    def whoami(self) -> dict:
        p = self.principal
        return {"role": p.role, "session": p.session, "team": p.team, "authenticated": p.authenticated,
                "name": p.name}

    def overview(self) -> dict:
        s = self.store
        runs = s.runs(limit=500)
        by_status: dict[str, int] = {}
        for r in runs:
            by_status[r["status"]] = by_status.get(r["status"], 0) + 1
        sessions: dict[str, dict] = {}
        for r in runs:
            if r["session"]:
                d = sessions.setdefault(r["session"], {"session": r["session"], "runs": 0, "last": r["created_at"]})
                d["runs"] += 1
                d["last"] = max(d["last"], r["created_at"])
        return {"initialized_at": s.meta("initialized_at"), "home": str(s.home), "whoami": self.whoami(),
                "runs": {"total": len(runs), "by_status": by_status}, "recent_runs": [self._run_brief(r) for r in runs[:12]],
                "tasks": [self._task_brief(t) for t in s.tasks()], "targets": s.targets(),
                "budgets": s.ledgers("target:"), "modules": modules.modules(), "module_summary": modules.summary(),
                "twin_heads": s.refs("twin/"), "experiments": len(s.experiments(500)),
                "sessions": sorted(sessions.values(), key=lambda d: d["last"], reverse=True),
                "denials": s.access_log(limit=20, denied_only=True)}

    @staticmethod
    def _task_brief(t: dict) -> dict:
        return {k: t.get(k) for k in ("task_id", "version", "title", "en", "tier", "status", "runnable", "blocked_by",
                                      "thresholds", "frozen_at", "frozen_by", "owner", "purpose", "init_conditions",
                                      "pass_rule", "failure_evidence", "diagnostics", "splits", "eval_seeds",
                                      "episodes_per_seed", "scoring_window_s", "controller_observation_set",
                                      "scorer_observations", "privileged_in_sim_only")} | {"digest": t.get("_digest")}

    @staticmethod
    def _run_brief(r: dict) -> dict:
        res = r.get("result") or {}
        return {k: r.get(k) for k in ("run_id", "title", "pipeline", "mode", "status", "created_at", "started_at",
                                      "ended_at", "progress", "current_node", "principal", "role", "session",
                                      "experiment_id", "arm", "seed", "base_run", "evidence_kind",
                                      "current_attempt")} | {
            "failure": res.get("failure"), "train_calls": res.get("train_calls"), "cost": res.get("cost"),
            "metrics": {k: v for k, v in (res.get("metrics") or {}).items() if "/" not in k}}

    # ------------------------------------------------------------------ registry
    def validate_manifest(self, doc: dict) -> dict:
        m, errs = registry.validate_manifest(doc)
        return {"ok": not errs, "errors": errs, "pending": (m.model_dump()["pending"] if m else [])}

    def register(self, doc: dict, base_dir: str | Path | None = None) -> dict:
        return registry.register(self.store, self.principal, doc, Path(base_dir) if base_dir else None)

    def set_algorithm_status(self, algo_ref: str, status: str) -> dict:
        check(self.store, self.principal, "registry.register:builtin")
        row = self.store.algorithm(algo_ref)
        if not row:
            raise KeyError(algo_ref)
        self.store.set_asset_status("implementation", row["algorithm_id"], row["version"], status)
        return {"algo_ref": row["algo_ref"], "status": status}

    def assets(self, asset_type: str = "implementation") -> list[dict]:
        """按类型列出登记的资产（M1 只有实现）。规格不在这里带出，内容用摘要核对。"""
        return [{k: a[k] for k in ("asset_type", "asset_id", "version", "namespace", "owner", "spec_sha", "digests",
                                   "content_sha", "status", "registered_at", "registered_by")}
                for a in self.store.assets(asset_type)]

    def algorithms(self) -> list[dict]:
        return [{k: a[k] for k in ("algo_ref", "algorithm_id", "version", "owner", "namespace", "stage", "status",
                                   "registered_at", "registered_by", "code_digest", "manifest_sha")}
                | {"changelog": a["manifest"].get("changelog", ""), "pending": a["manifest"].get("pending", []),
                   "evidence_kind": a["manifest"].get("evidence_kind"), "config": a["manifest"].get("config", {}),
                   "inputs": a["manifest"].get("inputs", {}), "outputs": a["manifest"].get("outputs", {}),
                   "known_limits": a["manifest"].get("known_limits", []),
                   "capability": a["manifest"].get("capability", ""),
                   "runtime": a["manifest"].get("runtime") or {}, "supports": a["manifest"].get("supports", {})}
                for a in self.store.algorithms()]

    # ------------------------------------------------------------------ 能力发现
    def capabilities(self, query: str | None = None, stage: str | None = None) -> list[dict]:
        """按能力标识归并已登记的实现（每个算法只取不点名版本时会用的那一个）。query 的每个词都要出现在能力标识、算法 id、
        说明或适用范围里；stage 取 r2s / s2s / s2r / shared。没有写能力标识的算法归在空串下。"""
        import json

        from .ops import is_formal
        envs = {e["name"]: e for e in self.runtime_envs()}
        words = (query or "").lower().split()
        groups: dict[str, list[dict]] = {}
        for a in registry.current(self.store):
            m = a["manifest"]
            cap = m.get("capability") or ""
            if stage and cap.split("/")[0] != stage:
                continue
            hay = " ".join([cap, a["algorithm_id"], m.get("changelog", ""), " ".join(m.get("capabilities") or []),
                            json.dumps(m.get("supports") or {}, ensure_ascii=False)]).lower()
            if any(w not in hay for w in words):
                continue
            env_name = (m.get("runtime") or {}).get("env") or ""
            env = envs.get(env_name)
            groups.setdefault(cap, []).append({
                "algo_ref": a["algo_ref"], "algorithm_id": a["algorithm_id"], "version": a["version"],
                "namespace": a["namespace"], "owner": a["owner"], "stage": m.get("stage", ""),
                "formal": is_formal(a["algorithm_id"]), "evidence_kind": m.get("evidence_kind"),
                "inputs": m.get("inputs", {}), "optional_inputs": m.get("optional_inputs", []), "outputs": m.get("outputs", {}),
                "supports": m.get("supports", {}), "summary": m.get("changelog", ""),
                "runtime": {"env": env_name, "registered": (not env_name) or env is not None,
                            "host": (env or {}).get("host", "")}})
        return [{"capability": cap, "stage": cap.split("/")[0] if cap else "",
                 "providers": sorted(groups[cap], key=lambda x: x["algorithm_id"])}
                for cap in sorted(groups, key=lambda c: (c == "", c))]

    def capability(self, ref: str) -> dict:
        """一项能力（能力标识）或一个实现（算法 id，可带 @版本）的完整说明：可调配置、输入输出的产物类型、
        每个输入现在有哪些可用的产物（命名引用与最近的产物），以及写进运行规格的节点模板。"""
        groups = self.capabilities()
        provs = [p for g in groups if g["capability"] == ref and ref for p in g["providers"]]
        cap = ref if provs else ""
        if not provs:
            row = registry.load(self.store, ref)
            if row is None:
                raise KeyError(f"没有这项能力或这个算法：{ref}（用 capabilities 查看已登记的）")
            cap = row["manifest"].get("capability") or ""
            provs = [p for g in groups for p in g["providers"] if p["algo_ref"] == row["algo_ref"]]
            if not provs:
                raise KeyError(f"算法 {row['algo_ref']} 不是可用的最新版本")
        out, envs = [], {e["name"]: e for e in self.runtime_envs()}
        for p in provs:
            m = self.store.algorithm(p["algo_ref"])["manifest"]
            env = envs.get(p["runtime"]["env"]) or {}
            if env and not env.get("host"):                  # 本机的执行环境：自己写算法、调试时用得上
                p = p | {"runtime": p["runtime"] | {k: env[k] for k in ("python", "pythonpath") if env.get(k)}}
            inputs = {}
            for name, kinds in (m.get("inputs") or {}).items():
                cands = {"refs": [], "recent_artifacts": []}
                for kind in str(kinds).split("|"):
                    for r in self.store.q(
                            "SELECT r.name, r.artifact_id, r.updated_at, a.summary_json FROM refs r JOIN artifacts a "
                            "ON a.artifact_id = r.artifact_id WHERE a.kind=? AND a.visibility='public' "
                            "ORDER BY r.updated_at DESC LIMIT 8", (kind,)):
                        cands["refs"].append({"ref": r["name"], "artifact_id": r["artifact_id"], "updated_at": r["updated_at"]})
                    for a in self.store.artifacts(kind=kind, limit=5):
                        if self._visible(a):
                            cands["recent_artifacts"].append({"artifact_id": a["artifact_id"], "run_id": a["run_id"],
                                                              "created_at": a["created_at"], "summary": a["summary"]})
                inputs[name] = {"kind": kinds, "optional": name in (m.get("optional_inputs") or []), "available": cands}
            config = {k: {kk: v.get(kk) for kk in ("type", "default", "range", "choices", "unit", "description", "tunable_by")
                          if v.get(kk) not in (None, "", [])} | {"default": v.get("default")}
                      for k, v in (m.get("config") or {}).items()}
            node = {"id": (m.get("stage") or "node").replace("-", "_") or "node", "op": p["algo_ref"],
                    "inputs": {k: "artifact:<产物 id> 或 ref:<引用名> 或 <上游节点>.<输出名>" for k in inputs
                               if not inputs[k]["optional"]},
                    "config": {}}
            out.append(p | {"config": config, "inputs": inputs, "deterministic": m.get("deterministic", True),
                            "timeout_s": m.get("timeout_s"), "known_limits": m.get("known_limits", []),
                            "node_template": node})
        return {"capability": cap, "providers": out,
                "run_spec_shape": {"schema_version": "RunSpec.v1", "title": "<标题>", "nodes": ["<节点，见各实现的 node_template>"]}}

    def catalog(self, stage: str | None = None) -> dict:
        """能力目录：分类树里的每项能力，配上已登记的实现（状态由本机实验库推出）与收录的第三方技术。"""
        from . import catalog
        return catalog.view(self, stage)

    # ------------------------------------------------------------------ 模型配置（平台不带模型，只带适配器）
    def set_model_profile(self, name: str, *, provider: str, model: str, base_url: str = "", api_key_env: str = "",
                          options: dict | None = None) -> dict:
        """登记一个模型配置：提供方（适配器）、模型名、服务地址、放 API 密钥的环境变量的名字。密钥本身不存。"""
        import json
        import re

        check(self.store, self.principal, "model.configure", name)
        from .agent.models import PROFILE_PREFIX, _load_adapters
        if not re.match(r"^[a-z0-9][a-z0-9._\-]*$", name or ""):
            raise ValueError("配置的名字只能含小写字母、数字、. _ -")
        builders = _load_adapters()
        if provider not in builders:
            raise ValueError(f"没有 {provider!r} 这个提供方的适配器；已有：{'、'.join(sorted(builders))}")
        if not model:
            raise ValueError("需要模型名")
        if base_url and not base_url.startswith(("http://", "https://")):
            raise ValueError("服务地址要以 http:// 或 https:// 开头")
        env = api_key_env or "OPENAI_API_KEY"
        from .ops import jobenv
        if not re.match(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$", env) or env.lower().startswith(("sk_", "sk-")) or jobenv.key_like(env):
            raise ValueError("api_key_env 要填环境变量的名字（例如 MIMO_API_KEY），不是密钥本身；密钥不写进配置")
        if found := jobenv.secret_paths({"base_url": base_url, "options": options or {}}):
            raise ValueError(f"{'、'.join(found)} 里像是有密钥：密钥不写进配置，放进环境变量（api_key_env 填它的名字）")
        doc = {"provider": provider, "model": model, "base_url": base_url.rstrip("/"), "api_key_env": env,
               "options": dict(options or {}), "set_by": self.principal.name, "set_at": utcnow()}
        self.store.meta(PROFILE_PREFIX + name, json.dumps(doc, ensure_ascii=False))
        return {"name": name} | doc

    def model_profiles(self) -> list[dict]:
        """已登记的模型配置，以及放密钥的环境变量现在有没有设置（不读它的值）。"""
        import json
        import os

        from .agent.models import PROFILE_PREFIX
        rows = self.store.q("SELECT key, value FROM meta WHERE key LIKE ? ORDER BY key", (PROFILE_PREFIX + "%",))
        return [{"name": r["key"][len(PROFILE_PREFIX):]} | (d := json.loads(r["value"]))
                | {"key_present": bool(os.environ.get(d.get("api_key_env") or ""))} for r in rows]

    def default_model(self) -> str | None:
        """没有用 --model 指定时用哪个模型配置：显式设过的优先；只登记了一个配置时就是它；否则没有默认。"""
        names = [r["name"] for r in self.model_profiles()]
        chosen = self.store.meta("default_model")
        if chosen in names:
            return chosen
        return names[0] if len(names) == 1 else None

    def set_default_model(self, name: str) -> dict:
        check(self.store, self.principal, "model.configure", name)
        if name not in [r["name"] for r in self.model_profiles()]:
            raise KeyError(f"没有名为 {name!r} 的模型配置（cyber agent models 查看已登记的）")
        self.store.meta("default_model", name)
        return {"default_model": name}

    # ------------------------------------------------------------------ 内容提供方（装上的包带来的能力）
    def providers(self) -> list[dict]:
        """已安装的内容提供方与各自的现状（能不能用、缺什么、怎么补）。第三方的只列元数据，不导入。"""
        from . import providers
        return providers.listing(self)

    def provider_setup(self, name: str, **options) -> dict:
        """执行一个提供方的登记步骤（平台身份：会导入它的代码）。"""
        from . import providers
        return providers.setup(self, name, **options)

    # ------------------------------------------------------------------ 自己的科研资产
    def register_asset(self, kind: str, path: str | Path, name: str) -> dict:
        """把本机上的一份东西登记成科研资产（机器人模型、录像……），之后在运行里写 ref:<引用名>。能登记哪些类型、各要准备什么，
        由内容提供方给出（providers.importers）；自己写的算法（Algorithm）哪里都能登记。同名再登记一次就是新版本，旧的还在（<引用名>@<版本>）。"""
        from . import providers
        check(self.store, self.principal, "asset.register", resource=f"{kind}:{name}")
        known = providers.importers()
        if kind != "Algorithm" and kind not in known:
            raise ValueError(f"不能登记 {kind}。能登记的：Algorithm（自己写的算法：一份清单 manifest.json 与代码，写法见技能 write-an-algorithm）；"
                             + "；".join(f"{k}（{v['what']}）" for k, v in sorted(known.items())))
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", name):
            raise ValueError("名字只能用小写字母、数字与 -")
        if kind == "Algorithm":
            return self._register_algorithm(Path(path).expanduser().absolute(), name)
        ref = known[kind]["prefix"] + name
        cur = self.store.get_ref(ref)
        if cur and cur["updated_by"].startswith("platform") and self.principal.role != "platform":
            raise ValueError(f"{ref} 是平台登记的公共资产，换个名字")
        return self._put_asset(ref, kind, known[kind]["read"](Path(path).expanduser(), name))

    def _register_algorithm(self, path: Path, name: str) -> dict:
        """自己写的算法：清单（manifest.json，或它所在的文件夹）与代码。登记在自己会话的 research.<会话>.<名字> 下，与别的实现一样调用。"""
        import json
        path = path / "manifest.json" if path.is_dir() else path
        if not path.is_file():
            raise ValueError(f"没有清单 {path}。写法见技能 write-an-algorithm")
        try:
            doc = json.loads(path.read_text())
        except ValueError as e:
            raise ValueError(f"{path} 不是合法的 JSON：{e}") from e
        if not isinstance(doc, dict):
            raise ValueError(f"{path} 里要是一个 JSON 对象")
        doc = {"owner": self.principal.name} | doc | {"algorithm_id": f"research.{self.principal.session or 'anon'}.{name}"}
        out = self.register(doc, base_dir=path.parent)
        if not out["ok"]:
            raise ValueError("清单不合要求：" + "；".join(f"{e.get('field', '')}：{e['message']}" for e in out["errors"]))
        return {"ref": out["algo_ref"], "kind": "Algorithm", "version": doc.get("version"), "notes": out["pending"],
                "summary": {"capability": doc.get("capability", ""), "code_digest": out["code_digest"][:12]}}

    def put_public_asset(self, ref: str, kind: str, got: dict) -> dict:
        """内容提供方登记随内容带来的公共资产（平台身份）。got 与 ASSETS 的 read 给的一样。"""
        check(self.store, self.principal, "provider.setup", resource=ref)
        return self._put_asset(ref, kind, got)

    def _put_asset(self, ref: str, kind: str, got: dict) -> dict:
        name, cur = ref.rsplit("/", 1)[1], self.store.get_ref(ref)
        sha, old = hashlib.sha256(got["payload"]).hexdigest(), self.store.artifact(cur["artifact_id"]) if cur else None
        same = old is not None and (old["sha256"], old["evidence_kind"]) == (sha, got["evidence_kind"])
        aid = old["artifact_id"] if same else self._import(
            kind, name, got["payload"], got["media_type"], got["evidence_kind"], got.get("provenance"), got.get("summary"),
            attempt=old["attempt"] + 1 if old else 0)                     # 内容没变、只改了证据类型：产物不可变，另立一份
        version = self.store.set_ref(ref, aid, self.principal.name, reason="登记")
        out = {"ref": f"ref:{ref}", "version": version, "artifact_id": aid, "kind": kind, "summary": got.get("summary") or {},
               "notes": list(got.get("notes") or [])}
        if got.get("picture"):
            pic = self._import("AssetPicture", f"{name}-picture", got["picture"], "image/png", got["evidence_kind"], None, {"of": ref},
                               parents=[aid])
            out["picture"] = str(self.media_file(pic))
        return out

    def library(self) -> list[dict]:
        """登记进来的科研资产，公共的与自己的，按类型分：现在是哪一版、从哪来、在几次运行里用过。"""
        from . import providers
        out = []
        for kind, how in providers.importers().items():
            items = []
            for r in self.store.q("SELECT r.* FROM refs r JOIN artifacts a ON a.artifact_id=r.artifact_id WHERE a.kind=? "
                                  "AND a.visibility='public' ORDER BY r.name", (kind,)):
                a = self.store.artifact(r["artifact_id"])
                kids = [self.store.artifact(x["child"]) for x in self.store.q("SELECT child FROM lineage WHERE parent=?", (r["artifact_id"],))]
                extra = a["provenance"].get("extra") or {}
                items.append({
                    "ref": r["name"], "name": r["name"].rsplit("/", 1)[1], "version": r["version"], "artifact_id": a["artifact_id"],
                    "media_type": a["media_type"], "summary": a["summary"], "source": extra.get("source"), "license": extra.get("license"),
                    "at": r["updated_at"], "by": r["updated_by"], "shared": r["updated_by"].startswith("platform"),
                    "picture": next((k["artifact_id"] for k in kids if k and k["kind"] == "AssetPicture"), None),
                    "runs": len({k["run_id"] for k in kids if k and k["run_id"]})})
            out.append({"kind": kind, "title": how.get("title") or kind, "what": how["what"], "items": items})
        return out

    def _import(self, kind: str, name: str, payload: bytes, media: str, evidence: str, provenance: dict | None, summary: dict | None,
                *, attempt: int = 0, parents: list[str] | None = None) -> str:
        return self.store.put_artifact(
            kind=kind, payload=payload, run_id="", attempt=attempt, node="import", output_name=name, evidence_kind=evidence,
            media_type=media, provenance=(provenance or {}) | {"principal": self.principal.name}, summary=summary, parents=parents,
            emit_event=False)["artifact_id"]

    # ------------------------------------------------------------------ 技能（给代理读的做法说明）
    def register_skills_dir(self, name: str, path: str | Path) -> dict:
        """平台登记一个技能目录（里面每个子目录一份 SKILL.md）。能力的提供方在自己的安装步骤里调用。"""
        check(self.store, self.principal, "runtime.configure", f"skills:{name}")
        p = Path(path).expanduser().absolute()
        if not p.is_dir():
            raise ValueError(f"技能目录不存在：{p}")
        self.store.meta(f"skills_dir:{name}", str(p))
        return {"name": name, "path": str(p)}

    def skills(self) -> list[dict]:
        from .agent.skills import discover
        return discover(self.store)

    # ------------------------------------------------------------------ 执行环境
    def runtime_envs(self) -> list[dict]:
        """本机登记的执行环境（名字 → 解释器、搜索路径、可选的执行主机）。本机环境给出解释器当前是否存在；
        远程主机上的环境不在列表时逐个连接检查，available 为 None。"""
        from .ops.jobenv import runtime_envs
        return [e | {"available": None if e.get("host") else Path(e["python"]).exists()} for e in runtime_envs(self.store)]

    def set_runtime_env(self, name: str, python: str | Path, pythonpath: list[str] | None = None, note: str = "", *,
                        host: str = "", workdir: str = "", sync: list[dict] | None = None,
                        env: dict[str, str] | None = None, poll_s: float | None = None,
                        max_gpus: int | None = None, gpu_idle_mib: int | None = None,
                        pass_env: list[str] | tuple[str, ...] = (), secret_env: dict[str, str] | None = None,
                        lost_after_s: float | None = None) -> dict:
        """平台登记一个执行环境：清单用 runtime.env 引用它的名字，清单本身不含机器相关的路径。

        给了 host（ssh 配置里的主机别名，或 localhost 表示本机后台）时，作业在那台主机上后台运行：python、pythonpath、
        workdir 都是主机上的路径；sync 是提交前要同步过去的本机目录 [{"src": 本机目录, "dst": 相对 workdir 的目录}]；
        CUDA_VISIBLE_DEVICES 写 auto 表示每个作业启动时在空闲的显卡里挑一张并预留到作业结束：
        显存占用低于 gpu_idle_mib（默认 1000 MiB）算空闲；max_gpus 是本平台在这台主机上同时占用的显卡上限（不给即不设上限）。
        poll_s 是轮询间隔（默认 5 秒）；连不上主机超过 lost_after_s（默认 1800 秒），运行停在失联，等 cyber recover。

        作业只看得到白名单里的环境变量（ops/jobenv.py），这里登记的三种：env 是字面值；pass_env 只有名字，值取执行主机自己的；
        secret_env 是密钥的引用 {作业里的名字: "env:<平台进程的环境变量>"}，要先授权（grant_secret），值不进实验库。"""
        import json
        import shlex

        from .ops import jobenv
        from .ops.jobs import Remote
        from .schemas.core import RUNTIME_ENV_RE
        check(self.store, self.principal, "runtime.configure", name)
        if not RUNTIME_ENV_RE.match(name):
            raise ValueError("执行环境的名字只能含小写字母、数字、- _")
        env, secret_env = {str(k): str(v) for k, v in (env or {}).items()}, dict(secret_env or {})
        jobenv.check_registration(self.store, name, env, list(pass_env), secret_env)
        if host:
            if not str(workdir).startswith("/"):
                raise ValueError("远程执行环境需要 workdir（主机上的绝对路径）")
            for s_ in sync or []:
                if not Path(s_["src"]).is_dir():
                    raise ValueError(f"要同步的本机目录不存在：{s_['src']}")
            p = Remote(host).sh(f"test -x {shlex.quote(str(python))} && mkdir -p {shlex.quote(str(workdir))}/jobs && echo ok",
                                timeout=60)
            if p.returncode != 0 or "ok" not in p.stdout:
                raise ValueError(f"在 {host} 上找不到可执行的解释器 {python}，或无法创建 {workdir}/jobs：{p.stderr.strip()[-200:]}")
            doc = {"python": str(python), "pythonpath": [str(x) for x in (pythonpath or [])], "host": host,
                   "workdir": str(workdir).rstrip("/"),
                   "sync": [{"src": str(Path(s_["src"]).absolute()), "dst": str(s_["dst"])} for s_ in (sync or [])]}
            if poll_s:
                doc["poll_s"] = float(poll_s)
            if lost_after_s:
                doc["lost_after_s"] = float(lost_after_s)
            if max_gpus:
                doc["max_gpus"] = int(max_gpus)
            if gpu_idle_mib:
                doc["gpu_idle_mib"] = int(gpu_idle_mib)
        else:
            py = Path(python).expanduser()
            if not py.exists():
                raise ValueError(f"解释器不存在：{py}")
            doc = {"python": str(py.absolute()),
                   "pythonpath": [str(Path(x).expanduser().absolute()) for x in (pythonpath or [])]}
        doc |= {"schema_version": jobenv.SCHEMA, "env": env, "pass_env": list(pass_env), "secret_env": secret_env,
                "note": note, "set_by": self.principal.name, "set_at": utcnow()}
        self.store.meta(jobenv.META_PREFIX + name, json.dumps(doc, ensure_ascii=False))
        self.store.log_access(self.principal, "runtime.configure", name, True, f"{host + ':' if host else ''}{doc['python']}")
        return {"name": name} | doc

    # 密钥的授权：只存名字、谁、什么时候，不经手值
    def grant_secret(self, name: str, runtime: str) -> dict:
        """平台授权：执行环境 runtime 的作业可以用密钥 name（平台进程的环境变量）。登记执行环境与启动作业时都核对。"""
        from .ops import jobenv
        from .schemas.core import RUNTIME_ENV_RE
        check(self.store, self.principal, "secret.grant", runtime)
        if not RUNTIME_ENV_RE.match(runtime or ""):
            raise ValueError("执行环境的名字只能含小写字母、数字、- _")
        out = jobenv.grant(self.store, runtime, name, self.principal.name)
        self.store.log_access(self.principal, "secret.grant", f"{runtime}:{name}", True, "授权")
        return out

    def revoke_secret(self, name: str, runtime: str) -> dict:
        """平台收回授权：之后启动的作业拿不到；已经在跑的不受影响。"""
        from .ops import jobenv
        check(self.store, self.principal, "secret.grant", runtime)
        jobenv.revoke(self.store, runtime, name)
        self.store.log_access(self.principal, "secret.grant", f"{runtime}:{name}", True, "收回")
        return {"name": name, "runtime": runtime}

    def secret_grants(self) -> list[dict]:
        """密钥的授权，以及那个环境变量现在有没有设置（不读它的值）。"""
        import os

        from .ops import jobenv
        return [g | {"present": bool(os.environ.get(g["name"]))} for g in jobenv.grants(self.store)]

    def _hosted_env(self, name: str) -> dict:
        from .ops.jobenv import runtime_env
        env = runtime_env(self.store, name)
        if not env:
            raise KeyError(f"执行环境 {name!r} 没有登记")
        if not env.get("host"):
            raise ValueError(f"执行环境 {name!r} 在本机前台运行，没有主机上的作业目录")
        return env

    def runtime_jobs(self, name: str) -> dict:
        """执行环境所在主机上，本平台的作业目录：状态、占用空间、最后改动距今多久、显卡、输出是否已取回。"""
        from .ops.jobs import Remote, list_jobs
        check(self.store, self.principal, "runtime.inspect", name)
        env = self._hosted_env(name)
        rows = list_jobs(Remote(env["host"]), env["workdir"])
        return {"name": name, "host": env["host"], "workdir": env["workdir"], "jobs": rows,
                "total_kb": sum(r["kb"] for r in rows), "running": sum(r["state"] == "running" for r in rows)}

    def runtime_gc(self, name: str, older_than_days: float = 7.0, dry_run: bool = False) -> dict:
        """平台：删除主机上已结束且超过期限的作业目录（正在运行的不动），并清掉失效的显卡预留。"""
        from .ops.jobs import Remote, gc_jobs
        check(self.store, self.principal, "runtime.configure", name)
        env = self._hosted_env(name)
        out = gc_jobs(Remote(env["host"]), env["workdir"], older_than_s=float(older_than_days) * 86400.0, dry_run=dry_run)
        if not dry_run:
            self.store.log_access(self.principal, "runtime.gc", name, True,
                                  f"删除 {len(out['removed'])} 个作业目录，{out['freed_kb']} KB")
        return {"name": name, "host": env["host"], "dry_run": dry_run} | out

    # ------------------------------------------------------------------ runs
    def plan(self, spec: dict | RunSpec, **kw) -> dict:
        from .graph import plan
        spec = spec if isinstance(spec, RunSpec) else RunSpec.model_validate(spec)
        return plan(self.store, self.principal, spec, **kw)

    def run(self, spec: dict | RunSpec, *, detach: bool = False, project_id: str | None = None, **kw) -> dict:
        """project_id：登记成功就把运行挂到这个研究项目下。被拒的没有运行可挂；幂等键重复的，挂上原来的那个。"""
        put = self._into(project_id)
        sub = runner.submit(self.store, self.principal, spec, **kw)
        put("run", sub["run_id"])
        if sub["status"] == "rejected" or sub["duplicate"]:
            return sub | {"result": (self.store.run(sub["run_id"]) or {}).get("result") if sub["run_id"] else None}
        if detach:
            pid = runner.spawn_worker(self.store, sub["run_id"], principal=self.principal)
            return sub | {"detached_pid": pid}
        return sub | {"result": runner.execute(self.store, self.principal, sub["run_id"])}

    def replay(self, run_id: str, *, domain: str | None = None, pins: dict | None = None, detach: bool = False) -> dict:
        base = self.store.run(run_id)
        if base is None:
            raise KeyError(run_id)
        spec = RunSpec.model_validate(base["spec"])
        if domain:
            over = {}
            for n in spec.nodes:
                if "domain" in n.config or n.op in ("builtin.policy.execute", "builtin.bench.evaluate"):
                    over[f"{n.id}.config.domain"] = domain
            spec = experiments.apply_overrides(spec, over)
        return self.run(spec, mode="replay", base_run=run_id, pins=pins, detach=detach)

    def status(self, run_id: str, events_limit: int = 2000) -> dict:
        r = self.store.run(run_id)
        if r is None:
            raise KeyError(run_id)
        nodes = self.store.node_runs(run_id)
        latest = {}
        for n in nodes:
            latest[n["node"]] = n
        arts = self.artifacts(run_id)
        ledger = self.store.ledger_entries(run_id=run_id)
        # 事件取“最近” N 条（按 gseq 升序返回）：超长运行也能看到 run.finished / node.failed 等最新事件；
        # 更早的事件用 events_total 提示，经 /api/events?run=&before= 向前翻页。
        n_ev = max(1, int(events_limit))
        rows = self.store.q("SELECT * FROM events WHERE run_id=? ORDER BY gseq DESC LIMIT ?", (run_id, n_ev))
        events = [self.store._event_row(x) for x in reversed(rows)]
        total = self.store.q1("SELECT COUNT(*) n FROM events WHERE run_id=?", (run_id,))["n"]
        return {"run": self._run_brief(r) | {"plan": r.get("plan"), "result": r.get("result"), "spec": r.get("spec")},
                "attempts": self.store.attempts(run_id), "nodes": list(latest.values()), "artifacts": arts,
                "ledger": ledger, "events": events, "events_total": total}

    def events(self, run_id: str | None = None, after: int = 0, limit: int = 500) -> list[dict]:
        return self.store.events(run_id, after=after, limit=limit)

    def cancel(self, run_id: str) -> dict:
        return runner.cancel(self.store, self.principal, run_id)

    def retry(self, run_id: str) -> dict:
        return runner.retry(self.store, self.principal, run_id)

    def recover(self, resume: bool = True, detach: bool = False) -> list[dict]:
        return runner.recover(self.store, self.principal, resume=resume, detach=detach)

    def confirm_stopped(self, run_id: str, reason: str) -> dict:
        """平台身份确认：一个失联的运行，它的作业确实停了。"""
        return runner.confirm_stopped(self.store, self.principal, run_id, reason)

    def runs(self, limit: int = 100, project_id: str | None = None, **kw) -> list[dict]:
        if project_id:
            kw["within"] = projects.within(self.store, project_id, "run")
        return [self._run_brief(r) for r in self.store.runs(limit=limit, **kw)]

    # ------------------------------------------------------------------ artifacts
    def _visible(self, a: dict) -> bool:
        v = a["visibility"]
        if v == "public":
            return True
        if v == "auditor":
            return self.principal.role == "auditor" and self.principal.authenticated
        return self.principal.role == "platform" and self.principal.authenticated

    def artifacts(self, run_id: str | None = None, kind: str | None = None, limit: int = 500) -> list[dict]:
        out = []
        for a in self.store.artifacts(run_id=run_id, kind=kind, limit=limit):
            if self._visible(a):
                out.append(a | {"stale": self.store.staleness(a["artifact_id"])})
            else:
                out.append({k: a[k] for k in ("artifact_id", "kind", "run_id", "node", "visibility", "created_at")}
                           | {"sealed": True})
        return out

    def artifact(self, aid: str) -> dict:
        a = self.store.artifact(aid)
        if a is None:
            raise KeyError(aid)
        if not self._visible(a):
            self.store.log_access(self.principal, "artifact.read", aid, False, f"可见性 {a['visibility']}")
            raise PermissionDenied(f"artifact.read:{a['visibility']}", self.principal, "该产物仅限独立评测角色")
        ok, why = self.store.verify_artifact(aid)
        children = [r["child"] for r in self.store.q("SELECT child FROM lineage WHERE parent=?", (aid,))]
        return a | {"parent_ids": self.store.parents(aid), "stale": self.store.staleness(aid), "sources": self.store.sources(aid),
                    "integrity": {"ok": ok, "detail": why}, "children": children}

    def media_file(self, aid: str) -> Path | None:
        """视频与图片产物：一个带扩展名、能直接打开的文件路径（指向不可变的资产文件）。别的类型没有。"""
        import mimetypes
        a = self.artifact(aid)
        ext = mimetypes.guess_extension(a["media_type"] or "") if (a["media_type"] or "").startswith(("video/", "image/")) else None
        if not ext or not a["integrity"]["ok"]:
            return None
        link = self.store.home / "media" / f"{aid}{ext}"
        link.parent.mkdir(mode=0o700, exist_ok=True)
        if not link.is_symlink():
            link.symlink_to(self.store.cas.path_for(a["sha256"]))
        return link

    def read_artifact(self, aid: str) -> Any:
        a = self.artifact(aid)
        if a["media_type"] == "application/json":
            return self.store.read_json(aid)
        if a["media_type"] == "application/x-npz":
            return self.store.read_npz(aid)
        return self.store.read_bytes(aid)

    def lineage(self, aid: str) -> dict:
        self.artifact(aid)
        anc = self.store.ancestors(aid)
        des = self.store.descendants(aid)
        nodes = {}
        for x in [aid, *anc, *des]:
            a = self.store.artifact(x)
            if a:
                nodes[x] = {k: a[k] for k in ("artifact_id", "kind", "run_id", "node", "evidence_kind", "created_at")}
        edges = [{"child": r["child"], "parent": r["parent"], "role": r["role"]} for r in self.store.q(
            "SELECT * FROM lineage WHERE child IN (%s)" % ",".join("?" * len(nodes)), list(nodes))] if nodes else []
        return {"root": aid, "nodes": list(nodes.values()), "edges": edges}

    def invalidate(self, aid: str, reason: str) -> dict:
        """作废一个产物。返回受影响的后代产物、对照与实验（它们的报告因此失效）、研究记忆条目（依据因此要复核）。"""
        check(self.store, self.principal, "invalidate", aid)
        des = self.store.invalidate(aid, reason, self.principal.name)
        s, hit, every = self.store, {aid, *des}, -1               # LIMIT -1：不限条数
        return {"artifact_id": aid, "affected_descendants": des,
                "affected_comparisons": [c["comparison_id"] for c in s.comparisons(every) if c["report_artifact"] in hit],
                "affected_experiments": [e["experiment_id"] for e in s.experiments(every) if e["report_artifact"] in hit],
                "affected_memory": [m["item_id"] for m in s.memory(limit=every) if memory.cited_artifacts(s, m) & hit]}

    def lineage_backfill(self, apply: bool = False) -> dict:
        """给没有登记上游血缘的旧报告补血缘：只补能可靠还原的，默认只演练（backfill.py）。"""
        from . import backfill
        check(self.store, self.principal, "lineage.backfill")
        return backfill.run(self.store, self.principal, apply=apply)

    def report_state(self, aid: str | None) -> dict:
        """一份对照或实验报告现在怎么样：staleness 是过期的原因（作废、命名版本前移）；untraceable 表示报告没有登记上游血缘，
        它用到的产物作废了也传不到它。还没有报告时都是空的。"""
        return {"staleness": self.store.staleness(aid) if aid else [],
                "untraceable": bool(aid) and not self.store.parents(aid)}

    # ------------------------------------------------------------------ twins / targets / probes
    def twins(self) -> list[dict]:
        out = []
        for tpl in TEMPLATES:
            ref = f"twin/{tpl}"
            head = self.store.get_ref(ref)
            hist = self.store.ref_history(ref)
            cands = [a for a in self.store.artifacts(kind="TwinSpec", limit=500) if a["summary"].get("label", "")
                     .startswith(tpl)]
            out.append({"template": tpl, "ref": ref, "head": head, "history": hist,
                        "versions": [{"artifact_id": a["artifact_id"], "label": a["summary"].get("label"),
                                      "origin": a["summary"].get("origin"), "run_id": a["run_id"],
                                      "created_at": a["created_at"], "params": (self.store.read_json(a["artifact_id"]) or {}).get("params"),
                                      "fitted": a["summary"].get("fitted"), "evidence_kind": a["evidence_kind"],
                                      "is_head": head and head["artifact_id"] == a["artifact_id"]} for a in cands],
                        "param_specs": [p.model_dump(mode="json") for p in TEMPLATES[tpl].param_specs],
                        "backend": TEMPLATES[tpl].backend, "evidence_kind": TEMPLATES[tpl].evidence_kind,
                        "description": TEMPLATES[tpl].description})
        return out

    def promote_twin(self, aid: str, reason: str, evidence: dict | None = None) -> dict:
        """把候选 Twin 晋升为主版本（需平台/负责人；要求留出验证证据且 accept=True）。"""
        check(self.store, self.principal, "twin.promote", aid)
        a = self.store.artifact(aid)
        if not a or a["kind"] != "TwinSpec":
            raise KeyError(f"{aid} 不是 TwinSpec")
        spec = self.store.read_json(aid)
        ev = evidence or {}
        if hid := ev.get("holdout_report"):
            rep = self.store.read_json(hid)
            if not rep.get("accept") or rep.get("twin_candidate") != aid:
                raise ValueError("留出验证未支持该候选（accept=False 或报告不对应该候选）")
        elif spec.get("origin") == "fit":
            raise ValueError("拟合候选晋升需提供 holdout_report 证据")
        ref = f"twin/{spec['template']}"
        before = self.store.get_ref(ref)
        ver = self.store.set_ref(ref, aid, self.principal.name, reason, ev)
        affected = []
        if before:
            affected = self.store.descendants(before["artifact_id"])
        return {"ref": ref, "version": ver, "artifact_id": aid,
                "previous": before["artifact_id"] if before else None,
                "stale_descendants_of_previous": len(affected),
                "note": "下游以旧版本 Twin 生成的产物在面板中标记为过期（ref 已前移）"}

    def targets(self) -> list[dict]:
        return self.store.targets()

    def template_of(self, target: str):
        """探测一个目标用哪个孪生模板：目标登记的那个；开发仿真（source）不是登记的目标，用第一个。没有装内容时为 None。"""
        t = self.store.target(target)
        return TEMPLATES.get(t["template"]) if t else next(iter(TEMPLATES.values()), None)

    def probe(self, target: str, probe: dict | ProbeSpec, *, twin: str | None = None, template: str | None = None) -> dict:
        """交互式单次探测（记为单节点运行，Hidden 扣 1 次探测预算）。"""
        p = probe if isinstance(probe, ProbeSpec) else ProbeSpec.model_validate(probe)
        if template is None and (tpl := self.template_of(target)):
            template = tpl.template_id
        nodes = [{"id": "probes", "op": "builtin.probe.design",
                  "config": {"set": "custom", "custom": [p.model_dump(mode="json")], "template": template}},
                 {"id": "obs", "op": "builtin.target.probe", "inputs": {"probes": "probes.probes"},
                  "config": {"target": target}}]
        if target == "source":
            nodes[1]["inputs"]["twin"] = twin or f"ref:twin/{template}"
        spec = {"schema_version": "RunSpec.v1", "title": f"探测 {p.probe_id} @ {target}", "pipeline": "B",
                "nodes": nodes, "budget": {"hidden_probes": 1.0} if target != "source" else {},
                "tags": {"interactive": "probe"}}
        out = self.run(spec)
        res = out.get("result") or {}
        return {"run_id": out.get("run_id"), "status": res.get("status") or out.get("status"),
                "errors": out.get("errors"),
                "observations": (res.get("outputs") or {}).get("obs.observations"), "failure": res.get("failure"),
                "remaining": self.budget(target) if target != "source" else None}

    def observation(self, aid: str) -> list[dict]:
        a = self.artifact(aid)
        obs: dict[str, dict] = {}
        for k, v in self.store.read_npz(aid).items():       # 数组名是 <第几条探测>__<通道>
            i, _, name = k.partition("__")
            obs.setdefault(i, {})[name] = np.asarray(v)
        return [{"probe": p, **obs[i]} for p, i in zip(a["summary"].get("probes", [{}] * len(obs)), sorted(obs))]

    def budget(self, target: str | None = None) -> list[dict]:
        """受限资源的台账：隐藏目标的（target:…）与内容提供方自己的（budget:…）。运行自己声明的（run:…）不列。"""
        rows = self.store.ledgers()
        return ([r for r in rows if r["ledger_id"].startswith("target:" + (target or ""))]
                + [r for r in rows if r["ledger_id"].startswith("budget:") and (not target or target in r["ledger_id"])])

    def grant(self, ledger_id: str, amount: float, note: str = "") -> dict:
        """追加预算：数额是有限的正数，账本要已经存在。"""
        check(self.store, self.principal, "budget.grant", ledger_id)
        amount = float(amount)
        if not (math.isfinite(amount) and amount > 0):
            raise ValueError(f"授予的数额要是有限的正数，收到 {amount:g}")
        with self.store.tx() as c:
            if not c.execute("UPDATE ledgers SET granted=granted+? WHERE ledger_id=?", (amount, ledger_id)).rowcount:
                raise KeyError(f"没有这个预算账本：{ledger_id}")
            c.execute("INSERT INTO ledger_entries(ledger_id,run_id,node,amount,kind,reason,principal,ts) "
                      "VALUES(?,?,?,?,?,?,?,?)", (ledger_id, "", "", amount, "grant", note, self.principal.name, utcnow()))
        return self.store.ledger(ledger_id)

    # ------------------------------------------------------------------ bench
    def tasks(self) -> list[dict]:
        return [self._task_brief(t) for t in self.store.tasks()]

    def task(self, task_id: str) -> dict:
        t = self.store.task(task_id)
        if not t:
            raise KeyError(task_id)
        return self._task_brief(t) | {"versions": [{"version": v["version"], "status": v["status"],
                                                    "digest": v["_digest"], "frozen_at": v.get("frozen_at")}
                                                   for v in self.store.task_versions(task_id)],
                                      "evaluations": self.store.evaluations(task_id=task_id, limit=50)}

    def freeze_task(self, task_id: str) -> dict:
        from .bench import freeze
        check(self.store, self.principal, "task.freeze", task_id)
        return self._task_brief(freeze(self.store, task_id, self.principal.name))

    def propose_task_version(self, task_id: str, changes: dict) -> dict:
        """评测负责人：在最新版本上开新草案（如调整阈值）；冻结前确定，旧版本与其结果保留。"""
        from .bench import propose_version
        check(self.store, self.principal, "task.edit", task_id)
        return self._task_brief(propose_version(self.store, task_id, changes, self.principal.name))

    def audit(self, candidate: str, *, audit_target: str | None = None, split: str = "dev",
              episodes_per_seed: int = 5) -> dict:
        """不点名 audit_target，就用候选那个机器人模板的审计环境；推不出唯一的一个，用审计算子自己的默认值。"""
        audit_target = audit_target or self._audit_target(candidate)
        spec = {"schema_version": "RunSpec.v1", "title": f"独立 Audit · {candidate[:14]}", "pipeline": "audit",
                "nodes": [{"id": "audit", "op": "builtin.audit.evaluate",
                           "inputs": {"candidate": f"artifact:{candidate}"},
                           "config": {"split": split, "episodes_per_seed": episodes_per_seed}
                           | ({"audit_target": audit_target} if audit_target else {})}],
                "tags": {"audit": "independent"}}
        return self.run(spec)

    def _audit_target(self, candidate: str) -> str | None:
        try:
            controller = self.store.read_json(candidate)["items"]["controller"]["artifact_id"]
            robot = self.store.read_json(controller)["robot"]
        except (KeyError, TypeError, ValueError, OSError):       # 没有这个产物，或者它不是候选：由算子报错
            return None
        found = [t["target_id"] for t in self.store.targets() if t["role"] == "audit" and t["template"] == robot]
        return found[0] if len(found) == 1 else None

    # ------------------------------------------------------------------ experiments / compare
    def experiment(self, spec: dict | ExperimentSpec, *, run: bool = True, detach: bool = False,
                   project_id: str | None = None) -> dict:
        put = self._into(project_id)
        return experiments.launch(self.store, self.principal, spec, run=run, detach=detach,
                                  on_submitted=lambda eid: put("experiment", eid))

    def experiment_report(self, eid: str) -> dict:
        return experiments.compare_experiment(self.store, self.principal, eid)

    def experiments(self) -> list[dict]:
        return [e | self.report_state(e["report_artifact"]) for e in self.store.experiments()]

    def compare(self, run_a: str, run_b: str, *, project_id: str | None = None, **kw) -> dict:
        put = self._into(project_id)
        rep = experiments.compare_runs(self.store, self.principal, run_a, run_b, **kw)
        put("comparison", rep.get("comparison_id"))
        return rep

    def comparisons(self, limit: int = 100) -> list[dict]:
        return [c | self.report_state(c["report_artifact"]) for c in self.store.comparisons(limit)]

    # ------------------------------------------------------------------ memory / feedback
    def memory_add(self, kind: str, title: str, body: str = "", *, project_id: str | None = None, **kw) -> dict:
        put = self._into(project_id)
        item = memory.add(self.store, self.principal, kind, title, body, **kw)
        put("memory", item["item_id"])
        return item

    def memory_status(self, item_id: str, status: str, evidence: dict | None = None, note: str = "") -> dict:
        return memory.set_status(self.store, self.principal, item_id, status, evidence=evidence, note=note)

    def memory_link(self, item_id: str, **links) -> dict:
        return memory.link(self.store, self.principal, item_id, **links)

    def memory(self, kind: str | None = None, session: str | None = None, project_id: str | None = None) -> list[dict]:
        within = projects.within(self.store, project_id, "memory") if project_id else None
        return [m | self._evidence(m) for m in self.store.memory(kind=kind, session=session, within=within)]

    def _evidence(self, item: dict) -> dict:
        """研究记忆条目的 evidence_status 一项：它的依据现在怎么样。没有依据的条目没有这一项。"""
        st = memory.evidence_status(self.store, item)
        return {"evidence_status": st} if st else {}

    def feedback_export(self, run_id: str) -> dict:
        return feedback.export(self.store, self.principal, run_id)

    # ------------------------------------------------------------------ 研究项目（可选，规则见 projects.py）
    def create_project(self, title: str, goal: str, notes: str = "") -> dict:
        return projects.create(self.store, self.principal, title, goal, notes)

    def revise_project(self, pid: str, *, base_revision: int | None, reason: str, **fields) -> dict:
        """fields：title、goal、notes，只给要改的。"""
        return projects.revise(self.store, self.principal, pid, base_revision=base_revision, reason=reason, **fields)

    def link_project(self, pid: str, ref_kind: str, ref_id: str, *, reason: str = "", unlink: bool = False) -> dict:
        """ref_kind 取 run、experiment、comparison、memory。"""
        return projects.link(self.store, self.principal, pid, ref_kind, ref_id, reason=reason, unlink=unlink)

    def project(self, pid: str, *, revision: int | None = None, **kw) -> dict:
        """一个项目现在的样子；点名 revision 就只给那一版的内容。"""
        return projects.get(self.store, pid, revision) if revision is not None else projects.describe(self.store, pid, **kw)

    def projects(self) -> list[dict]:
        return projects.listing(self.store)

    # ------------------------------------------------------------------ 研究团队与研究经验（org/team.py、org/roles.py、lessons.py）
    def register_roles_dir(self, name: str, path: str | Path) -> dict:
        """平台登记一个角色模板目录（里面每个角色一份 <角色>.json）。内容提供方在自己的安装步骤里调用。"""
        check(self.store, self.principal, "runtime.configure", f"roles:{name}")
        p = Path(path).expanduser().absolute()
        if not p.is_dir():
            raise ValueError(f"角色目录不存在：{p}")
        self.store.meta(f"roles_dir:{name}", str(p))
        return {"name": name, "path": str(p)}

    def team_roles(self, include_retired: bool = False) -> list[dict]:
        from .org import roles
        return roles.roster(self.store, include_retired=include_retired)

    def team_role(self, role: str) -> dict:
        from .org import roles
        return roles.get(self.store, role) | {"history": roles.history(self.store, role)}

    def team_set_role_status(self, role: str, status: str, reason: str) -> dict:
        from .org import roles
        return roles.set_status(self.store, self.principal, role, status, reason)

    def team_export(self, host: str, out_dir: str | Path, roles_: list[str] | None = None) -> list[str]:
        from .org import roles
        return roles.export(self.store, host, out_dir, roles=roles_)

    def team_delegate(self, project_id: str, doc: dict, *, from_instance: str = "user", define_role: dict | None = None,
                      to_instance: str | None = None) -> dict:
        from .org import team
        return team.delegate(self.store, self.principal, project_id, doc, from_instance=from_instance, define_role=define_role,
                             to_instance=to_instance)

    def team_report(self, delegation_id: str, doc: dict) -> dict:
        from .org import team
        return team.report(self.store, self.principal, delegation_id, doc)

    def team_brief(self, delegation_id: str) -> dict:
        from .org import team
        return team.brief(self.store, delegation_id)

    def team_instance(self, instance_id: str) -> dict:
        from .org import team
        return team.instance(self.store, instance_id)

    def team_view(self, project_id: str, *, detail: bool = False) -> dict:
        from .org import team
        return team.project_view(self.store, project_id, detail=detail)

    def team_timeline(self, project_id: str) -> list[dict]:
        from .org import team
        return team.timeline(self.store, project_id)

    def lesson_record(self, doc: dict, *, project_id: str | None = None) -> dict:
        put = self._into(project_id)
        out = lessons.record(self.store, self.principal, doc)
        if not out["duplicate"]:
            put("memory", out["item_id"])
        return out

    def lesson_search(self, query: str | None = None, **kw) -> list[dict]:
        return lessons.search(self.store, query, **kw)

    def memory_read(self, item_id: str) -> dict:
        return lessons.read(self.store, item_id)

    def _into(self, project_id: str | None):
        """带着项目编号做一件事：先核对项目存在、有权往里挂，返回做成之后用来挂的函数。没有给项目就什么也不做。"""
        if not project_id:
            return lambda kind, ref_id: None
        projects.check_linkable(self.store, self.principal, project_id)
        return lambda kind, ref_id: ref_id and projects.link(self.store, self.principal, project_id, kind, ref_id)

    def modules(self) -> list[dict]:
        return modules.modules()

    def activity(self, limit: int = 200) -> dict:
        """外部科研 CC 活动：会话、运行、预算消耗、记忆条目、拒绝记录。"""
        runs = []
        for r in self.store.runs(limit=limit):
            if not (r["role"] == "researcher" or r["session"]):
                continue
            b = self._run_brief(r)
            me = (r.get("result") or {}).get("metric_evidence") or {}
            # 关键指标的证据是否含 fixture（合成输入）血缘：前端据此标“含合成输入”
            b["metric_lineage"] = {k: bool((me.get(k) or {}).get("fixture_lineage")) for k in b["metrics"]}
            runs.append(b)
        mem = self.store.memory(limit=limit)
        # 预算消耗按（身份, 账本）分组：账本 = 目标 × 账户 × 资源（探测次数与评测 episode 单位不同，不能相加）
        spend: dict[tuple[str, str], dict] = {}
        for e in self.store.q(
                "SELECT e.principal, e.ledger_id, l.scope, l.resource, e.kind, COUNT(*) n, SUM(e.amount) amt "
                "FROM ledger_entries e JOIN ledgers l ON l.ledger_id = e.ledger_id "
                "WHERE l.scope LIKE 'target:%' AND e.kind IN ('debit', 'rejected') "
                "GROUP BY e.principal, e.ledger_id, e.kind ORDER BY e.ledger_id, e.principal"):
            who = e["principal"] or "?"
            lid = e["ledger_id"]
            target = e["scope"].split(":", 1)[1]
            middle = lid.split(":", 1)[1].rsplit(":", 1)[0] if lid.count(":") >= 2 else ""
            d = spend.setdefault((who, lid), {
                "principal": who, "ledger_id": lid, "target": target,
                "account": middle[len(target) + 1:] if middle.startswith(target + "/") else "",
                "resource": e["resource"], "debit": 0.0, "debits": 0, "rejected": 0, "rejected_amount": 0.0})
            if e["kind"] == "debit":
                d["debit"] += float(e["amt"] or 0)
                d["debits"] += int(e["n"])
            else:
                d["rejected"] += int(e["n"])
                d["rejected_amount"] += float(e["amt"] or 0)
        # 面板只读浏览（viewer）的被拒读取单独计数，不混入科研隔离证据
        denials = [dict(x) for x in self.store.q(
            "SELECT * FROM access_log WHERE allowed=0 AND COALESCE(role,'')!='viewer' ORDER BY id DESC LIMIT 50")]
        viewer_denials = self.store.q1(
            "SELECT COUNT(*) n FROM access_log WHERE allowed=0 AND role='viewer'")["n"]
        return {"runs": runs, "memory": mem, "spend": list(spend.values()),
                "denials": denials, "viewer_denials": viewer_denials,
                "research_algorithms": [a for a in self.algorithms() if a["namespace"] == "research"]}

    # ------------------------------------------------------------------ 组织观测（代理、父子关系与调用；不作授权依据）
    def observe(self, obs: dict | list[dict]) -> dict:
        """写入宿主报来的观测，一条或一批（有一条不合格就一条也不写）。经这里写的，谁来写都只是 observed。"""
        check(self.store, self.principal, "org.observe")
        return org.record(self.store, self.principal, obs)

    def observations(self, host: str | None = None, host_session: str | None = None, agent_instance: str | None = None,
                     call_id: str | None = None, run_id: str | None = None, limit: int | None = 500) -> list[dict]:
        """查组织观测，先写的在前，最多最近 limit 条。（探测得到的观测在 observation。）"""
        return org.query(self.store, host=host, host_session=host_session, agent_instance=agent_instance, call_id=call_id,
                         run_id=run_id, limit=limit)

    def org_agents(self, host: str | None = None, host_session: str | None = None) -> list[dict]:
        """观测到的代理实例，一个一行；对不到代理的观测另成一行。"""
        return org.agents(self.store, host, host_session)

    def agent_chain(self, host: str, host_session: str, agent_instance: str) -> dict:
        """一个代理的父级链：停在 root（完整）、unknown 或 conflict。"""
        return org.chain(self.store, host, host_session, agent_instance)
