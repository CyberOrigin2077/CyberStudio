"""可视化研发控制中心的本地服务：只读 JSON API + 静态前端（web/）。

- 默认只绑 127.0.0.1；所有读取以 viewer 身份经过服务层（公开产物可读，auditor/platform 产物只显示“封存”）；
- 唯一写接口 POST /api/runs/<id>/cancel，仅接受本机请求，以 platform 身份执行（需能读取 vault 令牌）；
- 面板数据全部来自实验库：没有记录就返回空，前端显示“尚无运行/未评测/等待接入”，不生成任何指标。
"""
from __future__ import annotations

import errno
import hashlib
import json
import math
import mimetypes
import queue
import re
import sys
import threading
import traceback
from collections import OrderedDict
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

import numpy as np

from . import content, onboard, providers, registry
from .config import PACKAGE_DIR, SOURCE_ROOT, AuthenticationError, resolve_principal
from .ids import canon_json
from .org import process
from .registry import code_id
from .security import PermissionDenied
from .service import Cyber
from .store import Store
from .store.cas import npz_load

WEB_DIR = PACKAGE_DIR / "web"                 # 面板的静态文件随包安装
_DOC_ROOT = SOURCE_ROOT or PACKAGE_DIR        # 文档与设计原型只在源码检出里有；装成包时相应页面为空
BLUEPRINT = _DOC_ROOT / "CyberStudio-v0.1.html"
MAX_POINTS = 700
# 输入边界与响应上限（只读接口也不能被一个参数拖成全表扫描或超大响应）
MAX_POINTS_CAP = 5000          # /series?max= 的上限
RUNS_LIMIT_CAP = 1000          # /runs?limit=
EVENTS_LIMIT_CAP = 2000        # /events?limit=
RUN_EVENTS_TAIL = 500          # 运行详情只带最近 N 条事件，更早的经 /events?run=&before= 翻页
LINEAGE_NODES_CAP = 2000       # /lineage/<id> 节点上限
MEDIA_TYPES = ("video/mp4", "video/webm", "image/png", "image/jpeg", "image/webp")      # 面板能直接播放、显示的产物
JSON_BYTES_CAP = 8 * 1024 * 1024   # /artifacts/<id>/json 的产物大小上限
MEMORY_SCAN_CAP = 5000         # 实验摘要关联研究记忆时最多扫描的条目数（按更新时间倒序）
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:@+-]{0,127}$")

SKIP_KEYS = {"qpos_full", "frames", "state", "next_state", "action", "contact", "terminated", "truncated", "dt"}

# 面板要认的名字由内容给（content.py）。没有内容时都是空的，页面显示“尚无”
_NAMES = content.PANEL
CHANNELS = _NAMES.get("channels", {})                # 数组名 → 各列的名字
PIPELINE_MAP = _NAMES.get("pipelines", {})           # 管线拓扑节点 → 实际 DAG 节点与算子（叠加真实状态用）
EVAL_ROLE = _NAMES.get("eval_roles", {})             # 评测节点在管线中的角色（总览“修正前 / 修正后”、性能演进分组用）
AUDIT_TASK, AUDIT_TARGET = _NAMES.get("audit_task"), _NAMES.get("audit_target")    # 管线 B 独立验收：协议任务与默认验收环境
REAL_TARGET = _NAMES.get("real_target")              # 真实硬件
HOLDOUT_ALGO = _NAMES.get("holdout_algorithm", "")   # 模型留出检验的算法（实验摘要的 holdout_code_version 只按它的代码版本序号给出）
EVAL_ALGO = _NAMES.get("eval_algorithm", "")         # 多种子控制评测的算法（“评测代码第 N 版”的当前版本按它给出）

# 引擎 → (英文名, 中文名, 负责团队, 归入该引擎的未决事项类别)
ENGINE_INFO = {
    "A": ("CyberAgent", "自主研究底座", "平台组", {"agent"}),
    "R": ("CyberRetarget", "动作重定向", "Retarget 团队", {"retarget"}),
    "M": ("CyberMimic", "跟踪控制", "Mimic 团队", {"mimic"}),
    "S": ("Shared", "共享基础设施（孪生 · 仿真 · 评测 · 目标）", "平台组", {"twin", "bench", "infra", "hardware", "hands"}),
}

PENDING_DOC = _DOC_ROOT / "docs" / "PENDING.md"
# 开发者区可读的现行文档（只读白名单；不接受任意路径）。内容扩展声明的文档另加，见 docs()
DOCS = {"status": ("STATUS.md", "项目状态记录"), "pending": ("PENDING.md", "待确认事项"),
        "architecture": ("ARCHITECTURE.md", "系统架构"), "contracts": ("CONTRACTS.md", "接入契约"),
        "research-guide": ("RESEARCH_GUIDE.md", "科研接口指南"), "hands-plan": ("HANDS_BENCHMARKS_PLAN.md", "多指手与基准接入计划")}
# 待确认事项 → 类别。只做归类：事项、负责人与现状逐字取自 docs/PENDING.md
PENDING_AREA = {"P-1": "twin", "P-2": "twin", "P-3": "agent", "P-4": "bench", "P-5": "bench", "P-6": "retarget",
                "P-7": "retarget", "P-8": "mimic", "P-9": "hardware", "P-10": "infra", "P-11": "agent",
                "P-12": "agent", "P-13": "infra", "P-14": "infra", "P-15": "agent", "P-16": "agent", "P-17": "hands",
                "P-18": "bench", "P-19": "hands", "P-20": "hardware", "P-21": "infra", "P-22": "infra",
                "P-23": "bench", "P-24": "mimic", "P-25": "infra", "P-26": "mimic"}


def metric_sense(metric: str) -> int:
    """指标方向：+1 越大越好，−1 越小越好，0 未定义（与前端一致，只看去掉 node/ 前缀后的键）。"""
    key = (metric or "").split("/")[-1]
    if re.search(r"success_rate|improvement|interface_ok|registered", key):
        return 1
    if re.search(r"^cost\.|rmse|lag|_ms$|residual_scale|err|violation|drop|fail", key):
        return -1
    return 0


def _stats(v: list[float]) -> dict:
    """逐回合数值的离散度：n、均值、样本标准差（n≥2）、最小、最大。"""
    n = len(v)
    mean = sum(v) / n
    std = math.sqrt(sum((x - mean) ** 2 for x in v) / (n - 1)) if n > 1 else None
    return {"n": n, "mean": _num(mean), "std": _num(std) if std is not None else None, "min": _num(min(v)), "max": _num(max(v))}


def _md_plain(s: str) -> str:
    s = re.sub(r"`([^`]*)`", r"\1", s)
    s = re.sub(r"\*\*([^*]*)\*\*", r"\1", s)
    return s.strip()


def _pending_items() -> list[dict]:
    """docs/PENDING.md 的待确认事项表（| ID | 事项 | 负责人 | 现状 | 影响 |）；文件缺失时为空。"""
    try:
        text = PENDING_DOC.read_text(encoding="utf-8")
    except OSError:
        return []
    out = []
    for line in text.splitlines():
        m = re.match(r"^\|\s*(P-\d+)\s*\|(.*)\|\s*$", line)
        if not m:
            continue
        cells = [_md_plain(c) for c in m.group(2).split("|")]
        if len(cells) < 4:
            continue
        state = cells[2]
        out.append({"id": m.group(1), "item": cells[0], "owner": cells[1], "state": state, "impact": cells[3],
                    "resolved": state.startswith("✅") or "已解决" in state,
                    "area": PENDING_AREA.get(m.group(1), "other")})
    return out


class HttpError(Exception):
    def __init__(self, code: int, message: str, **extra):
        self.code, self.message, self.extra = code, message, extra
        super().__init__(message)


class ArtifactUnavailable(HttpError):
    """产物索引存在，但内容文件缺失或校验失败：按产物降级显示，不让整页 500。"""

    def __init__(self, aid: str, detail: str):
        self.aid, self.detail = aid, detail
        super().__init__(410, f"产物缺失/校验失败：{detail}（{aid}）", artifact_id=aid,
                         integrity={"ok": False, "detail": detail})

    @property
    def integrity(self) -> dict:
        return {"ok": False, "detail": self.detail}


def panel(name: str) -> dict:
    """一个内容扩展的面板声明（约定见 providers.py）。没有这个扩展是 404；它的代码加载失败是 500，说明原因。"""
    try:
        p = providers.extension(name, "panel") if name in providers.panel_extensions() else None
    except RuntimeError as e:
        raise HttpError(500, str(e)) from e
    if p is None:
        raise HttpError(404, "没有这个扩展")
    return p


def panels() -> list[dict]:
    """全部内容扩展：页面、入口与文档，前端据此生成导航与子页面。一个出错只影响它自己，错误如实带回。"""
    out = []
    for name in providers.panel_extensions():
        try:
            p = providers.extension(name, "panel")
            if p is not None:
                out.append({"name": name, "title": p["title"], "workspace": p["workspace"], "nav": p["nav"],
                            "page": f"/ext/{name}/{p['page']}", "style": f"/ext/{name}/{p['style']}",
                            "docs": sorted(p.get("docs") or {})})
        except RuntimeError as e:        # 代码加载失败（providers.extension 已经说清楚是哪一份、为什么）
            out.append({"name": name, "title": name, "error": str(e)[:300]})
        except Exception as e:  # noqa: BLE001
            out.append({"name": name, "title": name, "error": f"面板的声明不对：{type(e).__name__}: {e}"[:300]})
    return out


def docs() -> dict[str, tuple[str, str]]:
    """可读的文档：核心的白名单，加上内容扩展声明的（只认 docs/ 下的文件名；同名时以核心的为准）。"""
    extra = {}
    for name in providers.panel_extensions():
        try:
            p = panel(name)
        except HttpError:                # 没带面板、加载失败：少它的文档，别的照常
            continue
        extra |= {k: v for k, v in (p.get("docs") or {}).items() if k not in DOCS and Path(v[0]).name == v[0]}
    return DOCS | extra


def check_id(v: Any, what: str = "ID") -> str:
    if not isinstance(v, str) or not ID_RE.match(v):
        raise HttpError(400, f"非法{what}")
    return v


def int_param(q: dict, name: str, default: int, lo: int, hi: int) -> int:
    """整数查询参数：非整数 → 400；越界 → 夹到 [lo, hi]（负 LIMIT 在 SQLite 中等于不限量）。"""
    raw = (q.get(name) or [None])[0]
    if raw is None or raw == "":
        return default
    try:
        v = int(raw)
    except ValueError:
        raise HttpError(400, f"参数 {name} 必须是整数") from None
    return max(lo, min(hi, v))


def read_verified(store: Store, aid: str) -> bytes:
    """读取产物内容并核对大小与 sha256；文件缺失/不可读/摘要不符 → ArtifactUnavailable。"""
    a = store.artifact(aid)
    if a is None:
        raise HttpError(404, f"产物不存在 {aid}")
    try:
        data = store.cas.get(a["sha256"])
    except FileNotFoundError:
        raise ArtifactUnavailable(aid, "文件缺失") from None
    except OSError:
        raise ArtifactUnavailable(aid, "文件不可读") from None
    if len(data) != a["byte_length"]:
        raise ArtifactUnavailable(aid, f"大小不符 {len(data)} != {a['byte_length']}")
    if hashlib.sha256(data).hexdigest() != a["sha256"]:
        raise ArtifactUnavailable(aid, "摘要不符")
    return data


def read_json_verified(store: Store, aid: str) -> Any:
    data = read_verified(store, aid)
    try:
        return json.loads(data)
    except (ValueError, UnicodeDecodeError):
        raise ArtifactUnavailable(aid, "内容无法解析") from None


def read_npz_verified(store: Store, aid: str) -> dict:
    data = read_verified(store, aid)
    try:
        return npz_load(data)
    except Exception:  # noqa: BLE001  (BadZipFile / ValueError / OSError …)
        raise ArtifactUnavailable(aid, "内容无法解析") from None


def safe_json(store: Store, aid: str) -> tuple[Any, dict | None]:
    """(内容, None) 或 (None, 完整性详情)：逐条降级用。"""
    try:
        return read_json_verified(store, aid), None
    except ArtifactUnavailable as e:
        return None, e.integrity
    except HttpError:
        return None, {"ok": False, "detail": "索引缺失"}


def file_problem(store: Store, art: dict) -> str | None:
    """廉价完整性检查（只 stat，不读内容）：运行详情每次刷新都会调用。"""
    try:
        st = store.cas.path_for(art["sha256"]).stat()
    except FileNotFoundError:
        return "文件缺失"
    except OSError:
        return "文件不可读"
    if st.st_size != art.get("byte_length"):
        return f"大小不符 {st.st_size} != {art.get('byte_length')}"
    return None


class StorePool:
    """每个请求从池中借一个 Store（SQLite 连接），用完归还；连接数有上限。"""

    def __init__(self, home=None, size: int = 8):
        self.home = home
        self.q: queue.Queue[Store] = queue.Queue(maxsize=size)

    @contextmanager
    def get(self):
        try:
            s = self.q.get_nowait()
        except queue.Empty:
            s = Store(self.home)
        try:
            yield s
        finally:
            try:
                self.q.put_nowait(s)
            except queue.Full:
                s.close()


class FrameCache:
    def __init__(self, cap: int = 4):
        self.cap, self.lock, self.data = cap, threading.Lock(), OrderedDict()

    def get(self, store: Store, aid: str) -> dict:
        with self.lock:
            if aid in self.data:
                self.data.move_to_end(aid)
                return self.data[aid]
        npz = read_npz_verified(store, aid)
        with self.lock:
            self.data[aid] = npz
            while len(self.data) > self.cap:
                self.data.popitem(last=False)
        return npz


FRAMES = FrameCache()


# ---------------------------------------------------------------------------- helpers

def _num(v):
    if isinstance(v, (float, np.floating)):
        f = float(v)
        return round(f, 6) if math.isfinite(f) else None
    return v


def _downsample(n: int, max_points: int = MAX_POINTS) -> slice:
    max_points = max(2, min(MAX_POINTS_CAP, int(max_points)))
    stride = max(1, math.ceil(n / max_points))
    return slice(0, n, stride)


def _series_from_group(arrays: dict, max_points: int) -> dict:
    t = arrays.get("t")
    if t is None:
        return {}
    t = np.asarray(t, dtype=float)
    sl = _downsample(len(t), max_points)
    out = {"t": [round(float(x), 4) for x in t[sl]], "series": []}
    for key in sorted(arrays):
        if key == "t" or key in SKIP_KEYS:
            continue
        arr = np.asarray(arrays[key])
        if arr.dtype.kind not in "fiu" or arr.shape[0] != len(t):
            continue
        if arr.ndim == 1:
            out["series"].append({"key": key, "channel": "", "values": [_num(x) for x in arr[sl]]})
        elif arr.ndim == 2:
            names = CHANNELS.get(key, [f"c{j}" for j in range(arr.shape[1])])
            for j in range(arr.shape[1]):
                ch = names[j] if j < len(names) else f"c{j}"
                out["series"].append({"key": key, "channel": ch, "values": [_num(x) for x in arr[sl, j]]})
    return out


