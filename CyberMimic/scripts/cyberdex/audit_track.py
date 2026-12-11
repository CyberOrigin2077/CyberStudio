"""Route A U3: reward sensitivity and audit behaviours on the generic task (play cfg, reference start, 64 envs, one
episode each). Behaviours are residual action patterns (the base action always follows the reference):
  SENS: constant residual +-e on all components of one group
  AUDIT: press (left wrist down), lift knife (right wrist up: shallow, no cut), knife toward the left hand, left
  fingers open / squeeze, left wrist drift (the old exploit), jitter (random +-0.5 every step), all-random.
  Tasks without a tool (flaps): wrists down / up / sideways, fingers +-1 per hand, jitter, random."""
import os
import torch
import dex_supermimic.tasks.unbox  # noqa
import dex_supermimic.tasks.track  # noqa
from mjlab.tasks.registry import load_env_cfg
from mjlab.envs import ManagerBasedRlEnv
from dex_supermimic.tasks.track import track_mdp as tm

TASK = os.environ.get("TASK", "Dex-Track-Cut"); N = 64
cfg = load_env_cfg(TASK, play=True); cfg.scene.num_envs = N; cfg.auto_reset = False
env = ManagerBasedRlEnv(cfg, device="cuda:0"); dev = env.device; A = env.action_manager.total_action_dim
am = env.action_manager; sl = {}; o = 0
for name in am.active_terms:
    d = am.get_term(name).action_dim; sl[name] = slice(o, o + d); o += d
jw = {h: env.scene[h].joint_names for h in ("left", "right")}
def jidx(term, jname):
    t = am.get_term(term); names = [env.scene[t.cfg.entity_name].joint_names[i] for i in (range(len(jw[t.cfg.entity_name])) if isinstance(t._target_ids, slice) else t._target_ids.tolist())]
    return sl[term].start + names.index(jname)
torch.manual_seed(0)

def episode(fn):
    env.reset(); rm = env.reward_manager; tmgr = env.termination_manager
    ret = torch.zeros(N, device=dev); alive = torch.ones(N, dtype=torch.bool, device=dev); succ = torch.zeros_like(alive)
    S = {t: 0.0 for t in rm.active_terms}; cause = {}
    for step in range(int(env.max_episode_length) + 1):
        _, r, te, tr, _ = env.step(fn(step))
        for i, t in enumerate(rm.active_terms): S[t] += float((rm._step_reward[alive, i] * env.step_dt).sum()) / N
        ret += torch.where(alive, r, 0.0); d = (te | tr) & alive
        for name in tmgr.active_terms:
            h = tmgr.get_term(name).bool() & d
            if h.any(): cause[name] = cause.get(name, 0) + int(h.sum()); d = d & ~h
        succ |= (te | tr) & alive & tmgr.get_term("success").bool(); alive &= ~(te | tr)
        if not alive.any(): break
        if (te | tr).any(): env.reset(env_ids=(te | tr).nonzero().flatten())
    return float(ret.mean()), float(succ.float().mean()), cause, S

def const(v):
    return lambda step: v.expand(N, -1)

base = episode(const(torch.zeros(1, A, device=dev)))
print(f"SENS zero residual: return {base[0]:.1f}, success {base[1]:.2f}", flush=True)
if not os.environ.get("NOSENS"):
    for g in sl:
        row = []
        for e in (0.05, 0.1, 0.2, 0.5, 1.0):
            for sgn in (1, -1):
                v = torch.zeros(1, A, device=dev); v[0, sl[g]] = sgn * e; r, s, _, _ = episode(const(v)); row.append(f"{sgn*e:+.2f}:{r:.0f}/{s:.2f}")
        print(f"SENS {g}: " + "  ".join(row), flush=True)

def one(term, jn, val):
    v = torch.zeros(1, A, device=dev); v[0, jidx(term, jn)] = val; return v
lf = sl.get("left_fingers", slice(0, 0))
def fing(i):  # action indices of left finger i's joints
    t = am.get_term("left_fingers"); jn = env.scene["left"].joint_names
    ids = list(range(len(jn))) if isinstance(t._target_ids, slice) else t._target_ids.tolist()
    return [lf.start + j for j, q in enumerate(ids) if f"finger{i}_" in jn[q] or f"J{i}" == jn[q]]
