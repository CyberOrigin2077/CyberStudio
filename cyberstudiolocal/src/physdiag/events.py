"""事件规格的执行：分组 → 逐帧的接触（与受力）→ 谓词 → 事件、顺序、禁止的行为、最早的失败事件。

规格（JSON）长这样，字段都可选，只写要查的：

    {"groups": {"left_index": {"body_prefix": ["L_P1"]}, "trigger": {"geom_prefix": ["trigger_contact"]},
                "armrest_l": {"region": {"body": "chair0", "lo": [-.3, .15, .5], "hi": [.3, .3, .75]}}},
     "events": [{"id": "left_lift", "when": {"all": [{"contact": ["left_hand", "igniter"]}, {"lifted": ["igniter", 15]}]},
                 "min_frames": 5, "window": "左手取枪并调整抓姿"}],
     "order": ["left_lift", "clearance", "index_on_slider"],
     "forbidden": [{"id": "guard_only", "when": {...}, "min_frames": 5, "after": "left_lift", "why": "只碰护圈、没碰扳机"}],
     "report_pairs": [["left_hand", "igniter"]]}

谓词：contact [A,B]（可加 min_force 牛，需要受力）、no_contact、near [A,B,毫米]、lifted [物体,毫米]、moving [物体,毫米每秒]、
displaced [物体,毫米]（水平方向离起点多远）、site_near [标记点,标记点,毫米]、
joint_above [关节,值]、count [A,B,最少几个 A 的几何]、tactile [L|R,阈值]（示范里人手的触觉，证据是 human，不是机器人的）、
all / any / not。三值：算不了的（例如运动学参考上要受力）是 None，最后报“未知”，不当成真也不当成假。
"""
from __future__ import annotations

from dataclasses import dataclass

import mujoco as mj
import numpy as np

from .trace import Trace

NEAR_PAIRS_MAX = 2000           # near 一次最多算多少对几何的距离：大的组用接触，不用距离


@dataclass
class Frame:
    pairs: dict            # (组 A, 组 B) → 最大的法向力（牛）；没有受力时是 nan
    counts: dict           # (组 A, 组 B) → 接触到的 A 的几何个数
    bodies: dict           # (组 A, 组 B) → {(A 侧的物体名, B 侧的物体名)}：解释是哪两块东西碰上了


def _name(m, obj, i) -> str:
    return mj.mj_id2name(m, obj, i) or ""


def resolve(m: mj.MjModel, groups: dict) -> tuple[dict[str, set[int]], dict[str, dict]]:
    """分组 → 几何编号的集合；按接触点位置定义的区域另外返回。名字对不上任何几何的组报错，不当成空组。"""
    bodies = [_name(m, mj.mjtObj.mjOBJ_BODY, b) for b in range(m.nbody)]
    geoms = [_name(m, mj.mjtObj.mjOBJ_GEOM, g) for g in range(m.ngeom)]
    children = {b: [c for c in range(m.nbody) if m.body_parentid[c] == b and c != b] for b in range(m.nbody)}

    def subtree(b):
        out, todo = set(), [b]
        while todo:
            x = todo.pop()
            out.add(x)
            todo += children[x]
        return out

    def select(sel: dict) -> set[int]:
        want_b: set[int] = set()
        for n in sel.get("bodies", []):
            want_b |= {i for i, x in enumerate(bodies) if x == n}
        for p in sel.get("body_prefix", []):
            want_b |= {i for i, x in enumerate(bodies) if x.startswith(p)}
        for n in sel.get("subtree", []):
            for i, x in enumerate(bodies):
                if x == n:
                    want_b |= subtree(i)
        out = {g for g in range(m.ngeom) if m.geom_bodyid[g] in want_b}
        out |= {g for g, x in enumerate(geoms) if x in sel.get("geoms", [])}
        out |= {g for g, x in enumerate(geoms) if any(x.startswith(p) for p in sel.get("geom_prefix", [])) and x}
        for sub in sel.get("any", []):
            out |= select(sub)
        for sub in sel.get("except", []):
            out -= select(sub)
        if sel.get("collide_only", True):
            out = {g for g in out if m.geom_contype[g] or m.geom_conaffinity[g]}
        return out

    sets, regions = {}, {}
    for name, sel in groups.items():
        if "region" in sel:
            r = sel["region"]
            bid = bodies.index(r["body"]) if r["body"] in bodies else -1
            if bid < 0:
                raise ValueError(f"分组 {name}：场景里没有物体 {r['body']}")
            regions[name] = {"body": bid, "lo": np.array(r["lo"], float), "hi": np.array(r["hi"], float),
                             "geoms": {g for g in range(m.ngeom) if m.geom_bodyid[g] in subtree(bid)}}
            sets[name] = regions[name]["geoms"]
            continue
        s = select(sel)
        if not s:
            raise ValueError(f"分组 {name} 对不上场景里的任何几何：{sel}")
        sets[name] = s
    return sets, regions