def _obs_label(store: Store, aid: str) -> dict:
    pa = store.artifact(aid) or {}
    s = pa.get("summary") or {}
    return {"artifact_id": aid, "node": pa.get("node"), "target": s.get("target")}


def series_payload(store: Store, art: dict, max_points: int = MAX_POINTS) -> dict:
    npz = read_npz_verified(store, art["artifact_id"])
    kind = art["kind"]
    if kind == "RenderFrames":
        t = npz.get("t")
        return {"kind": kind, "frames": {"n": int(npz["frames"].shape[0]),
                                         "t": [round(float(x), 4) for x in (t if t is not None else [])],
                                         "size": list(npz["frames"].shape[1:3])}}
    groups: dict[str, dict] = {}
    flat = {}
    for k, v in npz.items():
        if "__" in k:
            g, kk = k.split("__", 1)
            groups.setdefault(g, {})[kk] = v
        else:
            flat[k] = v
    labels = {}
    summary = art.get("summary") or {}
    extra: dict[str, Any] = {}
    if kind in ("ObservationSet",) and summary.get("probe_ids"):
        labels = {f"p{i:02d}": pid for i, pid in enumerate(summary["probe_ids"])}
    elif kind == "Residuals":
        for pid in store.parents(art["artifact_id"]):
            pa = store.artifact(pid)
            if pa and (pa.get("summary") or {}).get("probe_ids"):
                labels = {f"p{i:02d}": x for i, x in enumerate(pa["summary"]["probe_ids"])}
                break
        # 残差 = b − a（sysid.compare 的输入角色）；图例按实际比较的两支生成，而不是写死 Hidden − Source
        roles = {r["role"]: r["parent"] for r in store.q(
            "SELECT parent, role FROM lineage WHERE child=?", (art["artifact_id"],))}
        if roles.get("a") and roles.get("b"):
            extra["residual_of"] = {"a": _obs_label(store, roles["a"]), "b": _obs_label(store, roles["b"])}
    out_groups = []
    if flat:
        g = _series_from_group(flat, max_points)
        if g:
            out_groups.append({"name": "main", "label": summary.get("reference_id") or "trajectory", **g})
    for name in sorted(groups):
        g = _series_from_group(groups[name], max_points)
        if g:
            out_groups.append({"name": name, "label": labels.get(name, name), **g})
    return {"kind": kind, "artifact_id": art["artifact_id"], "evidence_kind": art["evidence_kind"],
            "fixture_lineage": bool((art.get("provenance") or {}).get("fixture_lineage")), "groups": out_groups,
            **extra}


def _blueprint_sections() -> list[dict]:
    try:
        html = BLUEPRINT.read_text(encoding="utf-8")
    except OSError:
        return []
    titles = dict(re.findall(r"\['(\w+)','([^']+)'\]", html[html.find("const docData"):html.find("const docData") + 400]))
    out = []
    for m in re.finditer(r'<article class="doc" id="doc-(\w+)"[^>]*>(.*?)</article>', html, re.S):
        sid, body = m.group(1), m.group(2)
        out.append({"id": sid, "title": titles.get(sid, sid), "html": body})
    return out


# ---------------------------------------------------------------------------- API

