"""Route A U0: raw D3 recording (replay_d2.py REF=) -> generic reference (phaseR_routeA_plan.md section 4) + check figure.
usage: python make_ref.py raw.npz out.npz video.mp4 fig.png"""
import sys, json, numpy as np, imageio
import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
raw, out, vid, fig = sys.argv[1:5]
R = dict(np.load(raw))
K = len(R["t"])
ref = dict(
    t=R["t"], q_left=R["lt"], q_right=R["rt"], qs_left=R["lq"], qs_right=R["rq"], obj_internal=R["tape"].astype(np.float32),
    wrist_l=R["lpalm"], wrist_r=R["rpalm"],
    tips_l=R["ltips_w"], tips_r=R["rtips_w"],
    contact_l=R["lcont"], contact_r=R["rcont"],
    obj_pose=np.concatenate([R["carton"], R["cquat"]], 1),
    obj_state=R["cut"][:, None],
    tool_pts=R["tool_w"],
    meta=json.dumps(dict(object="carton_tape", obj_state=["cut_fraction"], tool="knife", tool_hand="right",
                         tool_pts=["knife_tip", "knife_mid"], frame="env (world minus env origin); wrist = palm_link pose [pos, quat wxyz]",
                         contact="finger link touches object geom (CPU mj_forward, env 0)", source="replay_d2.py D3, 1 N")))
np.savez(out, **ref)
print("saved", out, {k: v.shape for k, v in ref.items() if hasattr(v, "shape")})
cl = R["lcont"].astype(int); cr = R["rcont"].astype(int)
print("left contact fraction per finger (thumb..little):", cl.mean(0).round(2), "| right:", cr.mean(0).round(2))
# figure: contact timeline + cut + 4 video frames with flags
names = ["thumb", "index", "middle", "ring", "little"]
rd = imageio.get_reader(vid); frames = [f for f in rd]
picks = [int(K * x) for x in (0.3, 0.5, 0.7, 0.95)]
f = plt.figure(figsize=(16, 8))
ax = f.add_axes([0.05, 0.55, 0.9, 0.4])
for i in range(5):
    ax.fill_between(R["t"], i + 0.1, i + 0.1 + 0.8 * cl[:, i], step="mid", color="C0")
    ax.fill_between(R["t"], 5.5 + i + 0.1, 5.5 + i + 0.1 + 0.8 * cr[:, i], step="mid", color="C1")
ax.plot(R["t"], R["cut"] * 10.4, "k", lw=1.5, label="cut fraction (x10.4)")
ax.set_yticks([i + 0.5 for i in range(5)] + [5.5 + i + 0.5 for i in range(5)])
ax.set_yticklabels(["L " + n for n in names] + ["R " + n for n in names])
for p in picks: ax.axvline(R["t"][p], color="r", ls="--")
ax.set_xlabel("t (s)"); ax.legend(loc="upper left"); ax.set_title("reference contact flags (blue: left on carton, orange: right on carton) and cut fraction")
for j, p in enumerate(picks):
    a2 = f.add_axes([0.02 + j * 0.245, 0.02, 0.235, 0.45]); fi = min(int(R["fi"][p]), len(frames) - 1)
    a2.imshow(frames[fi]); a2.axis("off")
    a2.set_title(f"t {R['t'][p]:.1f}s  L {''.join('X' if c else '.' for c in cl[p])}  cut {R['cut'][p]:.2f}", fontsize=10)
f.savefig(fig, dpi=80); print("fig", fig)