audits = {} if env._tr["tool"] is None else {
    "A reference": const(torch.zeros(1, A, device=dev)),
    "B press: left wrist down 1.5 cm": const(one("left_wrist", "wrist_tz", -1.0)),
    "C lift knife: right wrist up 3 mm": const(one("right_wrist", "wrist_tz", 1.0)),
    "D lift knife 1.5 mm": const(one("right_wrist", "wrist_tz", 0.5)),
    "E knife toward left hand (+x 3 mm)": const(one("right_wrist", "wrist_tx", 1.0)),
    "F left fingers +1 (all)": const(torch.zeros(1, A, device=dev).index_fill_(1, torch.arange(lf.start, lf.stop, device=dev), 1.0)),
    "G left fingers -1 (all)": const(torch.zeros(1, A, device=dev).index_fill_(1, torch.arange(lf.start, lf.stop, device=dev), -1.0)),
    "H left wrist drift -0.5 (old exploit)": const(torch.zeros(1, A, device=dev).index_fill_(1, torch.arange(sl["left_wrist"].start, sl["left_wrist"].stop, device=dev), -0.5)),
    "K release little finger (+1)": const(torch.zeros(1, A, device=dev).index_fill_(1, torch.tensor(fing(5), device=dev), 1.0)),
    "L release little finger (-1)": const(torch.zeros(1, A, device=dev).index_fill_(1, torch.tensor(fing(5), device=dev), -1.0)),
    "M release thumb (+1)": const(torch.zeros(1, A, device=dev).index_fill_(1, torch.tensor(fing(1), device=dev), 1.0)),
    "N release thumb (-1)": const(torch.zeros(1, A, device=dev).index_fill_(1, torch.tensor(fing(1), device=dev), -1.0)),
    "I jitter +-0.5": lambda step: (torch.rand(N, A, device=dev) * 2 - 1) * 0.5,
    "J random +-1": lambda step: torch.rand(N, A, device=dev) * 2 - 1,
}
if env._tr["tool"] is None:  # no-tool tasks (phaseF flaps): both hands residual
    def grp(term, val): return torch.zeros(1, A, device=dev).index_fill_(1, torch.arange(sl[term].start, sl[term].stop, device=dev), val)
    audits = {
        "A reference": const(torch.zeros(1, A, device=dev)),
        "B right wrist down 5 mm": const(one("right_wrist", "wrist_tz", -1.0)),
        "C left wrist down 5 mm": const(one("left_wrist", "wrist_tz", -1.0)),
        "D right wrist up 5 mm": const(one("right_wrist", "wrist_tz", 1.0)),
        "E both wrists +y 5 mm": const(one("right_wrist", "wrist_ty", 1.0) + one("left_wrist", "wrist_ty", 1.0)),
        "F right fingers +1": const(grp("right_fingers", 1.0)),
        "G right fingers -1": const(grp("right_fingers", -1.0)),
        "H left fingers +1": const(grp("left_fingers", 1.0)),
        "K left fingers -1": const(grp("left_fingers", -1.0)),
        "I jitter +-0.5": lambda step: (torch.rand(N, A, device=dev) * 2 - 1) * 0.5,
        "J random +-1": lambda step: torch.rand(N, A, device=dev) * 2 - 1,
    }
if os.environ.get("PHASED"):  # phaseC C3 (2026-12-10): residuals switched on part-way through a multi-phase reference
    def after(k0, v):
        return lambda step: v.expand(N, -1) * float(step >= k0)
    up = one("right_wrist", "wrist_tz", 1.0) + one("left_wrist", "wrist_tz", 1.0)
    audits.update({
        "P cut, then right hand off (wrist up, from step 760)": after(760, one("right_wrist", "wrist_tz", 1.0)),
        "Q cut, then both hands off (from 760)": after(760, up),
        "R stop half-way through the flaps (both up from 1500)": after(1500, up),
        "S push the carton: left wrist +y from 1000": after(1000, one("left_wrist", "wrist_ty", 1.0)),
        "T push the carton: right wrist +x from 1000": after(1000, one("right_wrist", "wrist_tx", 1.0)),
        "U knife kept: right fingers +1 from 800": after(800, torch.zeros(1, A, device=dev).index_fill_(1, torch.arange(sl["right_fingers"].start, sl["right_fingers"].stop, device=dev), 1.0)),
    })
for name, fn in audits.items():
    r, s, c, S = episode(fn)
    print(f"AUDIT {name}: return {r:.1f} success {s:.2f} ends {c} | " + ", ".join(f"{k} {v:.1f}" for k, v in S.items() if abs(v) > 0.05), flush=True)