class Api:
    def __init__(self, store: Store, principal):
        self.store = store
        self.c = Cyber(store=store, principal=principal)
        self._json_cache: dict[str, tuple[Any, dict | None]] = {}
        # 以下缓存只活在一次请求内（每个请求新建一个 Api）
        self._facts_cache: dict[str, dict] = {}
        self._tasks_cache: dict[tuple, dict | None] = {}
        self._mem_by_exp: dict[str, list[dict]] | None = None

    def _safe_json(self, aid: str) -> tuple[Any, dict | None]:
        if aid not in self._json_cache:
            self._json_cache[aid] = safe_json(self.store, aid)
        return self._json_cache[aid]

    def _task_cached(self, tid: str, ver: int | None = None) -> dict | None:
        key = (tid, ver)
        if key not in self._tasks_cache:
            self._tasks_cache[key] = self.store.task(tid, ver)
        return self._tasks_cache[key]

    def _thresholds_of(self, tid: Any, ver: Any) -> dict:
        """评测所依据的任务版本的阈值与计分时段（报告登记的 task_version）；该版本未登记时退回任务当前版本。
        thresholds_version 标明阈值取自哪个版本；scoring_window_s 是同一版本的计分时段 [起, 止]（秒）。"""
        if not isinstance(tid, str) or not tid:
            return {"thresholds": None, "thresholds_version": None, "scoring_window_s": None}
        v = ver if isinstance(ver, int) and not isinstance(ver, bool) else None
        t = self._task_cached(tid, v)
        if t is None and v is not None:
            t = self._task_cached(tid, None)
        if t is None:
            return {"thresholds": None, "thresholds_version": None, "scoring_window_s": None}
        return {"thresholds": t.get("thresholds") or [], "thresholds_version": t.get("version"),
                "scoring_window_s": t.get("scoring_window_s") or None}

    def _ref_info(self, aid: str) -> dict:
        """引用到的产物（父/子/节点输出）：只给 ID、类型与是否封存；封存的不可点击、不触发被拒读取。"""
        a = self.store.artifact(aid) if isinstance(aid, str) else None
        if a is None:
            return {"artifact_id": aid, "kind": None, "sealed": False, "missing": True}
        return {"artifact_id": aid, "kind": a["kind"], "sealed": not self.c._visible(a)}

    # -- runs
    def runs(self, q):
        limit = int_param(q, "limit", 100, 1, RUNS_LIMIT_CAP)
        kw = {}
        for k in ("status", "session", "experiment_id"):
            if q.get(k):
                kw[k] = q[k][0][:128]
        runs = self.c.runs(limit=limit, **kw)
        # 列表项补上所用模型模板与目标环境（页面按它们判断“同样设置”，不必比较运行标题）
        ids = [r["run_id"] for r in runs]
        specs: dict[str, dict] = {}
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            for row in self.store.q(f"SELECT run_id, spec_json FROM runs WHERE run_id IN ({','.join('?' * len(chunk))})",
                                    tuple(chunk)):
                try:
                    sp = json.loads(row["spec_json"] or "{}")
                except ValueError:
                    sp = {}
                specs[row["run_id"]] = sp if isinstance(sp, dict) else {}
        for r in runs:
            r.update(self._run_scope(specs.get(r["run_id"]) or {}))
        return {"runs": runs,
                "counts": {r["status"]: r["n"] for r in self.store.q(
                    "SELECT status, COUNT(*) n FROM runs GROUP BY status")}}

    @staticmethod
    def _run_scope(spec: dict) -> dict:
        """运行所用的模型模板与目标环境：模板取规格 tags.template / conditions.robot，没有时取各节点输入里唯一的
        ref:twin/<模板>；目标取 tags.target / conditions.target，没有时取各节点（开发仿真域以外）config.target 中
        唯一的目标环境。取不到或不唯一时为 None。"""
        ok = lambda v: isinstance(v, str) and "/" in v  # noqa: E731  （"source" 不是目标环境）
        tags = spec.get("tags") if isinstance(spec.get("tags"), dict) else {}
        cond = spec.get("conditions") if isinstance(spec.get("conditions"), dict) else {}
        nodes = [n for n in spec.get("nodes") or [] if isinstance(n, dict)]
        tpl = next((v for v in (tags.get("template"), cond.get("robot")) if isinstance(v, str) and v), None)
        if tpl is None:
            names = {v[len("ref:twin/"):].split("@", 1)[0] for n in nodes for v in (n.get("inputs") or {}).values()
                     if isinstance(v, str) and v.startswith("ref:twin/")} - {""}
            tpl = names.pop() if len(names) == 1 else None
        tgt = next((v for v in (tags.get("target"), cond.get("target")) if ok(v)), None)
        if tgt is None:
            cands = {cfg.get("target") for cfg in ((n.get("config") or {}) for n in nodes)
                     if isinstance(cfg, dict) and cfg.get("domain") != "source" and ok(cfg.get("target"))}
            tgt = cands.pop() if len(cands) == 1 else None
        return {"template": tpl, "target": tgt}

    def run(self, run_id):
        check_id(run_id, "运行 ID")
        try:
            st = self.c.status(run_id, events_limit=RUN_EVENTS_TAIL)
        except KeyError:
            raise HttpError(404, f"运行不存在 {run_id}")
        latest = {}
        for n in st["nodes"]:
            prev = latest.get(n["node"])
            if prev is None or (n["attempt"], n.get("started_at") or "") >= (prev["attempt"], prev.get("started_at") or ""):
                latest[n["node"]] = n
        plan = (st["run"].get("plan") or {})
        dag = []
        for p in plan.get("nodes", []):
            nr = latest.get(p["id"], {})
            state = nr.get("status") or ("skipped" if p["action"] == "skip" else "pending")
            if nr.get("cache_hit"):
                state = "cache_hit"
            elif nr.get("status") == "succeeded" and (nr.get("reused_from") or "").startswith(run_id + "#"):
                state = "resumed"
            outputs = nr.get("outputs") or p.get("pinned_outputs") or {}
            dag.append({"id": p["id"], "op": p.get("algo_ref") or p.get("op"), "stage": p.get("stage"),
                        "action": p["action"], "deps": p.get("deps", []), "state": state,
                        "attempt": nr.get("attempt"), "reused_from": nr.get("reused_from"),
                        "started_at": nr.get("started_at"), "ended_at": nr.get("ended_at"),
                        "metrics": nr.get("metrics") or {}, "error": nr.get("error"),
                        "outputs": outputs, "config": p.get("config") or {},
                        "outputs_info": {k: self._ref_info(v) for k, v in outputs.items()},
                        "cache": p.get("cache")})
        evals = []
        for e in self.store.evaluations(run_id=run_id):
            a = self.store.artifact(e["report_artifact"]) if e.get("report_artifact") else None
            ident = {k: e.get(k) for k in ("eval_id", "node", "task_id", "domain")}
            if a is None:
                # 报告产物连索引都没有：无从判断可见性，只给身份字段，不给任何数值
                evals.append(ident | {"unavailable": True, "episodes": [], "artifact_id": e.get("report_artifact"),
                                      "integrity": {"ok": False, "detail": "索引缺失"}})
                continue
            if a["visibility"] != "public":
                evals.append(ident | {"sealed": True})
                continue
            lineage = bool((a.get("provenance") or {}).get("fixture_lineage"))
            # 评测代码版本取自产物索引登记的来源（与 _eval_brief 同一算法），报告文件缺失时也能给出
            code_version = self._code_version_of(a.get("provenance"))
            rep, bad = self._safe_json(e["report_artifact"])
            if not isinstance(rep, dict):
                # 公开报告的文件缺失/损坏：只给评测索引里登记的汇总值，并明确标注无法按报告复核
                evals.append({k: e.get(k) for k in ("eval_id", "node", "task_id", "task_version", "task_status",
                                                    "domain", "split", "controller", "evidence_kind", "n_valid",
                                                    "n_success", "success_rate")}
                             | {"metrics": e.get("metrics") or {}, "notes": [], "episodes": [],
                                "fixture_lineage": lineage, "unavailable": True,
                                "integrity": bad or {"ok": False, "detail": "内容格式不符"},
                                "artifact_id": e["report_artifact"],
                                "code_version": code_version, "episode_stats": None}
                             | self._thresholds_of(e.get("task_id"), e.get("task_version")))
                continue
            evals.append({"eval_id": e["eval_id"], "node": e["node"], "task_id": rep.get("task_id"),
                          "task_version": rep.get("task_version"), "task_status": rep.get("task_status"),
                          "domain": rep.get("domain"), "split": rep.get("split"), "controller": rep.get("controller"),
                          "evidence_kind": rep.get("evidence_kind"), "n_valid": rep.get("n_valid"),
                          "n_success": rep.get("n_success"), "success_rate": rep.get("success_rate"),
                          "metrics": rep.get("metrics", {}), "notes": rep.get("notes", []),
                          "fixture_lineage": lineage,
                          "episodes": [{k: ep.get(k) for k in ("pair_key", "seed", "episode", "result", "terminal_reason",
                                                               "metrics", "failure_windows", "trajectory_artifact")}
                                       for ep in rep.get("episodes", [])],
                          "artifact_id": e["report_artifact"],
                          # 逐回合离散度（n、均值、样本标准差、最小、最大）：与 _eval_brief 同一算法（_report_facts）
                          "code_version": code_version,
                          "episode_stats": self._report_facts(e["report_artifact"])["episode_stats"]}
                         | self._thresholds_of(rep.get("task_id"), rep.get("task_version")))
        for art in st["artifacts"]:
            if art.get("sealed"):
                continue
            prob = file_problem(self.store, art)
            if prob:
                art["integrity"] = {"ok": False, "detail": prob}
        st["dag"] = dag
        st["evaluations"] = evals
        st["run"].pop("spec", None)
        st["spec"] = self.store.run(run_id)["spec"]
        st["playable"] = [a for a in st["artifacts"] if not a.get("sealed") and not a.get("integrity") and a["kind"] in
                          ("Trajectory", "ObservationSet", "TrajectoryBundle", "Residuals", "RenderFrames")]
        st["feedback"] = [dict(r) for r in self.store.q("SELECT * FROM feedback WHERE run_id=? ORDER BY created_at",
                                                        (run_id,))]
        return st

    def events(self, q):
        after = int_param(q, "after", 0, -1, 2 ** 62)
        run = (q.get("run") or [None])[0] or None
        if run is not None:
            check_id(run, "运行 ID")
        limit = int_param(q, "limit", 300, 1, EVENTS_LIMIT_CAP)
        before = int_param(q, "before", 0, 0, 2 ** 62)
        if before > 0:   # 向前翻页：gseq < before 的最近 limit 条（升序返回）
            sql, args = "SELECT * FROM events WHERE gseq<?", [before]
            if run:
                sql += " AND run_id=?"
                args.append(run)
            rows = self.store.q(sql + " ORDER BY gseq DESC LIMIT ?", args + [limit])
            evs = [self.store._event_row(r) for r in reversed(rows)]
            more = bool(evs) and self.store.q1(
                "SELECT 1 FROM events WHERE gseq<?" + (" AND run_id=?" if run else "") + " LIMIT 1",
                [evs[0]["gseq"]] + ([run] if run else [])) is not None
            return {"events": evs, "more": more}
        if after < 0:   # 只取当前游标（实时轮询起点）
            r = self.store.q1("SELECT MAX(gseq) m FROM events")
            return {"events": [], "last": (r["m"] or 0) if r else 0}
        evs = self.store.events(run, after=after, limit=limit)
        last = evs[-1]["gseq"] if evs else after
        if not evs and after == 0:
            r = self.store.q1("SELECT MAX(gseq) m FROM events")
            last = (r["m"] or 0) if r else 0
        return {"events": evs, "last": last}

    # -- artifacts
    def artifact(self, aid):
        check_id(aid, "产物 ID")
        try:
            a = self.c.artifact(aid)
        except KeyError:
            raise HttpError(404, f"产物不存在 {aid}")
        kids = a.get("children") or []
        a["parents_info"] = [self._ref_info(p) for p in a.get("parent_ids") or []]
        a["children_info"] = [self._ref_info(x) for x in kids[:50]]
        a["children_total"] = len(kids)
        # 全部子产物按类型计数（不受 children_info 50 条限制）。同一子产物以多个角色引用本产物时只计一次，
        # 所以另给去重后的总数 children_distinct；children_total 仍是血缘边数（含重复角色）。
        a["children_distinct"] = len(set(kids))
        a["children_kinds"] = {r["kind"]: r["n"] for r in self.store.q(
            "SELECT a.kind AS kind, COUNT(DISTINCT l.child) AS n FROM lineage l "
            "JOIN artifacts a ON a.artifact_id = l.child WHERE l.parent=? GROUP BY a.kind ORDER BY a.kind", (aid,))}
        return a

    def artifact_json(self, aid):
        a = self.artifact(aid)
        if a["media_type"] != "application/json":
            raise HttpError(400, "该产物不是 JSON；请使用 /series")
        if (a.get("byte_length") or 0) > JSON_BYTES_CAP:
            raise HttpError(413, f"产物过大（{a['byte_length']} 字节），请用 cyber artifact {aid} --export 导出")
        return read_json_verified(self.store, aid)

    def artifact_file(self, aid) -> tuple[Path, str]:
        """视频与图片：文件与它的类型。别的类型不给，免得把产物的内容当网页打开。"""
        a = self.artifact(aid)
        if a["media_type"] not in MEDIA_TYPES:
            raise HttpError(400, "只有视频与图片能直接查看")
        if not a["integrity"]["ok"]:
            raise HttpError(410, "产物的文件缺失或损坏")
        return self.store.cas.path_for(a["sha256"]), a["media_type"]

    def artifact_series(self, aid, q):
        a = self.artifact(aid)
        if a["media_type"] != "application/x-npz":
            raise HttpError(400, "该产物不是数组数据")
        return series_payload(self.store, a, int_param(q, "max", MAX_POINTS, 2, MAX_POINTS_CAP))

    def frame_png(self, aid, idx):
        from .physics.render import png_bytes
        a = self.artifact(aid)
        if a["kind"] != "RenderFrames":
            raise HttpError(400, "不是渲染帧产物")
        npz = FRAMES.get(self.store, aid)
        frames = npz.get("frames")
        if frames is None or frames.ndim != 4:
            raise ArtifactUnavailable(aid, "缺少 frames 数组")
        if not 0 <= idx < frames.shape[0]:
            raise HttpError(404, "帧序号越界")
        return png_bytes(frames[idx])

    def lineage(self, aid):
        check_id(aid, "产物 ID")
        try:
            out = self.c.lineage(aid)
        except KeyError:
            raise HttpError(404, f"产物不存在 {aid}")
        if len(out["nodes"]) > LINEAGE_NODES_CAP:
            keep = {n["artifact_id"] for n in out["nodes"][:LINEAGE_NODES_CAP]}
            out = {"root": out["root"], "nodes": out["nodes"][:LINEAGE_NODES_CAP],
                   "edges": [e for e in out["edges"] if e["child"] in keep and e["parent"] in keep],
                   "truncated": True, "total_nodes": len(out["nodes"])}
        return out

    # -- tasks
    def task(self, tid):
        check_id(tid, "任务 ID")
        try:
            t = self.c.task(tid)
        except KeyError:
            raise HttpError(404, f"任务不存在 {tid}")
        for e in t.get("evaluations") or []:
            a = self.store.artifact(e["report_artifact"]) if e.get("report_artifact") else None
            e["fixture_lineage"] = bool(a and (a.get("provenance") or {}).get("fixture_lineage"))
            prob = "索引缺失" if a is None else file_problem(self.store, a)
            if prob:
                e["integrity"] = {"ok": False, "detail": prob}
        return t

    # -- twins / versions
    def twins(self):
        """与 Cyber.twins 同源，但逐个版本读取 TwinSpec：文件缺失/校验失败只降级该版本，不让资产页整页 500。"""
        from .physics import TEMPLATES
        all_specs = self.store.artifacts(kind="TwinSpec", limit=500)
        out = []
        for tpl in TEMPLATES:
            ref = f"twin/{tpl}"
            head = self.store.get_ref(ref)
            versions = []
            for a in all_specs:
                if not (a.get("summary") or {}).get("label", "").startswith(tpl):
                    continue
                spec, bad = self._safe_json(a["artifact_id"])
                spec = spec if isinstance(spec, dict) else {}
                run = self._run_cached(a["run_id"]) if a.get("run_id") else {}
                v = {"artifact_id": a["artifact_id"], "label": a["summary"].get("label"),
                     "origin": a["summary"].get("origin"), "run_id": a["run_id"], "created_at": a["created_at"],
                     "params": spec.get("params"), "fitted": a["summary"].get("fitted"),
                     "evidence_kind": a["evidence_kind"],
                     "fixture_lineage": bool((a.get("provenance") or {}).get("fixture_lineage")),
                     "is_head": bool(head and head["artifact_id"] == a["artifact_id"]),
                     # 产出该版本的运行（名义版本由初始化登记，没有运行 → 均为 None）
                     "experiment_id": run.get("experiment_id"), "arm": run.get("arm"), "seed": run.get("seed"),
                     "run_title": run.get("title")}
                if bad:
                    v["integrity"] = bad
                versions.append(v)
            out.append({"template": tpl, "ref": ref, "head": head, "history": self.store.ref_history(ref),
                        "versions": versions,
                        "param_specs": [p.model_dump(mode="json") for p in TEMPLATES[tpl].param_specs],
                        "backend": TEMPLATES[tpl].backend, "evidence_kind": TEMPLATES[tpl].evidence_kind,
                        "description": TEMPLATES[tpl].description})
        for tw in out:
            for v in tw["versions"]:
                aid = v["artifact_id"]
                spec, _ = self._safe_json(aid)
                spec = spec if isinstance(spec, dict) else {}
                v["fit_summary"] = spec.get("fit_summary") or {}
                v["parent"] = spec.get("parent")
                v["notes"] = spec.get("notes", "")
                v["stale"] = self.store.staleness(aid)
                local = []
                for r in self.store.q("SELECT child, role FROM lineage WHERE parent=?", (aid,)):
                    ch = self.store.artifact(r["child"])
                    if ch and ch["kind"] == "HoldoutReport" and ch["visibility"] == "public":
                        s = ch.get("summary") or {}
                        local.append({"role": r["role"], "run_id": ch["run_id"], "artifact_id": ch["artifact_id"],
                                      "base_rmse": s.get("base_rmse"), "candidate_rmse": s.get("candidate_rmse"),
                                      "relative_improvement": s.get("relative_improvement"), "accept": s.get("accept"),
                                      "evidence_kind": ch["evidence_kind"],
                                      "fixture_lineage": bool((ch.get("provenance") or {}).get("fixture_lineage"))})
                v["holdout"] = local
                down = []
                for d in self.store.descendants(aid):
                    a = self.store.artifact(d)
                    if a and a["kind"] in ("EvaluationReport", "AuditReport") and a["visibility"] == "public":
                        rel = self._twin_relation(aid, d)
                        if rel is None:      # 只计入“控制器在此 Twin 上整定”或“在此 Twin 上仿真”的评测
                            continue
                        s = a.get("summary") or {}
                        down.append({"artifact_id": d, "kind": a["kind"], "run_id": a["run_id"], "node": a["node"],
                                     "relation": rel,
                                     "domain": s.get("domain") or ("audit" if a["kind"] == "AuditReport" else ""),
                                     "split": s.get("split"), "success_rate": s.get("success_rate"),
                                     "n_valid": s.get("n_valid"), "mean_rmse_rad": s.get("mean_rmse_rad"),
                                     "task_status": s.get("task_status"), "evidence_kind": a["evidence_kind"],
                                     "fixture_lineage": bool(a["provenance"].get("fixture_lineage")),
                                     "created_at": a["created_at"]})
                v["downstream"] = sorted(down, key=lambda x: x["created_at"], reverse=True)[:12]
        return {"twins": out}

    def _twin_relation(self, twin_aid: str, report_aid: str) -> str | None:
        rep_parents = self.store.parents(report_aid)
        for p in rep_parents:
            pa = self.store.artifact(p)
            if not pa:
                continue
            if pa["kind"] == "ControllerPackage":
                pkg, _ = self._safe_json(p)
                if isinstance(pkg, dict) and (pkg.get("trained_on") or {}).get("twin") == twin_aid:
                    return "tuned_on"
            if pa["kind"] == "FreezeManifest":
                man, _ = self._safe_json(p)
                items = (man.get("items") or {}) if isinstance(man, dict) else {}
                ctrl = (items.get("controller") or {}).get("artifact_id")
                pkg, _ = self._safe_json(ctrl) if ctrl else (None, None)
                if isinstance(pkg, dict) and (pkg.get("trained_on") or {}).get("twin") == twin_aid:
                    return "tuned_on"
            if p == twin_aid:
                return "simulated_on"
        return None

    # -- experiments / comparisons
    @staticmethod
    def _exp_phase(status: str, run_statuses: list[str]) -> dict:
        """实验的真实阶段：rejected / complete / running（有运行未结束）/ incomplete（无运行在跑，但没有完整报告）。
        报告只在同步提交（launch 不带 --detach）结束时或执行 `cyber experiment report` 时生成，面板不代为生成。"""
        active = sum(1 for s in run_statuses if s in ("running", "submitted"))
        if status == "rejected":
            phase = "rejected"
        elif status == "complete":
            phase = "complete"
        elif active:
            phase = "running"
        else:
            phase = "incomplete"
        return {"phase": phase, "active_runs": active, "n_runs": len(run_statuses)}

    def experiments(self):
        rows = []
        for e in self.store.experiments(200):
            runs = self.store.runs(limit=500, experiment_id=e["experiment_id"])
            rows.append({"experiment_id": e["experiment_id"], "title": e["title"], "kind": e["kind"],
                         "status": e["status"], "created_at": e["created_at"], "created_by": e["created_by"],
                         "session": e["session"], "hypothesis": e["spec"].get("hypothesis"),
                         "pdf_refs": e["spec"].get("pdf_refs", []), "arms": [a["name"] for a in e["spec"].get("arms", [])],
                         "seeds": e["spec"].get("seeds", []), "summary": e.get("summary") or {},
                         "has_report": bool(e.get("report_artifact")),
                         "runs": {s: sum(1 for r in runs if r["status"] == s) for s in {r["status"] for r in runs}}}
                        | self._exp_phase(e["status"], [r["status"] for r in runs])
                        | self.c.report_state(e.get("report_artifact")))
        return {"experiments": rows}

    @staticmethod
    def _metric_lineage(run: dict | None, key: str) -> bool | None:
        """该运行登记的指标证据是否含 fixture 血缘（与 compare 的指标查找规则一致：精确键或唯一的 node/键）。"""
        me = ((run or {}).get("result") or {}).get("metric_evidence") or {}
        ev = me.get(key)
        if ev is None:
            hits = [v for k, v in me.items() if k.endswith("/" + key)]
            ev = hits[0] if len(hits) == 1 else None
        return None if ev is None else bool((ev or {}).get("fixture_lineage"))

    def experiment(self, eid):
        check_id(eid, "实验 ID")
        e = self.store.experiment(eid)
        if not e:
            raise HttpError(404, f"实验不存在 {eid}")
        report, report_integrity = None, None
        if e.get("report_artifact"):
            report, report_integrity = self._safe_json(e["report_artifact"])
            if not isinstance(report, dict):
                report = None
        full = {r["run_id"]: r for r in self.store.runs(limit=500, experiment_id=eid)}
        if report:
            # 报告只登记了证据类型；逐指标补上两臂运行的 fixture 血缘（OR），前端标“含合成输入”
            for arm in report.get("arms") or []:
                pair_runs = []
                for p in arm.get("pairs") or []:
                    for x in ("run_a", "run_b"):
                        rid = p.get(x)
                        if rid:
                            pair_runs.append(full.get(rid) or self.store.run(rid))
                for m in arm.get("metrics") or []:
                    flags = [self._metric_lineage(r, m.get("metric", "")) for r in pair_runs]
                    m["fixture_lineage"] = bool(m.get("fixture_lineage")) or any(bool(f) for f in flags)
        runs = [self.c._run_brief(r) for r in full.values()]
        phase = self._exp_phase(e["status"], [r["status"] for r in runs])
        phase["report_stale"] = bool(report is not None and report.get("complete") is False)
        phase |= self.c.report_state(e.get("report_artifact"))
        return {"experiment": {k: v for k, v in e.items() if k != "spec_json"} | phase, "report": report,
                "report_integrity": report_integrity, "runs": runs}

    def comparisons(self):
        return {"comparisons": self.c.comparisons(200)}

    def comparison(self, cid):
        check_id(cid, "对照 ID")
        row = self.store.comparison(cid)
        if not row:
            raise HttpError(404, f"对照不存在 {cid}")
        row |= self.c.report_state(row["report_artifact"])
        rep, bad = self._safe_json(row["report_artifact"]) if row.get("report_artifact") else (None, None)
        return {"comparison": row, "report": rep, "report_integrity": bad}

    # -- pipelines overlay
    def pipelines(self):
        algos = {a["algorithm_id"]: a for a in self.c.algorithms()}
        out = {}
        for route, nodes in PIPELINE_MAP.items():
            out[route] = {}
            for key, m in nodes.items():
                impl = []
                for op in m["ops"]:
                    a = algos.get(op)
                    ns = op.split(".")[0]
                    impl.append({"algorithm_id": op, "version": a["version"] if a else None,
                                 "owner": a["owner"] if a else None, "status": a["status"] if a else "unregistered",
                                 "namespace": ns,
                                 "implementation": {"builtin": "正式实现", "mock": "占位实现", "fixture": "合成数据",
                                                    "ext": "外部团队", "research": "科研候选"}.get(ns, ns),
                                 "pending": (a or {}).get("pending", [])})
                last = None
                if m["ops"]:
                    ph_nodes = ",".join("?" * len(m["nodes"])) if m["nodes"] else "''"
                    args = [f"{o}@%" for o in m["ops"]]
                    sql = ("SELECT nr.*, r.title, r.pipeline FROM node_runs nr JOIN runs r ON r.run_id=nr.run_id WHERE ("
                           + " OR ".join("nr.op LIKE ?" for _ in m["ops"]) + ")")
                    if m["nodes"]:
                        sql += f" AND nr.node IN ({ph_nodes})"
                        args += m["nodes"]
                    sql += " ORDER BY COALESCE(nr.ended_at, nr.started_at) DESC LIMIT 1"
                    r = self.store.q1(sql, args)
                    if r:
                        outs = json.loads(r["outputs_json"]) if r["outputs_json"] else {}
                        stale = []
                        for aid in outs.values():
                            st = self.store.staleness(aid)
                            if st:
                                stale.extend(st)
                        last = {"run_id": r["run_id"], "node": r["node"], "status": r["status"], "op": r["op"],
                                "ended_at": r["ended_at"], "cache_hit": bool(r["cache_hit"]), "title": r["title"],
                                "stale": stale[:3]}
                extra = {}
                if m.get("kinds"):
                    arts = []
                    for k in m["kinds"]:
                        arts += self.store.artifacts(kind=k, limit=5)
                    arts.sort(key=lambda a: a["created_at"], reverse=True)
                    extra["recent"] = [{"artifact_id": a["artifact_id"], "kind": a["kind"], "run_id": a["run_id"],
                                        "created_at": a["created_at"], "summary": a.get("summary")} for a in arts[:5]]
                    extra["memory"] = len(self.store.memory(limit=1000))
                if m.get("target"):
                    extra["target"] = self.store.target(m["target"])
                out[route][key] = {"implementations": impl, "last": last, **extra}
        return out

    def latest_playback(self):
        """最近一次带 MuJoCo 渲染帧的真实执行（任务中心的回放入口）。"""
        for fr in self.store.artifacts(kind="RenderFrames", limit=50):
            if fr["visibility"] != "public":
                continue
            traj = [a for a in self.store.artifacts(run_id=fr["run_id"], kind="Trajectory") if a["node"] == fr["node"]]
            run = self.store.run(fr["run_id"])
            score = [e for e in self.store.evaluations(run_id=fr["run_id"]) if e["node"] == "score"]
            spec = (run or {}).get("spec") or {}
            return {"run_id": fr["run_id"], "frames": fr["artifact_id"],
                    "trajectory": traj[0]["artifact_id"] if traj else None,
                    "evidence_kind": fr["evidence_kind"],
                    "fixture_lineage": bool(traj and traj[0]["provenance"].get("fixture_lineage")),
                    "title": run["title"] if run else "", "created_at": fr["created_at"],
                    "pipeline": (run or {}).get("pipeline"),
                    "template": (spec.get("tags") or {}).get("template") or (spec.get("conditions") or {}).get("robot"),
                    "task_id": (spec.get("conditions") or {}).get("task"),
                    "code": code_id((traj[0] if traj else fr).get("provenance") or {}),
                    "score": ({"success_rate": score[0]["success_rate"], "metrics": score[0]["metrics"],
                               "n_valid": score[0]["n_valid"], "n_success": score[0]["n_success"],
                               "task_status": score[0]["task_status"]}
                              if score else None)}
        return {"run_id": None}

    def budget(self):
        rows = self.store.ledgers("")
        recent = [dict(r) for r in self.store.q(
            "SELECT * FROM ledger_entries WHERE ledger_id LIKE 'target:%' ORDER BY entry_id DESC LIMIT 60")]
        return {"ledgers": rows, "recent": recent}

    # -- 研究者视图汇总（总览 / 性能演进）：全部由实验库、代码登记与 docs/PENDING.md 计算，不生成任何数值
    def _public(self, aid: str | None) -> dict | None:
        a = self.store.artifact(aid) if aid else None
        return a if a and a["visibility"] == "public" else None

    def _run_cached(self, run_id: str) -> dict:
        cache = self.__dict__.setdefault("_runs_cache", {})
        if run_id not in cache:
            cache[run_id] = self.store.run(run_id) or {}
        return cache[run_id]

    def _eval_brief(self, e: dict) -> dict | None:
        """一条评测（只取公开报告）：判定数、关键指标、证据、血缘、评测代码版本、可回放的 episode 轨迹包。"""
        a = self._public(e.get("report_artifact"))
        if a is None:
            return None
        prov = a.get("provenance") or {}
        m = e.get("metrics") or {}
        bundle = next((x["artifact_id"] for x in self.store.artifacts(run_id=e["run_id"], kind="TrajectoryBundle")
                       if x["node"] == e["node"] and x["visibility"] == "public"), None)
        run = self._run_cached(e["run_id"])
        out = {k: e.get(k) for k in ("eval_id", "run_id", "node", "task_id", "task_version", "task_status", "domain",
                                     "split", "controller", "twin", "evidence_kind", "n_valid", "n_success",
                                     "success_rate", "created_at")}
        facts = self._report_facts(a["artifact_id"])
        out |= {"mean_rmse_rad": m.get("mean_rmse_rad"), "mean_lag_ms": m.get("mean_lag_ms"),
                "mean_max_err_rad": m.get("mean_max_err_rad"), "fixture_lineage": bool(prov.get("fixture_lineage")),
                "code": code_id(prov), "algorithm": (prov.get("algorithm") or "").split("@")[0],
                "report": a["artifact_id"], "bundle": bundle,
                "role": EVAL_ROLE.get(e.get("node") or "", "other"), "pipeline": run.get("pipeline"),
                "experiment_id": run.get("experiment_id"), "run_title": run.get("title"),
                # 所属运行的创建时间：页面的时间一律用运行创建时间，不用评测生成时间（created_at）
                "run_created_at": run.get("created_at"),
                "target": self._eval_target(e, run, facts["target"]),
                "terminal_counts": facts["terminal_counts"], "episode_stats": facts.get("episode_stats"),
                "code_version": self._code_version_of(prov)}
        prob = file_problem(self.store, a)
        if prob:
            out["integrity"] = {"ok": False, "detail": prob}
        return out

    def _report_facts(self, aid: str) -> dict:
        """评测报告里面板要用的小结：终止原因计数（报告读不到为 None）、报告自己登记的目标与逐回合离散度
        （与报告均值 bench.aggregate 同口径，不计基础设施失败的回合）。
        每份报告每个请求只读一次；不把整份报告放进 _json_cache（性能演进会遍历上千条评测），
        但已在 _json_cache 里的直接复用。"""
        if aid not in self._facts_cache:
            rep = self._json_cache[aid][0] if aid in self._json_cache else safe_json(self.store, aid)[0]
            facts: dict[str, Any] = {"terminal_counts": None, "target": None, "episode_stats": None}
            if isinstance(rep, dict):
                counts: dict[str, int] = {}
                vals: dict[str, list[float]] = {"rmse_rad": [], "lag_ms": [], "max_err_rad": []}
                for ep in rep.get("episodes") or []:
                    reason = ep.get("terminal_reason") if isinstance(ep, dict) else None
                    if reason is not None:
                        counts[str(reason)] = counts.get(str(reason), 0) + 1
                    em = ((ep.get("metrics") or {}) if isinstance(ep, dict) and ep.get("result") != "infra_failure"
                          else {})
                    for k in vals:
                        v = em.get(k)
                        if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v)):
                            vals[k].append(float(v))
                tgt = rep.get("target")
                facts = {"terminal_counts": counts, "target": tgt if isinstance(tgt, str) and "/" in tgt else None,
                         "episode_stats": {k: _stats(v) for k, v in vals.items() if v} or None}
            self._facts_cache[aid] = facts
        return self._facts_cache[aid]

    @staticmethod
    def _eval_target(e: dict, run: dict, report_target: str | None = None) -> str | None:
        """评测所在的目标环境。新写法 domain 就是 hidden/<目标>；旧写法只记 hidden 时，按从具体到笼统的顺序取：
        报告登记的目标 → 该评测节点的运行锁/规格配置（域为 hidden 时）→ 规格 tags.target / conditions.target →
        各节点 config.target 中唯一的目标。都取不到为 None；其他域（source / audit）不解析，为 None。"""
        dom = e.get("domain") or ""
        if "/" in dom:
            return dom
        if dom != "hidden":
            return None
        ok = lambda v: isinstance(v, str) and "/" in v  # noqa: E731  （"source" 不是目标环境）
        if ok(report_target):
            return report_target
        spec = run.get("spec") or {}
        nodes = [n for n in spec.get("nodes") or [] if isinstance(n, dict)]
        node = e.get("node")
        lock_cfg = (((run.get("lock") or {}).get(node) or {}).get("config") or {}) if node else {}
        spec_cfg = next(((n.get("config") or {}) for n in nodes if n.get("id") == node), {}) if node else {}
        for cfg in (lock_cfg, spec_cfg):
            if cfg.get("domain", "hidden") == "hidden" and ok(cfg.get("target")):
                return cfg["target"]
        for v in ((spec.get("tags") or {}).get("target"), (spec.get("conditions") or {}).get("target")):
            if ok(v):
                return v
        cands = {cfg["target"] for cfg in ((n.get("config") or {}) for n in nodes)
                 if cfg.get("domain") != "source" and ok(cfg.get("target"))}
        return cands.pop() if len(cands) == 1 else None

    def _code_version(self, algorithm_id: str, code: str) -> int | None:
        """同一算法的评测代码按首次出现时间编号（第 1 版、第 2 版……），供页面说清“哪几轮用的是同一版评测代码”。
        只按公开报告编号：封存报告用过的代码不占号，页面上的版本号不会出现无法解释的空缺。"""
        if not algorithm_id or not code:
            return None
        ranks = self.__dict__.get("_code_ranks")
        if ranks is None:
            first: dict[tuple[str, str], str] = {}
            for r in self.store.q("SELECT provenance_json, created_at FROM artifacts WHERE kind IN "
                                  "('EvaluationReport', 'AuditReport', 'HoldoutReport') AND visibility='public'"):
                try:
                    prov = json.loads(r["provenance_json"] or "{}")
                except ValueError:
                    continue
                k = ((prov.get("algorithm") or "").split("@")[0], code_id(prov))
                if k[0] and k[1] and (k not in first or (r["created_at"] or "") < first[k]):
                    first[k] = r["created_at"] or ""
            ranks = {}
            for alg in {k[0] for k in first}:
                for i, k in enumerate(sorted((k for k in first if k[0] == alg), key=lambda k: first[k]), start=1):
                    ranks[k] = i
            self._code_ranks = ranks
        return ranks.get((algorithm_id, code))

    def _current_code(self, algorithm_id: str) -> dict:
        """某算法当前登记的代码是第几版（编号同 _code_version）；当前代码还没有产出过公开报告时 current 为 None
        （页面写“当前代码尚未用于检验 / 评测”）。"""
        code = self._code_of(algorithm_id)
        return {"algorithm": algorithm_id, "current": self._code_version(algorithm_id, code) if code else None}

    def _code_version_of(self, prov: Any) -> int | None:
        """产物来源（provenance）登记的算法与代码摘要 → 该算法的代码版本序号；各接口共用这一种取法。"""
        prov = prov if isinstance(prov, dict) else {}
        return self._code_version(str(prov.get("algorithm") or "").split("@")[0], code_id(prov))

    def _holdout_versions_by_exp(self) -> dict[str, set[int]]:
        """实验 → 实验内公开留出检验报告（builtin.sysid.holdout）的代码版本序号集合；每个请求只扫描一次。"""
        idx = self.__dict__.get("_holdout_by_exp")
        if idx is None:
            idx = {}
            for r in self.store.q("SELECT a.provenance_json AS prov, r.experiment_id AS eid FROM artifacts a "
                                  "JOIN runs r ON r.run_id = a.run_id WHERE a.kind='HoldoutReport' "
                                  "AND a.visibility='public' AND COALESCE(r.experiment_id, '') != ''"):
                try:
                    prov = json.loads(r["prov"] or "{}")
                except ValueError:
                    continue
                prov = prov if isinstance(prov, dict) else {}
                if str(prov.get("algorithm") or "").split("@")[0] != HOLDOUT_ALGO:
                    continue
                v = self._code_version_of(prov)
                if v is not None:
                    idx.setdefault(r["eid"], set()).add(v)
            self._holdout_by_exp = idx
        return idx

    def _code_of(self, algorithm_id: str) -> str:
        return code_id(registry.load(self.store, algorithm_id) or {})

    def _code_now(self) -> str:
        return self._code_of(EVAL_ALGO)

    def _fit_brief(self, art: dict | None) -> dict | None:
        """拟合出的 Twin 候选：逐参数与父版本对比（相对变化从大到小），附拟合前后误差。"""
        from .physics import TEMPLATES
        if not art:
            return None
        spec, bad = self._safe_json(art["artifact_id"])
        if not isinstance(spec, dict):
            return {"artifact_id": art["artifact_id"], "integrity": bad, "params": []}
        fs = spec.get("fit_summary") or {}
        tpl = TEMPLATES.get(spec.get("template") or "")
        specs = {p.name: p.model_dump(mode="json") for p in tpl.param_specs} if tpl else {}
        parent_params = {}
        if spec.get("parent"):
            ps, _ = self._safe_json(spec["parent"])
            if isinstance(ps, dict):
                parent_params = ps.get("params") or {}
        rows = []
        for name, v in (fs.get("fitted") or {}).items():
            p = specs.get(name) or {}
            base = parent_params.get(name, p.get("nominal"))
            rel = (v - base) / abs(base) if isinstance(base, (int, float)) and isinstance(v, (int, float)) and base else None
            rows.append({"name": name, "label": p.get("description") or name, "unit": p.get("unit") or "",
                         "base": base, "value": v, "std": (fs.get("std") or {}).get(name), "rel_change": _num(rel),
                         "range": p.get("range"), "scale": p.get("scale")})
        rows.sort(key=lambda r: -abs(r["rel_change"]) if r["rel_change"] is not None else 0.0)
        return {"artifact_id": art["artifact_id"], "template": spec.get("template"), "parent": spec.get("parent"),
                "params": rows, "fit_rmse_before": fs.get("fit_rmse_before"), "fit_rmse_after": fs.get("fit_rmse_after"),
                "residual_scale": fs.get("residual_scale"), "flags": fs.get("flags") or [],
                "evidence_kind": art["evidence_kind"],
                "fixture_lineage": bool((art.get("provenance") or {}).get("fixture_lineage"))}

    def _headline(self) -> dict | None:
        """首页“最新结果”：最近一次成功的管线 B 运行中，同任务/同协议版本/同目标/同划分的
        修正前（eval_nominal）与修正后（eval_fit）两条评测——两者都必须是公开、文件完好、
        仿真证据且血缘中没有合成输入。没有满足条件的运行就返回 None（前端显示“未评测”）。"""
        found = []
        for r in self.store.runs(limit=300, status="succeeded"):
            if r.get("pipeline") != "B":
                continue
            evs = {e["node"]: e for e in self.store.evaluations(run_id=r["run_id"])}
            if "eval_nominal" not in evs or "eval_fit" not in evs:
                continue
            before, after = self._eval_brief(evs["eval_nominal"]), self._eval_brief(evs["eval_fit"])
            if not before or not after or before.get("integrity") or after.get("integrity"):
                continue
            if any(x["evidence_kind"] != "sim" or x["fixture_lineage"] for x in (before, after)):
                continue
            if any(before[k] != after[k] for k in ("task_id", "task_version", "domain", "split")):
                continue
            # 目标：评测登记的 domain（新版为 hidden/<目标>；旧版只写 hidden，此时取运行规格里声明的目标）
            spec = r.get("spec") or {}
            target = before["domain"] if "/" in (before["domain"] or "") else (
                (spec.get("tags") or {}).get("target") or (spec.get("conditions") or {}).get("target") or before["domain"])
            key = (before["task_id"], before["task_version"], before["split"], target)
            if found and found[0]["key"] != key:
                continue          # 上一轮只取同任务/同协议版本/同划分/同目标的
            found.append({"run": r, "before": before, "after": after, "key": key})
            if len(found) == 6:
                break
        if not found:
            return None
        out = self._headline_payload(found[0]["run"], found[0]["before"], found[0]["after"])
        # 同设置（同任务/协议版本/划分/目标）的全部轮次，最新在前：首页据此如实显示结果随轮次与评测代码版本的变化
        keep = ("n_success", "n_valid", "success_rate", "mean_rmse_rad", "mean_lag_ms", "mean_max_err_rad",
                "controller", "code", "code_version", "episode_stats", "terminal_counts")
        out["rounds"] = [{"run_id": f["run"]["run_id"], "created_at": f["run"].get("created_at"),
                          "code": f["after"].get("code"), "code_version": f["after"].get("code_version"),
                          "before": {k: f["before"].get(k) for k in keep}, "after": {k: f["after"].get(k) for k in keep}}
                         for f in found]
        out["previous"] = ({k: out["rounds"][1][k] for k in ("run_id", "created_at", "before", "after")}
                           if len(found) > 1 else None)
        return out

    def _headline_payload(self, run: dict, before: dict, after: dict) -> dict:
        met = (run.get("result") or {}).get("metrics") or {}
        arts = {(a["node"], a["kind"]): a for a in self.store.artifacts(run_id=run["run_id"])
                if a["visibility"] == "public"}
        model = None
        hold = arts.get(("holdout", "HoldoutReport"))
        if hold:
            s = hold.get("summary") or {}
            model = {"base_rad": s.get("base_rmse"), "candidate_rad": s.get("candidate_rmse"),
                     "improvement": s.get("relative_improvement"), "accept": s.get("accept"),
                     "artifact_id": hold["artifact_id"], "evidence_kind": hold["evidence_kind"],
                     "fixture_lineage": bool((hold.get("provenance") or {}).get("fixture_lineage")),
                     "probes": met.get("holdout_obs/cost.hidden_probes")}
        controllers = {}
        for role, node in (("before", "ctrl_nominal"), ("after", "ctrl_fit")):
            pkg_art = arts.get((node, "ControllerPackage"))
            pkg, _ = self._safe_json(pkg_art["artifact_id"]) if pkg_art else (None, None)
            if isinstance(pkg, dict):
                tr = pkg.get("trained_on") if isinstance(pkg.get("trained_on"), dict) else {}
                controllers[role] = self._controller_brief(pkg) | {"train_rmse_rad": tr.get("train_rmse_rad"),
                                                                   "artifact_id": pkg_art["artifact_id"]}
        fit = self._fit_brief(arts.get(("fit", "TwinSpec")))
        if fit is not None:
            fit["probes"] = met.get("hidden_obs/cost.hidden_probes")
        t = self.store.task(before["task_id"])
        task = self.c._task_brief(t) if t else {"task_id": before["task_id"]}
        target = self.store.target(before["domain"]) or {}
        return {"run_id": run["run_id"], "title": run.get("title"), "created_at": run.get("created_at"),
                "ended_at": run.get("ended_at"), "principal": run.get("principal"), "session": run.get("session"),
                "task": {k: task.get(k) for k in ("task_id", "version", "status", "title", "eval_seeds",
                                                   "episodes_per_seed", "thresholds", "purpose", "pass_rule")},
                "target": {"target_id": target.get("target_id") or before["domain"], "role": target.get("role"),
                           "template": target.get("template"), "notes": target.get("notes")},
                "before": before, "after": after, "model": model, "fit": fit, "code": after["code"],
                "controllers": controllers or None}

    @staticmethod
    def _controller_brief(pkg: dict) -> dict:
        """ControllerPackage 的关键参数（预瞄提前量、增益、积分增益）与整定所用模型；伺服控制器没有参数，均为 None。"""
        prm = pkg.get("params") if isinstance(pkg.get("params"), dict) else {}
        tr = pkg.get("trained_on") if isinstance(pkg.get("trained_on"), dict) else {}
        return {"kind": pkg.get("kind"), "controller_id": pkg.get("controller_id"), "lead_s": prm.get("lead_s"),
                "gain": prm.get("gain"), "ki": prm.get("ki"), "twin_label": tr.get("twin_label")}

    def _node_controller(self, node: dict) -> dict | None:
        """管线步骤产出（或缓存复用）的控制器 ControllerPackage 的参数：只读公开产物；
        步骤不产出控制器、尚无产物、产物封存或文件读不到 / 内容不符时为 None。"""
        for ref in (node.get("outputs_info") or {}).values():
            if not isinstance(ref, dict) or ref.get("kind") != "ControllerPackage" or ref.get("sealed"):
                continue
            a = self._public(ref.get("artifact_id"))
            if a is None or a["kind"] != "ControllerPackage":
                continue
            pkg, _ = self._safe_json(a["artifact_id"])
            if isinstance(pkg, dict):
                return self._controller_brief(pkg)
        return None

    def _exp_brief(self, e: dict) -> dict:
        """实验摘要：假设、各组说明、研究对象（目标环境与模型模板）、关联的研究记忆主张，以及报告里每个非成本指标的
        逐种子数值与方向（不在面板端补算报告）。"""
        spec = e.get("spec") or {}
        arms = [{"name": a.get("name"), "role": a.get("role"), "description": a.get("description")}
                for a in spec.get("arms") or []]
        runs = self.store.runs(limit=500, experiment_id=e["experiment_id"])
        targets, templates = self._exp_scope(spec)
        # 完成时间：实验内运行的最晚结束时间；仍有运行未结束（排队 / 运行中）或没有运行时为 None
        ends = [r["ended_at"] for r in runs if r.get("ended_at")]
        active = any(r["status"] in ("running", "submitted") for r in runs)
        # 实验内留出检验所用的代码版本序号：唯一时给整数，不唯一时给升序列表，没有留出检验时为 None
        hv = sorted(self._holdout_versions_by_exp().get(e["experiment_id"], ()))
        out = {"experiment_id": e["experiment_id"], "title": e.get("title"), "kind": e.get("kind"),
               "status": e.get("status"), "created_at": e.get("created_at"), "created_by": e.get("created_by"),
               "session": e.get("session"), "hypothesis": spec.get("hypothesis"), "arms": arms,
               "seeds": spec.get("seeds") or [], "interventions": spec.get("interventions") or [],
               "budget": (spec.get("base") or {}).get("budget") or {}, "result": None,
               "targets": targets, "templates": templates, "claims": self._exp_claims(e), "task_status": None,
               "ended_at": max(ends) if ends and not active else None,
               "holdout_code_version": (hv[0] if len(hv) == 1 else hv) if hv else None}
        out |= self._exp_phase(e.get("status") or "", [r["status"] for r in runs])
        out |= self.c.report_state(e.get("report_artifact"))
        rep, bad = self._safe_json(e["report_artifact"]) if e.get("report_artifact") else (None, None)
        if bad:
            out["report_integrity"] = bad
        arm = next(iter(rep.get("arms") or []), None) if isinstance(rep, dict) else None
        arm = arm if isinstance(arm, dict) else None
        # 含控制指标（任务判定）的实验：给出所用任务（版本）的当前状态（草案/冻结）
        if (spec.get("metrics") or {}).get("control") or any(
                isinstance(m, dict) and m.get("category") == "control" for m in (arm or {}).get("metrics") or []):
            out["task_status"] = self._exp_task_status(spec, runs)
        if not arm:
            return out
        pairs = [p for p in arm.get("pairs") or [] if isinstance(p, dict)]
        # 有效配对两臂运行的指标证据血缘（与 Api.experiment() 的取法一致，只看有效配对——页面也只用有效配对的数值）
        by_id = {r["run_id"]: r for r in runs}
        valid_runs = [by_id.get(p[x]) or self._run_cached(p[x]) for p in pairs if p.get("valid")
                      for x in ("run_a", "run_b") if isinstance(p.get(x), str) and p[x]]
        metrics = []
        for m in arm.get("metrics") or []:
            if m.get("category") == "cost":
                continue
            a = [x for x in (m.get("a") or []) if isinstance(x, (int, float))]
            b = [x for x in (m.get("b") or []) if isinstance(x, (int, float))]
            flags = [self._metric_lineage(r, m.get("metric") or "") for r in valid_runs]
            if any(f is True for f in flags):
                lineage = True
            elif flags and all(f is False for f in flags):
                lineage = False
            else:       # 没有有效配对，或有效配对的运行没登记该指标证据：沿用报告自己的标记（保守）
                lineage = bool(m.get("fixture_lineage"))
            metrics.append({"metric": m.get("metric"), "category": m.get("category"), "unit": m.get("unit"),
                            "a": m.get("a"), "b": m.get("b"), "mean_a": _num(sum(a) / len(a)) if a else None,
                            "mean_b": _num(sum(b) / len(b)) if b else None, "mean_delta": _num(m.get("mean_delta")),
                            "positive": m.get("positive"), "negative": m.get("negative"),
                            "sense": metric_sense(m.get("metric") or ""), "evidence": m.get("evidence"),
                            "fixture_lineage": lineage})
        out["result"] = {"arm": arm.get("arm"), "vs": arm.get("vs"), "valid_pairs": arm.get("valid_pairs"),
                         "n_pairs": len(arm.get("pairs") or []), "complete": rep.get("complete"),
                         "metrics": metrics,
                         # 逐配对（按种子顺序；status=missing 的配对缺运行，不进 a/b 数组）
                         "pairs": [{"seed": p.get("seed"), "valid": p.get("valid"), "status": p.get("status")}
                                   for p in pairs]}
        return out

    @staticmethod
    def _exp_scope(spec: dict) -> tuple[list[str], list[str]]:
        """实验涉及的目标环境与模型模板（按出现顺序去重）：基线节点 config.target 与输入里的 ref:twin/<模板>，
        再加各组覆盖里以 .target 结尾的值与指向 ref:twin/ 的输入覆盖。"""
        targets: list[str] = []
        templates: list[str] = []

        def add_target(v):
            if isinstance(v, str) and v and v not in targets:
                targets.append(v)

        def add_template(v):
            if isinstance(v, str) and v.startswith("ref:twin/"):
                name = v[len("ref:twin/"):].split("@", 1)[0]
                if name and name not in templates:
                    templates.append(name)

        for n in (spec.get("base") or {}).get("nodes") or []:
            if not isinstance(n, dict):
                continue
            add_target((n.get("config") or {}).get("target"))
            for v in (n.get("inputs") or {}).values():
                add_template(v)
        for arm in spec.get("arms") or []:
            for k, v in ((arm or {}).get("overrides") or {}).items():
                if k.endswith(".target"):
                    add_target(v)
                elif k.endswith(".config") and isinstance(v, dict):
                    add_target(v.get("target"))
                if ".inputs." in k:
                    add_template(v)
                elif k.endswith(".inputs") and isinstance(v, dict):
                    for x in v.values():
                        add_template(x)
        return targets, templates

    def _exp_task_status(self, spec: dict, runs: list[dict]) -> str | None:
        """实验所用任务（版本）的当前状态：优先取各运行锁里解析出的 task/task_version，没有运行时取规格里声明的任务
        （当前版本）。所用任务的状态不唯一或无从确定时为 None。"""
        used: set[tuple] = set()
        for r in runs:
            for entry in (r.get("lock") or {}).values():
                cfg = (entry or {}).get("config") or {}
                if (entry or {}).get("action") != "skip" and isinstance(cfg.get("task"), str) and cfg["task"]:
                    ver = cfg.get("task_version")
                    used.add((cfg["task"], ver if isinstance(ver, int) and not isinstance(ver, bool) else None))
        if not used:
            for n in (spec.get("base") or {}).get("nodes") or []:
                t = ((n or {}).get("config") or {}).get("task") if isinstance(n, dict) else None
                if isinstance(t, str) and t:
                    used.add((t, None))
        statuses = {(self._task_cached(tid, ver) or {}).get("status") for tid, ver in used}
        return statuses.pop() if len(statuses) == 1 else None

    def _memory_index(self) -> dict[str, list[dict]]:
        """研究记忆按实验索引（links.experiments 或 links.evidence[].experiment_id）；每个请求只扫描一次。"""
        if self._mem_by_exp is None:
            idx: dict[str, list[dict]] = {}
            for m in self.store.memory(limit=MEMORY_SCAN_CAP):
                links = m.get("links") if isinstance(m.get("links"), dict) else {}
                exps = links.get("experiments")
                ids = {exps} if isinstance(exps, str) else (
                    {x for x in exps if isinstance(x, str)} if isinstance(exps, list) else set())
                evs = links.get("evidence")
                for ev in evs if isinstance(evs, list) else []:
                    if isinstance(ev, dict) and isinstance(ev.get("experiment_id"), str):
                        ids.add(ev["experiment_id"])
                for eid in ids:
                    idx.setdefault(eid, []).append(m)
            self._mem_by_exp = idx
        return self._mem_by_exp

    def _evidence(self, m: dict) -> dict:
        """研究记忆条目的 evidence_status 一项（没有依据的没有）；每个请求每条只算一次。"""
        cache = self.__dict__.setdefault("_evidence_cache", {})
        if m["item_id"] not in cache:
            cache[m["item_id"]] = self.c._evidence(m)
        return cache[m["item_id"]]

    def _exp_claims(self, e: dict) -> list[dict]:
        """指向本实验的研究记忆条目。registered_at 是登记时预先声明主张的时间（没有声明主张为 None）；
        preregistered = 主张登记早于实验创建（探索性观察与预注册检验由此区分）。"""
        created = e.get("created_at") or ""
        rows = []
        for m in self._memory_index().get(e["experiment_id"], []):
            claim = (m.get("links") or {}).get("claim")
            claim = claim if isinstance(claim, dict) else None
            reg = (claim or {}).get("registered_at")
            reg = reg if isinstance(reg, str) and reg else None
            rows.append(((reg or m.get("created_at") or "", m["item_id"]), {
                "item_id": m["item_id"], "kind": m.get("kind"), "title": m.get("title"), "status": m.get("status"),
                "registered_at": reg, "preregistered": bool(reg and created and reg < created),
                "claim": {"metric": claim.get("metric"), "direction": claim.get("direction")} if claim else None}
                | self._evidence(m)))
        rows.sort(key=lambda x: x[0])      # 按时间：主张登记时间；没有声明主张的按条目创建时间
        return [c for _, c in rows]

    def _subjects(self, pending: dict) -> list[dict]:
        """研究对象分级：参考模型 / 合成测试模型（实验库内的模板）与计划接入的公开模型、CyberHand 仿真、真机。"""
        from .physics import TEMPLATES
        used: dict[str, int] = {}
        for r in self.store.runs(limit=1000):
            # 运行用到的模板：节点输入里引用的 ref:twin/<模板>（实验臂的规格没有模板标签，只能从输入看）
            spec = r.get("spec") or {}
            refs = {v.split("/", 1)[1] for n in spec.get("nodes") or [] for v in (n.get("inputs") or {}).values()
                    if isinstance(v, str) and v.startswith("ref:twin/")}
            tpl = (spec.get("tags") or {}).get("template") or (spec.get("conditions") or {}).get("robot")
            for t in refs | ({tpl} if tpl else set()):
                used[t] = used.get(t, 0) + 1
        out = []
        for tid, t in TEMPLATES.items():
            out.append({"key": tid, "class": "reference" if t.evidence_kind == "sim" else "synthetic",
                        "name": tid, "description": t.description, "backend": t.backend,
                        "evidence_kind": t.evidence_kind, "runs": used.get(tid, 0),
                        "status": "in_use" if used.get(tid) else "registered"})
        real = self.store.target(REAL_TARGET) or {}
        out += [{"key": "public-hand", "class": "public", "name": "公开多指绳驱手模型", "status": "not_connected",
                 "runs": 0, "pending": pending.get("P-17")},
                {"key": "cyberhand-sim", "class": "cyberhand_sim", "name": "CyberHand 仿真模型", "status": "waiting",
                 "runs": 0, "pending": pending.get("P-1")},
                {"key": "cyberhand-real", "class": "cyberhand_real", "name": "真实 CyberHand",
                 "status": real.get("status") or "unavailable", "runs": 0, "pending": pending.get("P-9"),
                 "notes": real.get("notes")}]
        return out

    def _progress(self, pending_open: list[dict]) -> list[dict]:
        """各引擎子系统的登记状态（modules.py）+ 归到该引擎的未决事项（docs/PENDING.md）。"""
        from .modules import modules as module_list, summary as module_summary
        mods, summ = module_list(), module_summary()
        out = []
        for eng, (en, zh, owner, areas) in ENGINE_INFO.items():
            ms = [m for m in mods if m["engine"] == eng]
            out.append({"key": eng, "title": zh, "en": en, "owner": owner, "total": len(ms),
                        "counts": summ.get(eng, {}),
                        "modules": [{k: m.get(k) for k in ("id", "name", "status", "detail")} for m in ms],
                        "pending": [p for p in pending_open if p["area"] in areas]})
        return out

    def _activity_feed(self, limit: int = 10) -> list[dict]:
        items = []
        for e in self.store.experiments(30):
            items.append({"ts": e.get("created_at"), "kind": "experiment", "id": e["experiment_id"],
                          "experiment": self._exp_brief(e)})
        for r in self.store.runs(limit=60):
            if r.get("experiment_id"):
                continue
            b = self.c._run_brief(r)
            ev = [x for x in (r.get("evidence_kind") or "").split("+") if x]
            spec = r.get("spec") or {}
            tpl = str((spec.get("tags") or {}).get("template") or (spec.get("conditions") or {}).get("robot") or "")
            synthetic_tpl = tpl.startswith("fixture")
            items.append({"ts": r.get("created_at"), "kind": "run", "id": r["run_id"],
                          "run": {k: b.get(k) for k in ("run_id", "title", "pipeline", "mode", "status", "evidence_kind",
                                                        "principal", "session", "failure", "metrics")}
                          | {"purpose": ((r.get("spec") or {}).get("tags") or {}).get("purpose"),
                             # 只有合成数据 / 替身证据的运行是软件自检，不是研究结果
                             "self_test": synthetic_tpl or (bool(ev) and "sim" not in ev and "real" not in ev)}})
        for m in self.store.memory(limit=30):
            items.append({"ts": m.get("updated_at"), "kind": "memory", "id": m["item_id"],
                          "memory": {k: m.get(k) for k in ("item_id", "kind", "title", "status", "session",
                                                           "principal")} | self._evidence(m)})
        items.sort(key=lambda x: x["ts"] or "", reverse=True)
        return items[:limit]

    def _activity_counts(self) -> dict:
        n_self = 0
        for r in self.store.runs(limit=1000):
            ev = [x for x in (r.get("evidence_kind") or "").split("+") if x]
            spec = r.get("spec") or {}
            tpl = str((spec.get("tags") or {}).get("template") or (spec.get("conditions") or {}).get("robot") or "")
            if tpl.startswith("fixture") or (ev and "sim" not in ev and "real" not in ev):
                n_self += 1
        return {"self_test_runs": n_self}

    def summary(self):
        pend = _pending_items()
        pend_open = [p for p in pend if not p["resolved"]]
        runs = self.store.runs(limit=1)
        last = self.store.q1("SELECT MAX(COALESCE(ended_at, created_at)) m FROM runs")
        head = self._headline()
        code_now = self._code_now()
        return {"initialized_at": self.store.meta("initialized_at"), "as_of": last["m"] if last else None,
                "has_runs": bool(runs), "code": {"current": code_now,
                                                  "headline": head["code"] if head else None,
                                                  "fresh": bool(head) and head["code"] == code_now},
                "headline": head, "replay": self.latest_playback(), "subjects": self._subjects({p["id"]: p for p in pend}),
                "progress": self._progress(pend_open), "pending": pend_open,
                "tasks": self.c.tasks(), "activity": self._activity_feed(limit=16),
                "activity_counts": self._activity_counts()}

    def evolution(self):
        """性能演进：控制评测、模型留出验证、Twin 参数版本、对照实验，按时间升序；附各条结果的评测代码版本。"""
        control = [b for b in (self._eval_brief(e) for e in self.store.evaluations(limit=1000)) if b]
        control.sort(key=lambda x: x["created_at"] or "")
        model = []
        for a in self.store.artifacts(kind="HoldoutReport", limit=1000):
            if a["visibility"] != "public":
                continue
            s, r = a.get("summary") or {}, self._run_cached(a["run_id"])
            roles = {x["role"]: x["parent"] for x in self.store.q("SELECT parent, role FROM lineage WHERE child=?",
                                                                  (a["artifact_id"],))}
            obs = self.store.artifact(roles["holdout_obs"]) if roles.get("holdout_obs") else None
            cand = self.store.artifact(roles["twin_candidate"]) if roles.get("twin_candidate") else None
            # 留出探测段数（样本量）：只读公开观测的登记摘要
            pids = ((obs or {}).get("summary") or {}).get("probe_ids") if (obs or {}).get("visibility") == "public" else None
            model.append({"ts": a["created_at"], "run_id": a["run_id"], "artifact_id": a["artifact_id"],
                          "probes": len(pids) if isinstance(pids, list) else None,
                          "experiment_id": r.get("experiment_id"), "arm": r.get("arm"), "seed": r.get("seed"),
                          "pipeline": r.get("pipeline"), "run_title": r.get("title"),
                          "target": ((obs or {}).get("summary") or {}).get("target"),
                          "template": (((cand or {}).get("summary") or {}).get("label") or "").split("/")[0] or None,
                          "base_rad": s.get("base_rmse"), "candidate_rad": s.get("candidate_rmse"),
                          "improvement": s.get("relative_improvement"), "accept": s.get("accept"),
                          "evidence_kind": a["evidence_kind"],
                          "fixture_lineage": bool((a.get("provenance") or {}).get("fixture_lineage")),
                          "code": code_id(a.get("provenance") or {}),
                          "algorithm": ((a.get("provenance") or {}).get("algorithm") or "").split("@")[0],
                          # 模型检验代码版本序号（builtin.sysid.holdout 按代码摘要首次出现的先后编号，同 control）
                          "code_version": self._code_version_of(a.get("provenance"))})
        model.sort(key=lambda x: x["ts"] or "")
        # 代码版本按算法分别统计（不同算法的摘要不可互比）：前端据此在趋势图上标出“评测代码更新”
        codes: dict[str, dict] = {}
        for x in [*control, *({"code": m["code"], "created_at": m["ts"], "algorithm": m["algorithm"]} for m in model)]:
            if not x.get("code") or not x.get("algorithm"):
                continue
            g = codes.setdefault(x["algorithm"], {"algorithm": x["algorithm"], "current": self._code_of(x["algorithm"]),
                                                  "versions": {}})
            c = g["versions"].setdefault(x["code"], {"code": x["code"], "first": x["created_at"],
                                                     "last": x["created_at"], "n": 0})
            c["first"], c["last"], c["n"] = min(c["first"], x["created_at"]), max(c["last"], x["created_at"]), c["n"] + 1
        for g in codes.values():
            g["versions"] = sorted(g["versions"].values(), key=lambda c: c["first"])
        return {"codes": list(codes.values()), "control": control, "model": model, "twins": self._twin_evolution(),
                "experiments": [self._exp_brief(e) for e in self.store.experiments(200)],
                "audit": self._audit_reports(),
                # 当前登记的模型检验代码与评测代码各是第几版（与 /api/research 的 holdout_code 同一种取法）
                "holdout_code": self._current_code(HOLDOUT_ALGO), "eval_code": self._current_code(EVAL_ALGO)}

    def _audit_reports(self) -> dict:
        """独立验收报告（公开的 AuditReport 产物）：数量与最新一条（时间、运行、划分、汇总通过率）。"""
        n = self.store.q1("SELECT COUNT(*) n FROM artifacts WHERE kind='AuditReport' AND visibility='public'")["n"]
        r = self.store.q1("SELECT artifact_id, run_id, created_at, summary_json FROM artifacts "
                          "WHERE kind='AuditReport' AND visibility='public' ORDER BY created_at DESC LIMIT 1")
        last = None
        if r:
            s = json.loads(r["summary_json"]) if r["summary_json"] else {}
            s = s if isinstance(s, dict) else {}
            last = {"artifact_id": r["artifact_id"], "run_id": r["run_id"], "created_at": r["created_at"],
                    "split": s.get("split"), "task_version": s.get("task_version"),
                    "n_valid": s.get("n_valid"), "success_rate": s.get("success_rate")}
        return {"count": n, "last": last}

    def _report_episodes(self, report_aid: str) -> list[dict] | None:
        rep, _ = self._safe_json(report_aid)
        if not isinstance(rep, dict):
            return None
        return [{k: ep.get(k) for k in ("pair_key", "seed", "episode", "result", "terminal_reason", "metrics",
                                         "failure_windows", "trajectory_artifact")} for ep in rep.get("episodes") or []]

    def lab(self, tid: str):
        """仿真实验页：任务（人话判据）+ 研究用评测（仿真、无合成血缘）+ 同一运行内校准前/后配对（含逐回合）+ 带画面的执行。"""
        from .physics import TEMPLATES
        check_id(tid, "任务 ID")
        t = self.store.task(tid)
        if not t:
            raise HttpError(404, f"任务不存在 {tid}")
        task = self.c._task_brief(t)
        evals = [b for b in (self._eval_brief(e) for e in self.store.evaluations(task_id=tid, limit=500)) if b]
        research = [e for e in evals if e["evidence_kind"] == "sim" and not e["fixture_lineage"]]
        by_run: dict[str, dict] = {}
        for e in research:
            by_run.setdefault(e["run_id"], {})[e["node"]] = e
        pairs = []
        for run_id, nodes in by_run.items():
            b, a = nodes.get("eval_nominal"), nodes.get("eval_fit")
            if not b or not a or b.get("integrity") or a.get("integrity"):
                continue
            pairs.append({"run_id": run_id, "created_at": a["created_at"], "run_title": a.get("run_title"),
                          "run_created_at": self._run_cached(run_id).get("created_at"),
                          "target": a.get("target") if a.get("target") is not None else b.get("target"),
                          "domain": a["domain"], "split": a["split"], "task_version": a["task_version"],
                          "task_status": a["task_status"], "code": a["code"],
                          "before": b | {"episodes": self._report_episodes(b["report"]) or []},
                          "after": a | {"episodes": self._report_episodes(a["report"]) or []}})
        pairs.sort(key=lambda x: x["created_at"] or "", reverse=True)
        playback = None
        for fr in self.store.artifacts(kind="RenderFrames", limit=100):
            if fr["visibility"] != "public":
                continue
            run = self._run_cached(fr["run_id"])
            spec = run.get("spec") or {}
            if (spec.get("conditions") or {}).get("task") not in (tid, None):
                continue
            traj = [a for a in self.store.artifacts(run_id=fr["run_id"], kind="Trajectory") if a["node"] == fr["node"]]
            playback = {"run_id": fr["run_id"], "frames": fr["artifact_id"], "trajectory": traj[0]["artifact_id"] if traj else None,
                        "created_at": fr["created_at"], "run_created_at": run.get("created_at"),
                        "evidence_kind": fr["evidence_kind"],
                        "fixture_lineage": bool(traj and (traj[0].get("provenance") or {}).get("fixture_lineage")),
                        "template": (spec.get("tags") or {}).get("template") or (spec.get("conditions") or {}).get("robot"),
                        "title": run.get("title"), "score": self._score_of(fr["run_id"], tid)}
            break
        kin = {tid: t.kinematics for tid, t in TEMPLATES.items() if t.kinematics}
        counts = {"all": len(evals), "research": len(research),
                  "synthetic": sum(1 for e in evals if e["evidence_kind"] != "sim" or e["fixture_lineage"])}
        split_evals = {}
        for e in research:
            split_evals[e["split"]] = split_evals.get(e["split"], 0) + 1
        return {"task": task, "evaluations": research, "counts": counts, "split_evals": split_evals, "pairs": pairs,
                "playback": playback, "kinematics": kin, "tasks": self.c.tasks(),
                "targets": [self._target_brief(x) for x in self.store.targets()],
                # 当前登记的评测代码版本（与 summary.code.current 同源）：页面据此判断结果是否来自上一版平台代码
                "code_now": self._code_now()}

    @staticmethod
    def _target_brief(x: dict) -> dict:
        """目标环境一行：证据类型以能力声明为准（目标表没有单独的列）；plan 是能力声明里的接入说明。"""
        caps = x.get("capabilities") or {}
        out = {k: x.get(k) for k in ("target_id", "role", "template", "status", "evidence_kind", "notes")}
        if out["evidence_kind"] is None:
            out["evidence_kind"] = caps.get("evidence_kind")
        out["plan"] = caps.get("notes")
        return out

    def _score_of(self, run_id: str, task_id: str | None = None) -> dict | None:
        """同一运行 score 节点的单条执行判定（字段与 latest_playback.score 一致）；只取公开报告，可按任务过滤。"""
        for e in self.store.evaluations(run_id=run_id):
            if e["node"] != "score" or (task_id is not None and e.get("task_id") != task_id):
                continue
            if self._public(e.get("report_artifact")) is None:
                continue
            return {"success_rate": e["success_rate"], "metrics": e.get("metrics") or {}, "n_valid": e["n_valid"],
                    "n_success": e["n_success"], "task_status": e["task_status"]}
        return None

    def research(self):
        """科研中心：研究线（按实验标签聚合，含平台发起的对照）、研究记忆（含状态历史）、会话、科研额度、隔离检查、候选算法。"""
        exps = self.store.experiments(200)
        threads: dict[str, dict] = {}
        for e in exps:
            spec = e.get("spec") or {}
            tag = ((spec.get("base") or {}).get("tags") or {}).get("experiment") or (spec.get("pdf_refs") or [None])[0] or e["experiment_id"]
            th = threads.setdefault(tag, {"key": tag, "hypothesis": spec.get("hypothesis"), "experiments": [], "memory": []})
            th["experiments"].append(self._exp_brief(e))
        mem = self.store.memory(limit=300)
        for m in mem:
            item = self.store.memory_item(m["item_id"]) or m
            links = m.get("links") or {}
            ids = set(links.get("experiments") or [])
            for ev in links.get("evidence") or []:
                if isinstance(ev, dict) and ev.get("experiment_id"):
                    ids.add(ev["experiment_id"])
            brief = {k: m.get(k) for k in ("item_id", "kind", "title", "body", "status", "session", "principal",
                                           "created_at", "updated_at", "tags")} | {
                "claim": links.get("claim"), "evidence": links.get("evidence") or [], "experiments": sorted(ids),
                "history": [{"at": h.get("at"), "by": h.get("by"), "change": h.get("change")} for h in item.get("history") or []]
            } | self._evidence(m)
            placed = False
            for th in threads.values():
                if ids & {x["experiment_id"] for x in th["experiments"]} or th["key"] in (m.get("tags") or []):
                    th["memory"].append(brief)
                    placed = True
                    break
            if not placed:
                threads.setdefault("_unthreaded", {"key": "_unthreaded", "hypothesis": None, "experiments": [], "memory": []})["memory"].append(brief)
        for th in threads.values():
            th["experiments"].sort(key=lambda x: x["created_at"] or "")
            th["last"] = max([x["created_at"] or "" for x in th["experiments"]] + [x["updated_at"] or "" for x in th["memory"]] or [""])
        act = self.c.activity()
        ledgers = [l for l in self.store.ledgers("target:") if "/research:" in l["ledger_id"]]
        tmap = {x["target_id"]: x for x in self.store.targets()}
        for l in ledgers:
            tid = l["scope"].split(":", 1)[1]
            l["target"] = tid
            l["target_evidence"] = (tmap.get(tid) or {}).get("evidence_kind")
            l["target_template"] = (tmap.get(tid) or {}).get("template")
        sessions: dict[str, dict] = {}
        for r in self.store.runs(limit=1000):
            if not r.get("session"):
                continue
            d = sessions.setdefault(r["session"], {"session": r["session"], "runs": 0, "experiments": set(), "first": r["created_at"],
                                                   "last": r["created_at"], "principal": r.get("principal")})
            d["runs"] += 1
            if r.get("experiment_id"):
                d["experiments"].add(r["experiment_id"])
            d["first"], d["last"] = min(d["first"], r["created_at"]), max(d["last"], r["created_at"])
        sess = [d | {"experiments": len(d["experiments"])} for d in sessions.values()]
        sess.sort(key=lambda d: d["last"], reverse=True)
        # 被拒操作的真实总数（不含面板只读浏览 viewer 的被拒读取）；activity.denials 只列最近 50 条
        denials = self.store.q1(
            "SELECT COUNT(*) n FROM access_log WHERE allowed=0 AND COALESCE(role,'')!='viewer'")["n"]
        # B 线最新一轮校准（与首页主结果同一次运行）：结论“对 B 线的影响”只比较探测次数、模板与目标环境
        head = self._headline()
        b_fit = None
        if head and head.get("fit"):
            b_fit = {"run_id": head.get("run_id"), "probes": head["fit"].get("probes"),
                     "template": head["fit"].get("template"), "target": (head.get("target") or {}).get("target_id")}
        return {"threads": sorted(threads.values(), key=lambda t: t["last"], reverse=True), "sessions": sess,
                "ledgers": ledgers, "denials": denials, "viewer_denials": act["viewer_denials"],
                "research_algorithms": act["research_algorithms"], "memory_total": len(mem),
                "holdout_code": self._current_code(HOLDOUT_ALGO), "b_latest_fit": b_fit}

    def _representative_run(self, code: str) -> dict | None:
        """管线页的代表运行：该管线最近一次完整（full）、非实验臂、非辅助（tags.purpose）的运行；
        正在运行的直接选它；否则优先仿真证据的运行，没有时退回最近一次（例如只有合成夹具运行）。"""
        fallback = None
        for r in self.store.runs(limit=300):
            if r.get("pipeline") != code or r.get("experiment_id") or r.get("mode") != "full":
                continue
            if ((r.get("spec") or {}).get("tags") or {}).get("purpose"):
                continue
            if r["status"] in ("running", "submitted") or "sim" in (r.get("evidence_kind") or "").split("+"):
                return r
            fallback = fallback or r
        return fallback

    def pipeline_view(self):
        algos = {a["algo_ref"]: a for a in self.c.algorithms()}
        optional = {a["algo_ref"]: list((a.get("manifest") or {}).get("optional_inputs") or [])
                    for a in self.store.algorithms()}
        real = self._real_status()
        out = {}
        for code in ("A", "B"):
            n_runs = self.store.q1("SELECT COUNT(*) n FROM runs WHERE pipeline=?", (code,))["n"]
            rep = self._representative_run(code)
            # 与代表运行无关的接入状态：真机（A/B 都给）与独立验收（B）
            extra = {"real": real} | ({"audit": self._audit_status()} if code == "B" else {})
            if not rep:
                out[code] = {"run": None, "nodes": [], "evaluations": [], "runs": n_runs} | extra
                continue
            d = self.run(rep["run_id"])
            spec = d.get("spec") or {}
            # 本次运行里每个步骤实际接上的输入名（计划解析结果）；清单里的可选输入不一定接
            wired = {p.get("id"): sorted((p.get("inputs") or {}).keys())
                     for p in ((d["run"].get("plan") or {}).get("nodes") or []) if isinstance(p, dict)}
            nodes = []
            for n in d["dag"]:
                a = algos.get(n["op"] or "") or {}
                ref = n["op"] or ""
                nodes.append({"id": n["id"], "op": ref, "algorithm_id": a.get("algorithm_id") or ref.split("@")[0],
                              "version": a.get("version") or (ref.split("@")[1] if "@" in ref else None),
                              "namespace": ref.split(".")[0], "stage": n["stage"], "state": n["state"],
                              "deps": n["deps"], "metrics": n["metrics"], "started_at": n["started_at"],
                              "ended_at": n["ended_at"], "reused_from": n["reused_from"], "error": n["error"],
                              "config": {k: v for k, v in (n.get("config") or {}).items()
                                         if k in ("target", "domain", "task", "split", "strategy", "set", "params")
                                         and not (k == "target" and (n.get("config") or {}).get("domain") == "source")},
                              "changelog": a.get("changelog"), "known_limits": a.get("known_limits") or [],
                              "owner": a.get("owner"), "status": a.get("status"),
                              "outputs": {k: v.get("kind") for k, v in (n.get("outputs_info") or {}).items()},
                              # 算法清单声明的输入（名称 → 产物类型）、其中的可选输入与待确认问题；算法未登记时为 None。
                              # inputs_wired 是本次运行实际接上的输入名
                              "inputs": a.get("inputs") if a else None,
                              "optional_inputs": optional.get(n["op"] or "") if a else None,
                              "pending": a.get("pending") if a else None,
                              "inputs_wired": wired.get(n["id"]),
                              # 产出控制器的步骤（ctrl_nominal / ctrl_fit / train 等）：控制器类型与关键参数，
                              # 读产物 JSON；其他步骤、尚无产物或读不到时为 None
                              "controller": self._node_controller(n)}
                             # 产出报告的步骤（评测、模型检验、验收）：报告所用代码是该算法的第几版、是否就是当前登记的代码
                             | self._node_code(n))
            run = d["run"]
            out[code] = {"run": {k: run.get(k) for k in ("run_id", "title", "status", "created_at", "started_at",
                                                         "ended_at", "evidence_kind", "principal", "progress",
                                                         "current_node")}
                         | {"template": (spec.get("tags") or {}).get("template") or (spec.get("conditions") or {}).get("robot"),
                            "target": (spec.get("tags") or {}).get("target") or (spec.get("conditions") or {}).get("target"),
                            "failure": (run.get("result") or {}).get("failure")},
                         "nodes": nodes, "runs": n_runs,
                         "evaluations": [{k: e.get(k) for k in ("node", "task_id", "domain", "split", "n_valid",
                                                               "n_success", "success_rate", "evidence_kind",
                                                               "fixture_lineage", "sealed", "unavailable",
                                                               "episode_stats", "code_version")}
                                         | {"mean_rmse_rad": (e.get("metrics") or {}).get("mean_rmse_rad"),
                                            "mean_lag_ms": (e.get("metrics") or {}).get("mean_lag_ms"),
                                            "terminal_counts": self._eval_terminal_counts(e)}
                                         for e in d["evaluations"]]} | extra
        return out

    REPORT_KINDS = ("EvaluationReport", "HoldoutReport", "AuditReport")

    def _node_code(self, n: dict) -> dict:
        """步骤输出里的公开报告（评测 / 留出检验 / 验收）登记的算法与代码摘要 → {code_version, code_current}：
        代码版本序号与 _code_version 同一编号；code_current 表示这份代码是否就是该算法当前登记的代码。
        没有公开报告的步骤两者都为 None（页面只写实现性质，不写版本）。"""
        for ref in (n.get("outputs_info") or {}).values():
            if (ref or {}).get("kind") not in self.REPORT_KINDS or ref.get("sealed") or ref.get("missing"):
                continue
            a = self._public(ref.get("artifact_id"))
            prov = (a or {}).get("provenance") if a else None
            if not isinstance(prov, dict):
                continue
            alg = str(prov.get("algorithm") or "").split("@")[0]
            code = code_id(prov)
            v = self._code_version(alg, code)
            if v is not None:
                cur = self._code_of(alg)
                return {"code_version": v, "code_current": bool(cur) and cur == code}
        return {"code_version": None, "code_current": None}

    def _eval_terminal_counts(self, e: dict) -> dict | None:
        """运行详情里一条评测的终止原因计数（与 _eval_brief 同一算法）：只看公开、报告可读的评测；封存或不可读为 None。"""
        if e.get("sealed") or e.get("unavailable") or not e.get("artifact_id") or self._public(e["artifact_id"]) is None:
            return None
        return self._report_facts(e["artifact_id"])["terminal_counts"]

    def _real_status(self) -> dict | None:
        """真实硬件目标：登记状态、备注与能力声明里的接入计划；未登记时为 None。"""
        t = self.store.target(REAL_TARGET)
        if not t:
            return None
        return {"target_id": t["target_id"], "status": t.get("status"), "notes": t.get("notes"),
                "plan": (t.get("capabilities") or {}).get("notes")}

    def _audit_status(self) -> dict:
        """独立验收（管线 B 的最后一关）：验收任务的当前状态（验收只受理已冻结协议）、验收环境的状态、
        是否已有任何验收结果（audit 域评测或 AuditReport）、最近一次验收运行（含未成功的尝试）与最近一条公开结果。"""
        t = self._task_cached(AUDIT_TASK, None) or {}
        tgt = self.store.target(AUDIT_TARGET) or {}
        ev = self.store.q1("SELECT run_id FROM evaluations WHERE domain='audit' OR domain LIKE 'audit/%' "
                           "ORDER BY created_at DESC LIMIT 1")
        rp = self.store.q1("SELECT run_id FROM artifacts WHERE kind='AuditReport' ORDER BY created_at DESC LIMIT 1")
        nr = self.store.q1("SELECT nr.run_id FROM node_runs nr JOIN runs r ON r.run_id = nr.run_id "
                           "WHERE nr.op LIKE 'builtin.audit.evaluate@%' ORDER BY r.created_at DESC LIMIT 1")
        runs = [self._run_cached(x["run_id"]) for x in (ev, rp, nr) if x and x["run_id"]]
        runs = [r for r in runs if r]
        last = None
        if runs:
            r = max(runs, key=lambda x: x.get("created_at") or "")
            last = {"run_id": r["run_id"], "created_at": r.get("created_at"), "ended_at": r.get("ended_at"),
                    "status": r.get("status"), "failure": (r.get("result") or {}).get("failure")}
        result = None
        for e in self.store.q("SELECT * FROM evaluations WHERE domain='audit' OR domain LIKE 'audit/%' "
                              "ORDER BY created_at DESC LIMIT 20"):
            if self._public(e["report_artifact"]) is not None:
                result = {k: e[k] for k in ("run_id", "created_at", "task_version", "split", "n_valid", "n_success",
                                            "success_rate", "evidence_kind")}
                break
        return {"task_id": AUDIT_TASK, "task_version": t.get("version"), "task_status": t.get("status"),
                "target_id": AUDIT_TARGET, "target_status": tgt.get("status"),
                "ran": bool(ev or rp), "last_run": last, "result": result}

    @staticmethod
    def docs_index():
        out = []
        for key, (fn, title) in docs().items():
            f = _DOC_ROOT / "docs" / fn
            try:
                st = f.stat()
            except OSError:
                continue
            out.append({"name": key, "file": f"docs/{fn}", "title": title, "bytes": st.st_size,
                        "updated": st.st_mtime})
        return {"docs": out}

    @staticmethod
    def doc(name: str):
        known = docs()
        if name not in known:
            raise HttpError(404, "没有这份文档")
        fn, title = known[name]
        try:
            text = (_DOC_ROOT / "docs" / fn).read_text(encoding="utf-8")
        except OSError:
            raise HttpError(404, f"文档缺失 docs/{fn}") from None
        return {"name": name, "file": f"docs/{fn}", "title": title, "markdown": text}

    def _twin_evolution(self) -> list[dict]:
        from .physics import TEMPLATES
        all_specs = self.store.artifacts(kind="TwinSpec", limit=1000)
        out = []
        for tpl, t in TEMPLATES.items():
            ref = f"twin/{tpl}"
            head = self.store.get_ref(ref)
            versions = []
            for a in all_specs:
                s = a.get("summary") or {}
                if not (s.get("label") or "").startswith(tpl) or a["visibility"] != "public":
                    continue
                hold = None
                for x in self.store.q("SELECT child, role FROM lineage WHERE parent=?", (a["artifact_id"],)):
                    ch = self.store.artifact(x["child"])
                    if ch and ch["kind"] == "HoldoutReport" and ch["visibility"] == "public" and x["role"] == "twin_candidate":
                        hs = ch.get("summary") or {}
                        hold = {"candidate_rad": hs.get("candidate_rmse"), "base_rad": hs.get("base_rmse"),
                                "accept": hs.get("accept"), "artifact_id": ch["artifact_id"]}
                        break
                r = self._run_cached(a["run_id"]) if a.get("run_id") else {}
                # 拟合诊断（TwinSpec 的 fit_summary）：名义版本没有拟合 → 均为 None
                spec, bad = self._safe_json(a["artifact_id"])
                fs = (spec.get("fit_summary") if isinstance(spec, dict) else None) or {}
                fs = fs if isinstance(fs, dict) else {}
                v = {"artifact_id": a["artifact_id"], "label": s.get("label"), "origin": s.get("origin"),
                     "created_at": a["created_at"], "run_id": a.get("run_id"),
                     "experiment_id": r.get("experiment_id"), "arm": r.get("arm"), "seed": r.get("seed"),
                     "is_head": bool(head and head["artifact_id"] == a["artifact_id"]),
                     "fitted": s.get("fitted") or {}, "holdout": hold,
                     "evidence_kind": a["evidence_kind"],
                     "fixture_lineage": bool((a.get("provenance") or {}).get("fixture_lineage")),
                     "flags": fs.get("flags"), "strategy": fs.get("strategy"),
                     "residual_scale": fs.get("residual_scale")}
                if bad:
                    v["integrity"] = bad
                versions.append(v)
            versions.sort(key=lambda v: v["created_at"] or "")
            out.append({"template": tpl, "ref": ref, "backend": t.backend, "evidence_kind": t.evidence_kind,
                        "description": t.description, "head": head, "history": self.store.ref_history(ref),
                        "param_specs": [p.model_dump(mode="json") for p in t.param_specs], "versions": versions})
        return out


