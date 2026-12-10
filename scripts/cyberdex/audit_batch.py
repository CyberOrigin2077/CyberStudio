"""phaseC C3: the audit of audit_track.py, batched: every case (sensitivity + audit behaviours) gets its own block of M
envs in ONE env, one episode from the reference start (play cfg). Same cases as audit_track.py (+ PHASED cases), one
episode for all cases instead of one per case. Env: TASK, M (envs per case, default 64), PHASED=1, NOSENS=1."""
import os
import torch
import dex_supermimic.tasks.unbox  # noqa
import dex_supermimic.tasks.track  # noqa
from mjlab.tasks.registry import load_env_cfg
from mjlab.envs import ManagerBasedRlEnv

TASK = os.environ.get("TASK", "Dex-Track-Conn"); M = int(os.environ.get("M", 64))
# action layout from a 1-env probe
probe_cfg = load_env_cfg(TASK, play=True); probe_cfg.scene.num_envs = 1
probe = ManagerBasedRlEnv(probe_cfg, device="cuda:0"); A = probe.action_manager.total_action_dim
am = probe.action_manager; sl = {}; o = 0
for name in am.active_terms:
    d = am.get_term(name).action_dim; sl[name] = slice(o, o + d); o += d


def _ids(term):
    t = am.get_term(term); E = probe.scene[t.cfg.entity_name]
    ids = list(range(len(E.joint_names))) if isinstance(t._target_ids, slice) else t._target_ids.tolist()
    return [E.joint_names[i] for i in ids]


def jidx(term, jname): return sl[term].start + _ids(term).index(jname)
def fing(term, i): return [sl[term].start + j for j, n in enumerate(_ids(term)) if f"finger{i}_" in n]


has_tool = probe._tr["tool"] is not None
# (the probe stays: the case helpers read its action layout)


def vec(pairs):
    v = torch.zeros(A)
    for idx, val in pairs:
        v[idx] = val
    return v


def one(term, jn, val): return vec([(jidx(term, jn), val)])
def grp(term, val): return vec([(i, val) for i in range(sl[term].start, sl[term].stop)])


# case = (name, kind, value, k0): const -> residual vector from step k0 on; noise -> uniform noise of amplitude value
cases = [("A reference", "const", torch.zeros(A), 0)]
if not os.environ.get("NOSENS"):
    for g in sl:
        for e in (0.05, 0.1, 0.2, 0.5, 1.0):
            for sgn in (1, -1):
                cases.append((f"SENS {g} {sgn * e:+.2f}", "const", grp(g, sgn * e), 0))
if has_tool:
    lf = "left_fingers"
    cases += [("B press: left wrist down", "const", one("left_wrist", "wrist_tz", -1.0), 0),
              ("C lift knife: right wrist up 1.0", "const", one("right_wrist", "wrist_tz", 1.0), 0),
              ("D lift knife 0.5", "const", one("right_wrist", "wrist_tz", 0.5), 0),
              ("E knife toward left hand (+x)", "const", one("right_wrist", "wrist_tx", 1.0), 0),
              ("F left fingers +1 (all)", "const", grp(lf, 1.0), 0), ("G left fingers -1 (all)", "const", grp(lf, -1.0), 0),
              ("H left wrist drift -0.5", "const", grp("left_wrist", -0.5), 0),
              ("K release little finger (+1)", "const", vec([(i, 1.0) for i in fing(lf, 5)]), 0),
              ("L release little finger (-1)", "const", vec([(i, -1.0) for i in fing(lf, 5)]), 0),
              ("M release thumb (+1)", "const", vec([(i, 1.0) for i in fing(lf, 1)]), 0),
              ("N release thumb (-1)", "const", vec([(i, -1.0) for i in fing(lf, 1)]), 0)]
