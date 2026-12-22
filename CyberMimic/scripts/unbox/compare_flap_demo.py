"""Side by side: sim top view (left) vs demo hand skeleton + sim fingertips in the carton frame (right).
Usage: python compare_flap_demo.py LOG.npz SIM.mp4 OUT.mp4 (LOG/SIM from demo_flap.py LOG= OUT=)."""
import os, sys, numpy as np, imageio, matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
from matplotlib import font_manager
font_manager.fontManager.addfont("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"); plt.rcParams["font.family"] = "Noto Sans CJK JP"
D = np.load(os.path.expanduser("~/dexhand/demo/demo_flap_v1.npz")); TD = D["T"]; FD = np.degrees(D["flap_angles"])
Lg = np.load(sys.argv[1]); vid = imageio.get_reader(sys.argv[2]); fps = vid.get_meta_data()["fps"]
BONES = [(0,1),(1,2),(2,3),(3,4),(0,5),(5,6),(6,7),(7,8),(0,9),(9,10),(10,11),(11,12),(0,13),(13,14),(14,15),(15,16),(0,17),(17,18),(18,19),(19,20),(5,9),(9,13),(13,17)]
sx, sy, sz = D["carton_size"] * 100
w = imageio.get_writer(sys.argv[3], fps=fps, macro_block_size=1)
names = ["近侧大翼片", "远侧大翼片", "左端小翼片", "右端小翼片"]
for i, fr in enumerate(vid):
    if i >= len(Lg["td"]): break
    td = Lg["td"][i]; k = int(np.clip(np.searchsorted(TD, td), 0, len(TD) - 1))
    fig = plt.figure(figsize=(9.6, 7.2), dpi=100); ax = [fig.add_subplot(2, 1, 1), fig.add_subplot(2, 1, 2)]
    for a, (u, v, lab) in zip(ax, [(0, 1, "俯视（上=远侧，下=人这侧）"), (0, 2, "正视（从人这侧看）")]):
        lo = [-sx/2, -sy/2, 0]; hi = [sx/2, sy/2, sz]
        a.add_patch(plt.Rectangle((lo[u], lo[v]), hi[u]-lo[u], hi[v]-lo[v], fill=False, color="saddlebrown", lw=2))
        for key, col in (("R", "tab:blue"), ("L", "tab:green")):
            P = D[key][k] * 100
            for b0, b1 in BONES: a.plot(P[[b0, b1], u], P[[b0, b1], v], color=col, lw=1.8, alpha=.8)
        for key, col in (("tips_r", "red"), ("tips_l", "orange")):
            T5 = Lg[key][i]; a.scatter(T5[:, u], T5[:, v], c=col, s=40, zorder=5, edgecolors="k")
        a.set_xlim(-28, 28); a.set_ylim((-14, 14) if v == 1 else (0, 30)); a.set_aspect("equal"); a.set_title(lab, fontsize=11); a.grid(alpha=.3)
        if v == 1: a.invert_yaxis()
    fd = FD[k]; fs = Lg["fl"][i]
    fig.suptitle(f"仿真 {Lg['T'][i]:.1f} s ｜ 示范 {td:.2f} s    线 = 示范的手（蓝右手 / 绿左手），点 = 仿真指尖（红右手 / 橙左手）\n" +
                 "   ".join(f"{n} 示范 {fd[j]:.0f}° / 仿真 {fs[j]:.0f}°" for j, n in enumerate(names)), fontsize=10)
    fig.tight_layout(rect=(0, 0, 1, 0.92))
    fig.canvas.draw(); img = np.asarray(fig.canvas.buffer_rgba())[..., :3]; plt.close(fig)
    h = min(img.shape[0], fr.shape[0]); w.append_data(np.concatenate([fr[:h], img[:h]], 1))
w.close(); print("ok", i)