def frames(tr: Trace, sets: dict, regions: dict, *, stride: int = 1) -> list[Frame]:
    """逐帧的接触。回放有速度与控制量时，在记录的状态上算接触力（近似）；运动学参考只有几何接触，力是 nan。"""
    m, d = tr.model, mj.MjData(tr.model)
    member: dict[int, list[str]] = {}
    for gname, s in sets.items():
        if gname in regions:
            continue
        for g in s:
            member.setdefault(g, []).append(gname)
    region_geoms = {g: [n for n, r in regions.items() if g in r["geoms"]] for r in regions.values() for g in r["geoms"]}
    out, f6 = [], np.zeros(6)
    for i in range(0, len(tr.qpos), stride):
        d.qpos[:] = tr.qpos[i]
        if tr.dynamic:
            d.qvel[:] = tr.qvel[i]
            d.ctrl[:] = tr.ctrl[i]
        else:
            d.qvel[:] = 0
        mj.mj_forward(m, d)
        pairs: dict = {}
        hits: dict = {}
        who: dict = {}
        for k in range(d.ncon):
            c = d.contact[k]
            g1, g2 = int(c.geom1), int(c.geom2)
            if tr.dynamic:
                mj.mj_contactForce(m, d, k, f6)
                force = abs(float(f6[0]))
            else:
                force = float("nan")
            n1, n2 = list(member.get(g1, [])), list(member.get(g2, []))
            for gg, names in ((g1, n1), (g2, n2)):
                for rn in region_geoms.get(gg, []):
                    r = regions[rn]
                    R = d.xmat[r["body"]].reshape(3, 3)
                    local = R.T @ (np.array(c.pos) - d.xpos[r["body"]])
                    if np.all(local >= r["lo"]) and np.all(local <= r["hi"]):
                        names.append(rn)
            b1, b2 = _name(m, mj.mjtObj.mjOBJ_BODY, int(m.geom_bodyid[g1])), _name(m, mj.mjtObj.mjOBJ_BODY, int(m.geom_bodyid[g2]))
            for a in n1:
                for b in n2:
                    for key, ga, bb in (((a, b), g1, (b1, b2)), ((b, a), g2, (b2, b1))):
                        prev = pairs.get(key)
                        pairs[key] = force if prev is None or np.isnan(prev) else max(prev, force)
                        hits.setdefault(key, set()).add(ga)
                        who.setdefault(key, set()).add(bb)
        out.append(Frame(pairs, {k: len(v) for k, v in hits.items()}, who))
    return out