# ---------------------------------------------------------------------------- HTTP

def make_handler(pool: StorePool):
    class Handler(BaseHTTPRequestHandler):
        server_version = "CyberStudio/0.2"
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):  # 安静：只记录错误
            pass

        # ---- responses
        def _send(self, code: int, body: bytes, ctype: str, cache: str = "no-store"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, obj, code: int = 200):
            self._send(code, canon_json(obj).encode(), "application/json; charset=utf-8")

        def _error(self, code: int, message: str, **extra):
            self._json({"error": message, **extra}, code)

        # ---- request guards（DNS 重绑定 / 跨站请求）
        def _host_ok(self) -> bool:
            """只接受以本机名访问的请求：恶意域名经 DNS 重绑定指向 127.0.0.1 时 Host 头仍是该域名，会被拒。"""
            allowed = getattr(self.server, "allowed_hosts", None)
            if allowed is None:          # 显式绑定到非本机地址时由操作员自行负责
                return True
            host = (self.headers.get("Host") or "").strip().lower()
            return host in allowed

        def _origin_ok(self) -> bool:
            origin = self.headers.get("Origin")
            if origin is None:
                return True
            allowed = getattr(self.server, "allowed_hosts", None)
            if allowed is None:
                return True
            o = urlparse(origin)
            return o.scheme == "http" and (o.netloc or "").lower() in allowed

        # ---- routing
        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            u = urlparse(self.path)
            path, q = u.path, parse_qs(u.query)
            if not self._host_ok():
                return self._error(403, "Host 头不是本机地址（防 DNS 重绑定）")
            try:
                if path.startswith("/api/"):
                    return self._api_get(path[5:].strip("/"), q)
                if path in ("/blueprint", "/blueprint/"):
                    return self._static(BLUEPRINT)
                if path.startswith("/ext/"):
                    return self._ext_static(path[5:])
                rel = path.lstrip("/") or "index.html"
                target = (WEB_DIR / rel).resolve()
                if WEB_DIR.resolve() not in target.parents and target != WEB_DIR.resolve():
                    return self._error(403, "路径越界")
                if not target.is_file():
                    return self._error(404, "未找到")
                return self._static(target)
            except HttpError as e:
                return self._error(e.code, e.message, **e.extra)
            except providers.NotFound as e:
                return self._error(404, str(e))
            except PermissionDenied as e:
                return self._error(403, str(e), sealed=True)
            except BrokenPipeError:
                return None
            except Exception as e:  # noqa: BLE001
                return self._internal_error(e)

        def _internal_error(self, e: Exception):
            # 详情（可能含服务器绝对路径）只写服务端日志；响应只给通用消息与异常类型
            sys.stderr.write(f"[cyberstudio.server] {self.command} {self.path}\n{traceback.format_exc()}")
            return self._error(500, "服务器内部错误（详情见服务端日志）", type=type(e).__name__)

        def do_POST(self):
            u = urlparse(self.path)
            parts = u.path.strip("/").split("/")
            try:
                if len(parts) == 4 and parts[:2] == ["api", "runs"] and parts[3] == "cancel":
                    if not getattr(self.server, "allow_cancel", False):
                        return self._error(403, "面板未开启取消操作（启动时加 --allow-cancel）")
                    if self.client_address[0] not in ("127.0.0.1", "::1", "localhost"):
                        return self._error(403, "取消操作只接受本机请求")
                    # 跨站防护：Host/Origin 必须是本机面板；必须带自定义头（跨域表单无法设置，自定义头会触发预检而被浏览器拦截）
                    if not self._host_ok() or not self._origin_ok():
                        return self._error(403, "跨站请求被拒绝")
                    if self.headers.get("X-CyberStudio") != "1":
                        return self._error(403, "缺少 X-CyberStudio 请求头")
                    check_id(parts[2], "运行 ID")
                    with pool.get() as store:
                        try:
                            p = resolve_principal("platform", "dashboard", store=store)
                        except AuthenticationError:
                            return self._error(403, "本机未持有平台令牌，无法以平台身份取消")
                        c = Cyber(store=store, principal=p)
                        return self._json(c.cancel(parts[2]))
                return self._error(404, "未找到")
            except HttpError as e:
                return self._error(e.code, e.message, **e.extra)
            except KeyError as e:
                return self._error(404, str(e))
            except PermissionDenied as e:
                return self._error(403, str(e))
            except Exception as e:  # noqa: BLE001
                return self._internal_error(e)

        def _ext_static(self, rel: str):
            """内容扩展的静态文件：只给它声明过的那几个，别的一律 404。"""
            name, _, fn = rel.partition("/")
            p = panel(name)
            if fn not in p["files"] or not (Path(p["web"]) / fn).is_file():
                raise HttpError(404, "未找到")
            return self._static(Path(p["web"]) / fn)

        def _file(self, target: Path, ctype: str | None = None):
            """扩展的只读接口给出的文件、视频与图片产物：支持 Range（Safari 必需，Chrome 拖动进度条也需要）。"""
            if not target.is_file():
                raise HttpError(404, "未找到")
            size = target.stat().st_size
            start, end, code = 0, size - 1, 200
            rng = (self.headers.get("Range") or "").strip()
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", rng) if rng else None
            if m and (m.group(1) or m.group(2)):
                if m.group(1):
                    start = int(m.group(1))
                    end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
                else:
                    start, end = max(0, size - int(m.group(2))), size - 1
                if start > end or start >= size:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return None
                code = 206
            with open(target, "rb") as f:
                f.seek(start)
                body = f.read(end - start + 1)
            self.send_response(code)
            self.send_header("Content-Type", ctype or mimetypes.guess_type(target.name)[0] or "application/octet-stream")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Accept-Ranges", "bytes")
            if code == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
            return None

        def _static(self, target: Path):
            ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
                ctype += "; charset=utf-8"
            self._send(200, target.read_bytes(), ctype, cache="no-cache")

        def _api_get(self, route: str, q):
            seg = route.split("/") if route else []
            with pool.get() as store:
                api = Api(store, resolve_principal("viewer", "dashboard", store=store))
                c = api.c
                head = seg[0] if seg else ""
                if head == "overview":
                    return self._json(c.overview())
                if head == "runs" and len(seg) == 1:
                    return self._json(api.runs(q))
                if head == "runs" and len(seg) == 2:
                    return self._json(api.run(seg[1]))
                if head == "events":
                    return self._json(api.events(q))
                if head == "artifacts" and len(seg) >= 2:
                    aid = check_id(seg[1], "产物 ID")
                    if len(seg) == 2:
                        return self._json(api.artifact(aid))
                    if seg[2] == "json" and len(seg) == 3:
                        return self._json(api.artifact_json(aid))
                    if seg[2] == "file" and len(seg) == 3:
                        return self._file(*api.artifact_file(aid))
                    if seg[2] == "series" and len(seg) == 3:
                        return self._json(api.artifact_series(aid, q))
                    if seg[2] == "frame" and len(seg) == 4:
                        m = re.fullmatch(r"(\d{1,7})(\.png)?", seg[3])
                        if not m:
                            raise HttpError(400, "帧序号必须是非负整数")
                        return self._send(200, api.frame_png(aid, int(m.group(1))), "image/png",
                                          cache="max-age=3600")
                if head == "lineage" and len(seg) == 2:
                    return self._json(api.lineage(seg[1]))
                if head == "twins":
                    return self._json(api.twins())
                if head == "tasks" and len(seg) == 1:
                    return self._json({"tasks": c.tasks()})
                if head == "tasks" and len(seg) == 2:
                    return self._json(api.task(seg[1]))
                if head == "experiments" and len(seg) == 1:
                    return self._json(api.experiments())
                if head == "experiments" and len(seg) == 2:
                    return self._json(api.experiment(seg[1]))
                if head == "comparisons" and len(seg) == 1:
                    return self._json(api.comparisons())
                if head == "comparisons" and len(seg) == 2:
                    return self._json(api.comparison(seg[1]))
                if head == "memory":
                    return self._json({"memory": c.memory()})
                if head == "activity":
                    return self._json(c.activity())
                if head == "modules":
                    from .modules import summary
                    return self._json({"modules": c.modules(), "summary": summary()})
                if head == "algorithms":
                    return self._json({"algorithms": c.algorithms()})
                if head == "budget":
                    return self._json(api.budget())
                if head == "targets":
                    return self._json({"targets": c.targets()})
                if head == "pipelines":
                    return self._json(api.pipelines())
                if head == "latest-playback":
                    return self._json(api.latest_playback())
                if head == "summary" and len(seg) == 1:
                    return self._json(api.summary())
                if head == "evolution" and len(seg) == 1:
                    return self._json(api.evolution())
                if head == "lab" and len(seg) == 2:
                    return self._json(api.lab(seg[1]))
                if head == "ext" and len(seg) == 1:
                    return self._json({"ext": panels()})
                if head == "ext":
                    out = panel(seg[1])["get"](c, seg[2:])
                    return self._file(out) if isinstance(out, Path) else self._json(out)
                if head == "start" and len(seg) == 1:
                    return self._json(onboard.start_page(c))
                if head == "library" and len(seg) == 1:
                    return self._json({"kinds": c.library()})
                if head == "process" and len(seg) == 1:
                    return self._json({"segments": process.segments(store)})
                if head == "process" and len(seg) == 2:
                    try:
                        return self._json(process.segment(store, unquote(seg[1])))
                    except KeyError as e:
                        raise HttpError(404, e.args[0])
                if head == "research" and len(seg) == 1:
                    return self._json(api.research())
                if head == "pipeline-view" and len(seg) == 1:
                    return self._json(api.pipeline_view())
                if head == "docs" and len(seg) == 1:
                    return self._json(api.docs_index())
                if head == "docs" and len(seg) == 2:
                    return self._json(api.doc(seg[1]))
                if head == "blueprint":
                    return self._json({"sections": _blueprint_sections()})
                if head == "health":
                    return self._json({"ok": True, "home": str(store.home),
                                       "initialized_at": store.meta("initialized_at"),
                                       "dashboard": onboard.dashboard_in_use(store),
                                       "allow_cancel": bool(getattr(self.server, "allow_cancel", False))})
                raise HttpError(404, f"未知接口 /api/{route}")

    return Handler


