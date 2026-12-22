"""F1 (phaseF_flap_routeA_plan.md): flap-opening segment of the cut demo (demo_cut_v1.npz) -> demo_flap_v1.npz.

Sim carton frame: origin at the carton BOTTOM centre (demo: top centre), x long side toward the left-hand end, z up,
person (camera) on +y. Phases and flap angles are read off the video (phaseF frames 13.2-23.5 s, 2026-12-09), not
measured: hand tracking does not see the flaps.
  approach  13.2-13.6  right hand leaves the knife at the -x end, both hands at the two ends
  lift      13.6-14.4  right fingers in the seam at -x lift the far major (ny); left hand at +x end
  flip      14.4-14.6  both majors flip open (near py falls toward the person, far ny back), minors come up ~vertical
  spread    14.6-20.5  fingertips inside the ends push the minors (and majors) further out
  release   20.5-21.0  hands leave; from 21.5 s the carton is tilted (next task, not included)
"""
import os

import numpy as np

SRC, DST = (os.path.expanduser("~/dexhand/demo/" + name) for name in ("demo_cut_v1.npz", "demo_flap_v1.npz"))
T0, T1 = 13.2, 21.0
PHASES = (("approach", 13.2), ("lift", 13.6), ("flip", 14.4), ("spread", 14.6), ("release", 20.5))
# video estimate, deg, order FLAP_NAMES (major_py, major_ny, minor_px, minor_nx)
FLAP_KEYS = ((13.2, (30, 30, 0, 0)), (14.4, (30, 60, 0, 0)), (14.6, (120, 120, 90, 90)), (20.5, (150, 150, 130, 130)), (21.0, (150, 150, 130, 130)))

d = np.load(SRC)
T = d["T"]; m = (T >= T0) & (T <= T1)
H = float(d["carton_size"][2])
shift = np.array([0.0, 0.0, H])
t = T[m] - T0
kt = np.array([k[0] for k in FLAP_KEYS]) - T0; ka = np.radians(np.array([k[1] for k in FLAP_KEYS], float))
flaps = np.stack([np.interp(t, kt, ka[:, j]) for j in range(4)], 1)
phase = np.zeros(len(t), int)
for i, (_, ts) in enumerate(PHASES): phase[t >= ts - T0] = i
np.savez(DST, T=t, R=d["R"][m] + shift, L=d["L"][m] + shift, phase=phase, phase_names=np.array([p[0] for p in PHASES]),
         flap_angles=flaps, carton_size=d["carton_size"], t_offset=T0,
         notes=np.array("sim carton frame (bottom centre origin, x to left-hand end, person on +y); flap angles = video estimate"))
print(f"{DST}: {len(t)} frames, {t[-1]:.2f} s")
for i, (n, ts) in enumerate(PHASES):
    k = phase == i
    print(f"  {n:8s} {ts:5.1f}-  frames {k.sum():3d}  R index z {np.ptp(d['R'][m][k,8,2])*100:4.1f} cm range, L index z {np.ptp(d['L'][m][k,8,2])*100:4.1f}")
for s in "RL":
    p = d[s][m] + shift
    print(f"  {s} tips xyz min {np.round(p[:, [4,8,12]].reshape(-1,3).min(0)*100,1)} max {np.round(p[:, [4,8,12]].reshape(-1,3).max(0)*100,1)} cm")