class Evaluator:
    def __init__(self, tr: Trace, spec: dict, *, stride: int = 1):
        self.tr, self.spec, self.stride = tr, spec, stride
        self.sets, self.regions = resolve(tr.model, spec.get("groups", {}))
        self.frames = frames(tr, self.sets, self.regions, stride=stride)
        self.idx = list(range(0, len(tr.qpos), stride))
        self._d = mj.MjData(tr.model)
        self._body_pos = {}
        self._near_cache = {}

    # ------------------------------------------------------------------ 物体的位置
    def body_pos(self, body: str) -> np.ndarray:
        if body not in self._body_pos:
            m, d = self.tr.model, self._d
            bid = mj.mj_name2id(m, mj.mjtObj.mjOBJ_BODY, body)
            if bid < 0:
                raise ValueError(f"场景里没有物体 {body}")
            pos = []
            for i in self.idx:
                d.qpos[:] = self.tr.qpos[i]
                mj.mj_kinematics(m, d)
                pos.append(d.xpos[bid].copy())
            self._body_pos[body] = np.array(pos)
        return self._body_pos[body]

    def site_pos(self, site: str) -> np.ndarray:
        key = ("site", site)
        if key not in self._body_pos:
            m, d = self.tr.model, self._d
            sid = mj.mj_name2id(m, mj.mjtObj.mjOBJ_SITE, site)
            if sid < 0:
                raise ValueError(f"场景里没有标记点 {site}")
            pos = []
            for i in self.idx:
                d.qpos[:] = self.tr.qpos[i]
                mj.mj_kinematics(m, d)
                pos.append(d.site_xpos[sid].copy())
            self._body_pos[key] = np.array(pos)
        return self._body_pos[key]

    def _near(self, a: str, b: str, k: int) -> float:
        key = (a, b, k)
        if key not in self._near_cache:
            m, d = self.tr.model, self._d
            pairs = [(x, y) for x in self.sets[a] for y in self.sets[b]]
            if len(pairs) > NEAR_PAIRS_MAX:
                raise ValueError(f"near {a}/{b}：要算 {len(pairs)} 对几何的距离，太多了；大的组用 contact")
            d.qpos[:] = self.tr.qpos[self.idx[k]]
            mj.mj_forward(m, d)
            ft = np.zeros(6)
            self._near_cache[key] = min(mj.mj_geomDistance(m, d, x, y, 0.2, ft) for x, y in pairs) * 1000
        return self._near_cache[key]

    # ------------------------------------------------------------------ 谓词：True / False / None（算不了）
    def holds(self, p: dict, k: int):
        v = self._holds(p, k)
        return None if v is None else bool(v)          # numpy 的布尔不是 True：一律换成 Python 的，计数才对

    def _holds(self, p: dict, k: int):
        fr = self.frames[k]
        if "all" in p:
            vals = [self.holds(x, k) for x in p["all"]]
            return False if False in vals else None if None in vals else True
        if "any" in p:
            vals = [self.holds(x, k) for x in p["any"]]
            return True if True in vals else None if None in vals else False
        if "not" in p:
            v = self.holds(p["not"], k)
            return None if v is None else not v
        if "contact" in p:
            a, b = p["contact"]
            f = fr.pairs.get((a, b))
            if f is None:
                return False
            if p.get("min_force") is None:
                return True
            return None if np.isnan(f) else f >= p["min_force"]
        if "no_contact" in p:
            a, b = p["no_contact"]
            return (a, b) not in fr.pairs
        if "count" in p:
            a, b, n = p["count"]
            return fr.counts.get((a, b), 0) >= n
        if "near" in p:
            a, b, mm = p["near"]
            return self._near(a, b, k) <= mm
        if "lifted" in p:
            body, mm = p["lifted"]
            z = self.body_pos(body)[:, 2]
            base = z[0] if p.get("from", "start") == "start" else float(p["from"])
            return (z[k] - base) * 1000 >= mm
        if "moving" in p:
            body, mm_s = p["moving"]
            pos, t = self.body_pos(body), self.tr.t[self.idx]
            j = max(k - 1, 0) if k else 1
            dt = abs(t[k] - t[j]) or 1e-9
            return np.linalg.norm(pos[k] - pos[j]) / dt * 1000 >= mm_s
        if "site_near" in p:
            a, b, mm = p["site_near"]
            pa, pb = self.site_pos(a), self.site_pos(b)
            return float(np.linalg.norm(pa[k] - pb[k])) * 1000 <= mm
        if "displaced" in p:
            body, mm = p["displaced"]
            pos = self.body_pos(body)
            return float(np.linalg.norm(pos[k, :2] - pos[0, :2])) * 1000 >= mm
        if "joint_above" in p:
            name, v = p["joint_above"]
            if self.tr.meta.get("source_kind", self.tr.kind) == "kinematic_reference":
                return None                       # 运动学参考（以及由它改出来的负例）里没有这个关节的真实值
            jid = mj.mj_name2id(self.tr.model, mj.mjtObj.mjOBJ_JOINT, name)
            if jid < 0:
                return None
            return float(self.tr.qpos[self.idx[k], self.tr.model.jnt_qposadr[jid]]) > v
        if "tactile" in p:
            hand, thr = p["tactile"]
            sig = self.tr.ref.get("tactile_signal")
            if sig is None:
                return None
            h = 0 if hand.upper().startswith("L") else 1
            valid = self.tr.ref["tactile_valid"][self.idx[k], h]
            vals = sig[self.idx[k], h][valid]
            return bool(vals.size and vals.max() >= thr)
        raise ValueError(f"不认识的谓词：{sorted(p)}")

    # ------------------------------------------------------------------ 事件
    def _spans(self, w) -> list[tuple[int, int]]:
        if isinstance(w, list):
            return [self._span(x) for x in w]
        return [self._span(w)]

    def _span(self, w: str | None) -> tuple[int, int]:
        if not w:
            return 0, len(self.idx) - 1
        win = next((x for x in self.tr.windows if x["name"] == w), None)
        if win is None:
            raise ValueError(f"没有这个阶段窗口：{w}（有：{'、'.join(x['name'] for x in self.tr.windows)}）")
        return win["first"] // self.stride, win["last"] // self.stride

    def first(self, pred: dict, *, min_frames: int = 1, window=None, after: int | None = None):
        """持续 min_frames 帧成立的第一帧；没有成立过：('missing' 或 'unknown', None)。window 可以是几个窗口的列表。"""
        unknown = False
        for lo, hi in self._spans(window):
            if after is not None:
                lo = max(lo, after)
            run = 0
            for k in range(lo, hi + 1):
                v = self.holds(pred, k)
                if v is None:
                    unknown = True
                    run = 0
                elif v:
                    run += 1
                    if run >= min_frames:
                        return "occurred", k - min_frames + 1
                else:
                    run = 0
        return ("unknown" if unknown else "missing"), None

    def frames_where(self, pred: dict, window=None, after: int | None = None) -> tuple[int, int, int]:
        """（成立的帧数, 算不了的帧数, 一共几帧）。"""
        vals = []
        for lo, hi in self._spans(window):
            lo = max(lo, after) if after is not None else lo
            vals += [self.holds(pred, k) for k in range(lo, hi + 1)]
        return sum(v is True for v in vals), sum(v is None for v in vals), len(vals)

    def who(self, pred: dict, k: int) -> list[str]:
        """这一帧里，谓词提到的接触是哪两块东西：给人看“是脚碰到椅子腿，还是大腿顶着椅面”。"""
        out = []
        def walk(p):
            for key in ("all", "any"):
                for x in p.get(key, []):
                    walk(x)
            if "not" in p:
                walk(p["not"])
            if "contact" in p:
                a, b = p["contact"]
                out.extend(f"{x}–{y}" for x, y in sorted(self.frames[k].bodies.get((a, b), set()))[:6])
        walk(pred)
        return out

    def at(self, k: int | None) -> dict:
        if k is None:
            return {}
        i = self.idx[k]
        out = {"frame": int(i), "t": round(float(self.tr.t[i]), 3), "window": self.tr.window_of(i)}
        if self.tr.frames is not None:
            out["source_frame"] = int(self.tr.frames[i])
        return out