else:
    cases += [("B right wrist down", "const", one("right_wrist", "wrist_tz", -1.0), 0),
              ("C left wrist down", "const", one("left_wrist", "wrist_tz", -1.0), 0),
              ("D right wrist up", "const", one("right_wrist", "wrist_tz", 1.0), 0),
              ("E both wrists +y", "const", one("right_wrist", "wrist_ty", 1.0) + one("left_wrist", "wrist_ty", 1.0), 0),
              ("F right fingers +1", "const", grp("right_fingers", 1.0), 0), ("G right fingers -1", "const", grp("right_fingers", -1.0), 0),
              ("H left fingers +1", "const", grp("left_fingers", 1.0), 0), ("K left fingers -1", "const", grp("left_fingers", -1.0), 0)]
cases += [("I jitter +-0.5", "noise", 0.5, 0), ("J random +-1", "noise", 1.0, 0)]
if os.environ.get("PHASED"):  # residuals switched on part-way through a multi-phase reference (phaseC C3)
    up = one("right_wrist", "wrist_tz", 1.0) + one("left_wrist", "wrist_tz", 1.0)
    cases += [("P cut, then right hand off (wrist up from 760)", "const", one("right_wrist", "wrist_tz", 1.0), 760),
              ("Q cut, then both hands off (from 760)", "const", up, 760),
              ("R stop half-way through the flaps (both up from 1700)", "const", up, 1700),
              ("S push the carton: left wrist +y from 1200", "const", one("left_wrist", "wrist_ty", 1.0), 1200),
              ("T push the carton: right wrist +x from 1200", "const", one("right_wrist", "wrist_tx", 1.0), 1200),
              ("U knife kept: right fingers +1 from 800", "const", grp("right_fingers", 1.0), 800)]
C = len(cases); N = C * M
print(f"{TASK}: {C} cases x {M} envs = {N} envs", flush=True)
probe.close(); del probe

cfg = load_env_cfg(TASK, play=True); cfg.scene.num_envs = N; cfg.auto_reset = False
env = ManagerBasedRlEnv(cfg, device="cuda:0"); dev = env.device
torch.manual_seed(0)
V = torch.stack([c[2] if c[1] == "const" else torch.zeros(A) for c in cases]).to(dev).repeat_interleave(M, 0)
K0 = torch.tensor([c[3] for c in cases], device=dev).repeat_interleave(M)
NA = torch.tensor([float(c[2]) if c[1] == "noise" else 0.0 for c in cases], device=dev).repeat_interleave(M).unsqueeze(1)
case_id = torch.arange(C, device=dev).repeat_interleave(M)

env.reset(); tmgr = env.termination_manager; tnames = list(tmgr.active_terms)
ret = torch.zeros(N, device=dev); alive = torch.ones(N, dtype=torch.bool, device=dev); succ = torch.zeros_like(alive)
causes = torch.full((N,), -1, dtype=torch.long, device=dev)
for step in range(int(env.max_episode_length) + 1):
    a = V * (step >= K0).float().unsqueeze(1) + NA * (torch.rand(N, A, device=dev) * 2 - 1)
    _, r, te, tr, _ = env.step(a)
    ret += torch.where(alive, r, 0.0); d = (te | tr) & alive
    for j, name in enumerate(tnames):
        h = tmgr.get_term(name).bool() & d & (causes < 0)
        causes[h] = j
    succ |= d & tmgr.get_term("success").bool(); alive &= ~(te | tr)
    if not alive.any():
        break
    if (te | tr).any():  # finished envs keep stepping after a reset, not counted
        env.reset(env_ids=(te | tr).nonzero().flatten())
    if step % 500 == 0:
        print(f"step {step}, alive {int(alive.sum())}", flush=True)
ref = None
for i, (name, *_) in enumerate(cases):
    m = case_id == i; R = float(ret[m].mean()); S = float(succ[m].float().mean())
    cs = {tnames[j]: int(((causes == j) & m).sum()) for j in range(len(tnames)) if ((causes == j) & m).any()}
    if i == 0:
        ref = R
    flag = "" if i == 0 or R < ref else "  <-- NOT below reference"
    print(f"{'SENS' if name.startswith('SENS') else 'AUDIT'} {name}: return {R:.1f} success {S:.2f} ends {cs}{flag}", flush=True)