LOOPBACK = ("127.0.0.1", "localhost", "::1")


def make_server(home=None, host: str = "127.0.0.1", port: int = 8765, allow_cancel: bool = False) -> ThreadingHTTPServer:
    pool = StorePool(home)
    with pool.get():                     # 先打开一次：实验库要迁移、或程序太旧时，启动就报错，而不是每个请求都失败
        pass
    srv = ThreadingHTTPServer((host, port), make_handler(pool))
    srv.daemon_threads = True
    # 默认只读：取消写操作需显式开启（本机任何进程——包括科研 CC——都能访问该端口）
    srv.allow_cancel = bool(allow_cancel)
    real_port = srv.server_address[1]
    if host in LOOPBACK:
        srv.allowed_hosts = {f"127.0.0.1:{real_port}", f"localhost:{real_port}", f"[::1]:{real_port}"}
        if real_port == 80:
            srv.allowed_hosts |= {"127.0.0.1", "localhost", "[::1]"}
    else:
        srv.allowed_hosts = None
    return srv


def serve(home=None, host: str = "127.0.0.1", port: int = 8765, allow_cancel: bool = False) -> None:
    try:
        srv = make_server(home, host, port, allow_cancel=allow_cancel)
    except OSError as e:
        if e.errno != errno.EADDRINUSE:
            raise
        raise ValueError(f"端口 {port} 已经被占用，换一个：cyber serve --port {port + 1}") from None
    url = f"http://{host}:{srv.server_address[1]}/"
    print(f"CyberStudio 研发控制中心：{url}  （只读 viewer 身份；Ctrl+C 退出）", flush=True)
    if host not in ("127.0.0.1", "localhost", "::1"):
        print("! 注意：已绑定非本机地址；面板只读，但请确认网络环境可信", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