def run(tr: Trace, spec: dict, *, stride: int = 1) -> dict:
    ev = Evaluator(tr, spec, stride=stride)
    events, when = [], {}
    for e in spec.get("events", []):
        if e.get("after") and when.get(e["after"]) is None:
            when[e["id"]] = None
            events.append({"id": e["id"], "status": "not_checked", "why": e.get("why", ""),
                           "note": f"它要在 {e['after']} 之后才查，而 {e['after']} 没有发生或未知"})
            continue
        after = when.get(e.get("after"))
        status, k = ev.first(e["when"], min_frames=int(e.get("min_frames", 1)), window=e.get("window"), after=after)
        when[e["id"]] = k
        row = {"id": e["id"], "status": status, "why": e.get("why", "")} | ev.at(k)
        if status == "unknown":
            row["note"] = "要的信息输入里没有（例如运动学参考没有受力）：不当成发生，也不当成没发生"
        events.append(row)
    order_violations = []
    seq = spec.get("order", [])
    for a, b in zip(seq, seq[1:]):
        ka, kb = when.get(a), when.get(b)
        if ka is not None and kb is not None and kb < ka:
            order_violations.append({"expected": f"{a} → {b}", "got": f"{b} 在第 {ev.idx[kb]} 帧，早于 {a}（第 {ev.idx[ka]} 帧）"}
                                    | {"at": ev.at(kb)})
    forbidden = []
    for f in spec.get("forbidden", []):
        after = when.get(f.get("after")) if f.get("after") else None
        if f.get("after") and after is None:
            forbidden.append({"id": f["id"], "status": "not_checked", "why": f.get("why", ""),
                              "note": f"它要在 {f['after']} 之后才查，而 {f['after']} 没有发生或未知"})
            continue
        status, k = ev.first(f["when"], min_frames=int(f.get("min_frames", 1)), window=f.get("window"), after=after)
        n_true, n_unknown, n = ev.frames_where(f["when"], f.get("window"), after)
        row = {"id": f["id"], "status": {"occurred": "violated", "missing": "clear", "unknown": "unknown"}[status],
               "why": f.get("why", ""), "frames_true": n_true, "frames_unknown": n_unknown, "frames": n} | ev.at(k)
        if k is not None:
            row["touching"] = ev.who(f["when"], k)
        forbidden.append(row)
    pairs = []
    for a, b in spec.get("report_pairs", []):
        for w in [None, *[x["name"] for x in tr.windows]] if tr.windows and tr.windows[0]["name"] != "whole" else [None]:
            n_true, _, n = ev.frames_where({"contact": [a, b]}, w)
            pairs.append({"pair": f"{a}–{b}", "window": w or "全程", "contact_fraction": round(n_true / max(n, 1), 3)})
    structure = []
    m = tr.model
    jnames = [mj.mj_id2name(m, mj.mjtObj.mjOBJ_JOINT, j) or "" for j in range(m.njnt)]
    anames = [mj.mj_id2name(m, mj.mjtObj.mjOBJ_ACTUATOR, a) or "" for a in range(m.nu)]
    for c in spec.get("structure", []):
        if "joint_exists" in c:
            hit = [j for j in jnames if c["joint_exists"] in j]
            structure.append({"id": c["id"], "ok": bool(hit), "found": hit[:4], "why": c.get("why", "")})
        elif "actuator_absent" in c:
            hit = [a for a in anames if c["actuator_absent"] in a]
            structure.append({"id": c["id"], "ok": not hit, "found": hit[:4], "why": c.get("why", "")})
    human = []
    for h in spec.get("human_evidence", []):
        status, k = ev.first(h["when"], min_frames=int(h.get("min_frames", 1)), window=h.get("window"))
        human.append({"id": h["id"], "status": status, "why": h.get("why", ""), "evidence": "human"} | ev.at(k))
    candidates = []
    for f in forbidden:
        if f["status"] == "violated":
            candidates.append({"type": "forbidden", "id": f["id"], "why": f["why"]} | {k: f[k] for k in ("frame", "t", "window", "source_frame") if k in f})
    for o in order_violations:
        candidates.append({"type": "order", "id": o["expected"], "why": o["got"]} | o["at"])
    for e, spec_e in zip(events, spec.get("events", [])):
        if e["status"] == "missing" and spec_e.get("required", True):
            lo, hi = ev._spans(spec_e.get("window"))[-1]
            candidates.append({"type": "missing", "id": e["id"], "why": f"{e['id']} 没有发生"} | ev.at(hi))
    candidates.sort(key=lambda c: c.get("frame", 10 ** 9))
    for c in structure:
        if not c["ok"]:
            candidates.insert(0, {"type": "structure", "id": c["id"], "why": c["why"], "frame": 0})
    return {"events": events, "order": {"expected": seq, "ok": not order_violations, "violations": order_violations},
            "forbidden": forbidden, "contacts": pairs, "earliest_failure": candidates[0] if candidates else None,
            "failure_candidates": candidates[:8], "groups": {k: len(v) for k, v in ev.sets.items()},
            "human_evidence": human, "structure": structure, "not_checked": spec.get("not_checked", []),
            "unknown": tr.unknown + ([] if tr.dynamic else ["接触力：运动学参考里没有，凡要 min_force 的条件都报未知"])}
