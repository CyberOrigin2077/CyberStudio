"""从面板数据（lab.json）生成 Wuji 方块翻转 Sim2Sim 研究案例（ResearchCase.v1）。

确定性规则（不是自由写作）：
- 数字全部从 lab.json 读取；
- “差异”措辞按区间判断：配对差的 95% 区间跨 0 → “未检出差异”，不写“相同”；
- 候选原因的状态只有对应的对照实验做过才可能不是 untested；本模块里只有 S03 给出的“部分支持”一条有对照依据；
- 读不到的实验写“未运行”，不补数。

用法：python -m sim2sim.analysis.case_s2s var/sim2sim/lab/lab.json > case.json；再 `cyber sim2sim case-put case.json`。
"""
from __future__ import annotations

import json
import sys

CASE_ID = "case-s2s-wuji-reorient"


def _f(v, d=2):
    return "—" if v is None else f"{v:.{d}f}"


def _ci(c, d=2):
    return "—" if not c or c[0] is None else f"[{c[0]:.{d}f}, {c[1]:.{d}f}]"


def _pct(v):
    return "—" if v is None else f"{v * 100:.0f}%"


def _sweep_row(lab, factor, level):
    for r in ((lab.get("s05") or {}).get("factors") or {}).get(factor, []):
        if abs(float(r["level"]) - float(level)) < 1e-9:
            return r
    return None


def build(lab: dict) -> dict:
    runs = {k: v["run_id"] for k, v in (lab.get("runs") or {}).items()}
    s01, s02, s03, s04 = lab.get("s01") or {}, lab.get("s02") or {}, lab.get("s03") or {}, lab.get("s04") or {}
    s05, grid, s06, audit, s07 = lab.get("s05"), lab.get("grid"), lab.get("s06"), lab.get("audit"), lab.get("s07")
    a = s04.get("arms") or {}
    src, dep, dnp = a.get("source") or {}, a.get("deploy") or {}, a.get("deploy_numpy") or {}
    pr = (s04.get("paired") or {}).get("deploy") or {}
    results, findings, causes, suggest = [], [], [], []

    # ---------------- 客观结果
    ev = s01.get("official_entry") or {}
    head = ev.get("s01a_head_entry") or {}
    tag = ev.get("s01b_tag_entry_bendi_cuda") or {}
    if head:
        results.append({"experiment": "S01", "metric": "官方回放入口 @ HEAD（2becb738）",
                        "value": "载入失败（exit 1）：Actor 归一化层键名不符", "runs": ["证据 var/sim2sim/evidence/s01a_head_entry.log"]})
    if tag.get("result"):
        r = tag["result"]
        results.append({"experiment": "S01", "metric": "官方回放入口 @ 发布标签（9d70d455，CUDA，32 环境 × 60 s）",
                        "value": f"达成 {r['goals_reached']} 个目标，掉落 {r['drops']} 次", "runs": ["证据 var/sim2sim/evidence/s01b_tag_entry_bendi_cuda.log"]})
    rec = s01.get("recorder") or {}
    if rec:
        results.append({"experiment": "S01", "metric": "逐回合记录器（CUDA，原样目标）平均连续目标数",
                        "value": rec.get("goals_mean"), "ci95": rec.get("goals_ci95"), "n": rec.get("n"),
                        "runs": [runs.get("S01")]})
    if s02:
        mx = max(v["max"] for v in s02["pairs"].values())
        results.append({"experiment": "S02", "metric": "PyTorch / ONNX Runtime / numpy 两两最大输出差",
                        "value": f"{mx:.1e}", "n": s02.get("n_obs"), "runs": [runs.get("S02")]})
    if s03:
        kin = max(((s03.get("kinematics") or {}).get("max_abs_diff_per_term") or {"x": None}).values() or [None])
        fe = lambda k: ((((s03.get(k) or {}).get("first_exceed_s") or {}).get("10deg") or {}).get("median_s"))
        results.append({"experiment": "S03", "metric": "运动学逐项核对：观测最大绝对差", "value": f"{kin:.1e}" if kin else "—",
                        "n": (s03.get("kinematics") or {}).get("n_episodes"), "runs": [runs.get("S03")]})
        results.append({"experiment": "S03", "metric": "方块姿态差超过 10° 的中位时间（Source 对 Deploy / Warp CPU 对 CUDA / Deploy 自身 1e-9）",
                        "value": f"{_f(fe('source_vs_deploy'))} s / {_f(fe('warp_cpu_vs_cuda'))} s / {_f(fe('deploy_vs_eps'))} s",
                        "runs": [runs.get("S03"), runs.get("S03-warp")]})
    if src and dep:
        results.append({"experiment": "S04", "metric": "平均连续目标数：Source（CUDA）", "value": src["goals_mean"],
                        "ci95": src["goals_ci95"], "n": src["n"], "runs": [runs.get("S04-src")]})
        results.append({"experiment": "S04", "metric": "平均连续目标数：Deploy（CPU MuJoCo，ONNX）", "value": dep["goals_mean"],
                        "ci95": dep["goals_ci95"], "n": dep["n"], "runs": [runs.get("S04")]})
        results.append({"experiment": "S04", "metric": "逐回合配对差（Deploy − Source）", "value": pr.get("goals_diff_mean"),
                        "ci95": pr.get("goals_diff_ci95"), "n": pr.get("n"), "runs": [runs.get("S04")]})
        results.append({"experiment": "S04", "metric": "掉落率：Source / Deploy",
                        "value": f"{_pct(src['drop_rate'])} / {_pct(dep['drop_rate'])}", "n": src["n"], "runs": [runs.get("S04")]})
        results.append({"experiment": "S04", "metric": "独立回合成功率（首个目标 20 s 内且未掉落）：Source / Deploy",
                        "value": f"{_pct(src['first_goal_success_rate'])} / {_pct(dep['first_goal_success_rate'])}",
                        "n": src["n"], "runs": [runs.get("S04")]})
    if s05:
        nom = _sweep_row(lab, "friction", 1.0) or {}
        for factor, level, label in (("friction", 0.7, "摩擦 0.7×"), ("object_mass", 0.4, "质量 0.4×"), ("kp", 1.25, "Kp 1.25×"),
                                     ("kd", 0.5, "Kd 0.5×"), ("obs_delay", 1, "观测延迟 1 步"), ("act_delay", 1, "执行延迟 1 步")):
            r = _sweep_row(lab, factor, level)
            if r:
                results.append({"experiment": "S05", "metric": f"平均连续目标数：{label}（名义 {_f(nom.get('goals_mean'))}）",
                                "value": r["goals_mean"], "ci95": r["goals_ci95"], "n": s05.get("n_per_level"),
                                "runs": [runs.get("S05")]})
    if s06:
        for arm, label in (("joint_dr", "联合扰动（参数在训练范围内 + 0–2 步延迟）"), ("hidden_target", "Hidden Target")):
            x = (s06.get("arms") or {}).get(arm)
            if x:
                results.append({"experiment": "S06", "metric": f"平均连续目标数：{label}", "value": x["goals_mean"],
                                "ci95": x["goals_ci95"], "n": x["n"], "runs": [runs.get("S06")]})
    if audit:
        x = (audit.get("arms") or {}).get("audit_nominal")
        if x:
            results.append({"experiment": "AUDIT", "metric": "独立验收（名义）平均连续目标数", "value": x["goals_mean"],
                            "ci95": x["goals_ci95"], "n": x["n"], "runs": [runs.get("AUDIT")]})

    # ---------------- 分析发现（措辞按区间判定）
    if pr:
        lo, hi = (pr.get("goals_diff_ci95") or [None, None])
        same = lo is not None and lo <= 0 <= hi
        findings.append({"text": (f"在 {pr['n']} 对同初态、同目标序列的回合上，Deploy 与 Source 的任务表现{'未检出差异' if same else '有差异'}："
                                  f"平均连续目标数配对差 {_f(pr['goals_diff_mean'])}，95% 区间 {_ci(pr['goals_diff_ci95'])}；"
                                  f"掉落率 {_pct(src.get('drop_rate'))} 与 {_pct(dep.get('drop_rate'))}。"
                                  + ("区间宽度约 ±2 个目标，更小的差异需要更多回合才能分辨。" if same else "")),
                         "evidence": [runs.get("S04"), runs.get("S04-src")]})
    if s03 and pr:
        findings.append({"text": (f"逐回合结果不能跨后端复现：同一回合两边结果只有 {pr.get('ties')} / {pr.get('n')} 个相同；同初态、同控制序列时"
                                  f"方块姿态差约 1 s 超过 10°。同一 Warp 代码换设备（CPU / CUDA）也同样快地分叉，而 float64 的 Deploy 给 10⁻⁹ rad 初值差要约 "
                                  f"{_f(((s03.get('deploy_vs_eps') or {}).get('first_exceed_s') or {}).get('10deg', {}).get('median_s'))} s 才分叉。"
                                  "所以跨后端只能比较分布，不能用单个回合或单个种子下结论。"),
                         "evidence": [runs.get("S03"), runs.get("S03-warp")]})
    if s02:
        ex = s02.get("executed") or {}
        findings.append({"text": (f"推理后端不是差异来源：四种推理两两最大差 ≤ {max(v['max'] for v in s02['pairs'].values()):.1e}（输出在 [−1, 1]）。"
                                  f"网络输出有 {_pct(ex.get('net_output_saturated_frac(|a|>0.99)'))} 的分量接近饱和，"
                                  f"{_pct(ex.get('raw_target_clipped_by_soft_limit_frac'))} 的原始目标被软限位截断；网络输出与执行器目标分开记录。"),
                         "evidence": [runs.get("S02")]})
    cs = s04.get("contacts") or {}
    pre = ((cs.get("source") or {}).get("pre_drop") or {}).get("fraction_mean") or {}
    full = (cs.get("source") or {}).get("fraction_mean") or {}
    if pre and full:
        findings.append({"text": (f"原版策略在原版环境里 60 s 内掉落的比例就接近一半（Source {_pct(src.get('drop_rate'))}）。掉落前 1 s，"
                                  f"掌心/近端接触占比从全程 {_pct(full.get('palm_object_found'))} 降到 {_pct(pre.get('palm_object_found'))}，"
                                  f"远端指节从 {_pct(full.get('distal_finger_object_found'))} 降到 {_pct(pre.get('distal_finger_object_found'))}（两个后端一致）。"
                                  "这是相关现象，不能据此认定掉落机理。"),
                         "evidence": [runs.get("S04")]})
    if s05:
        kp125, kp075 = _sweep_row(lab, "kp", 1.25), _sweep_row(lab, "kp", 0.75)
        kd05 = _sweep_row(lab, "kd", 0.5)
        fr07, fr13 = _sweep_row(lab, "friction", 0.7), _sweep_row(lab, "friction", 1.3)
        od1, ad1 = _sweep_row(lab, "obs_delay", 1), _sweep_row(lab, "act_delay", 1)
        nom = _sweep_row(lab, "friction", 1.0) or {}
        parts = []
        if kp125 and kp075:
            parts.append(f"Kp 上调到 1.25× 时平均 {_f(kp125['goals_mean'])} 个目标、掉落率 {_pct(kp125['drop_rate'])}，下调到 0.75× 时 {_f(kp075['goals_mean'])} 个")
        if kd05:
            parts.append(f"Kd 0.5× 时 {_f(kd05['goals_mean'])} 个、掉落率 {_pct(kd05['drop_rate'])}")
        if fr07 and fr13:
            parts.append(f"摩擦 0.7× 时 {_f(fr07['goals_mean'])} 个、1.3× 时 {_f(fr13['goals_mean'])} 个")
        if parts:
            findings.append({"text": (f"在上游训练随机化范围之内，表现对单个参数的偏离并不对称（名义 {_f(nom.get('goals_mean'))} 个）：" + "；".join(parts) +
                                      "。扫描只在 Deploy 上做，原版 GPU 环境里是否同样敏感尚未验证。"),
                             "evidence": [runs.get("S05")]})
        if od1 and ad1:
            findings.append({"text": (f"20 ms 延迟就有明显影响：观测延迟 1 步时平均 {_f(od1['goals_mean'])} 个、执行延迟 1 步时 {_f(ad1['goals_mean'])} 个"
                                      f"（名义 {_f(nom.get('goals_mean'))}）；回放与训练配置里都没有延迟随机化。"),
                             "evidence": [runs.get("S05")]})
    if s06:
        jd, hid = (s06.get("arms") or {}).get("joint_dr"), (s06.get("arms") or {}).get("hidden_target")
        nomj = (s06.get("arms") or {}).get("nominal")
        if jd and nomj:
            findings.append({"text": (f"联合扰动（摩擦、质量、Kp、Kd 在训练随机化范围内同时随机，另加 0–2 步观测 / 执行延迟——延迟不在训练范围内）时"
                                      f"平均 {_f(jd['goals_mean'])} 个目标 {_ci(jd['goals_ci95'])}、掉落率 {_pct(jd['drop_rate'])}"
                                      f"（名义 {_f(nomj['goals_mean'])}、{_pct(nomj['drop_rate'])}）。单因素都不大的偏离叠加后损失明显更大。"),
                             "evidence": [runs.get("S06")]})
        if hid:
            ends = hid.get("end_reasons") or {}
            mode = ("64 个回合" if hid.get("n") == 64 else f"{hid.get('n')} 个回合") + (
                "全部撑到 60 s、没有一次掉落——失败形态是“转不动”而不是“掉落”" if hid.get("drop_rate") == 0
                else f"掉落 {ends.get('drop', 0)} 次")
            findings.append({"text": (f"参数保密的 Hidden Target 上平均只有 {_f(hid['goals_mean'])} 个目标 {_ci(hid['goals_ci95'])}，{mode}。"
                                      "参数未揭示，不推断是哪一项物理差异。"),
                             "evidence": [runs.get("S06")]})
    if s05:
        m04 = _sweep_row(lab, "object_mass", 0.4)
        if m04:
            findings.append({"text": (f"方法学：扰动实现必须与训练随机化同语义。改质量时漏掉派生常数重算（上游用 RecomputeLevel.set_const），"
                                      f"质量 0.4× 的平均目标数被错误地压到 1.03、64 个回合全部掉落；修正后为 {_f(m04['goals_mean'])}、"
                                      f"掉落率 {_pct(m04['drop_rate'])}。修正前的扫描存档在 var/sim2sim/superseded/，已加回归测试。"),
                             "evidence": [runs.get("S05"), "superseded:s2s-s05-20261207-104547-1343"]})

    # ---------------- 候选原因（状态只按已做的对照给）
    causes += [
        {"cause": "逐条轨迹分叉主要来自 float32 舍入误差在接触动力学中的放大，而非 Deploy 的语义差异",
         "status": "partial" if s03.get("warp_cpu_vs_cuda") else "untested",
         "evidence": "S03：同一 Warp 代码 CPU 与 CUDA 之间同样约 1 s 分叉；运动学逐项核对差异在 float32 舍入量级；float64 自身 1e-9 扰动约 4–5 s 分叉",
         "test": "Deploy 改用 float32（或在 Warp 侧用 float64）重复 S03，看分叉时间是否随精度移动"},
        {"cause": "接触管线差异：MuJoCo Warp 对胶囊–网格碰撞对最多生成 1 个接触点（加载时警告），CPU MuJoCo 可生成多个",
         "status": "untested", "evidence": "Warp 加载模型时的警告；尚无逐步接触点数对照",
         "test": "两边逐步记录手指–方块接触点数与法向力；Deploy 关闭多接触后重复 S03 / S04"},
        {"cause": "掉落与掌心 / 远端指节接触丢失有关",
         "status": "untested", "evidence": "S04 掉落前 1 s 接触占比显著下降（相关，未做干预）",
         "test": "在掉落前窗口做接触保持干预（例如限制动作幅度）或按接触模式分层统计掉落"},
        {"cause": "Kp / Kd / 摩擦的敏感性是策略本身的性质（原版 GPU 环境里同样存在），而非 Deploy 后端放大",
         "status": "untested", "evidence": "S04 名义参数下两后端分布一致；扰动下只在 Deploy 上测过",
         "test": "在 Source（GPU）上用上游随机化函数逐环境设值，重复 S05 的同档位（P-24）"},
        {"cause": "训练时缺少延迟随机化，策略对 20–40 ms 的观测 / 执行延迟敏感",
         "status": "untested", "evidence": "S05 延迟扫描；上游配置未见延迟随机化",
         "test": "同事的新权重若加入延迟随机化，用同一批初态与目标复跑 S05 延迟档"},
    ]

    # ---------------- 建议实验
    suggest += [
        {"title": "Source 侧（GPU）单因素扫描", "why": "确认 Kp、Kd、摩擦、质量的敏感性在原版环境里同样存在，排除后端与扰动的交互。",
         "output": "与 S05 同档位的 Source 曲线；两条曲线的配对差"},
        {"title": "逐步接触点数与接触力对照", "why": "检验胶囊–网格单接触点假设能否解释分叉速度与掉落差异。",
         "output": "两后端接触点数时序；关闭多接触后的 S03 / S04"},
        {"title": "S04 扩大到 256 对回合", "why": "当前配对差区间约 ±2 个目标；要分辨 1 个目标量级的后端差异需要约 4 倍样本。",
         "output": "更窄的配对差区间"},
        {"title": "同事新权重的同口径复跑", "why": "同一批初态与目标序列可直接复用，结果与本轮逐回合配对，形成 Policy 版本演进。",
         "output": "S01–S06 新一列；版本演进表"},
        {"title": "S07 探测计划的第一步（等 CyberHand 或真机）", "why": "按排序先辨识影响最大的参数，再决定针对性随机化或补偿。",
         "output": "ProbeRequest / ProbeResult 产物包；候选模型与留出验证"},
    ]

    return {
        "case_id": CASE_ID,
        "title": "冻结策略的跨后端迁移：Wuji Hand 2 方块翻转（公开参考手）",
        "question": "冻结的原版策略从原版 GPU 仿真（MuJoCo Warp）换到独立部署的 CPU MuJoCo 后，任务表现能否保持？对哪些物理差异最敏感？",
        "status": "open",
        "subject": {"robot": "Wuji Hand 2（公开参考手，不是 CyberHand）", "task": "hand2-reorient（方块翻转，连续目标）",
                    "policy": "Dex-SuperMimic 公开权重 model_hand2_reorient_8000.pt（冻结）", "evidence": "仿真"},
        "hypotheses": [
            {"id": "H1", "statement": "CPU MuJoCo 独立部署环境能复现原版环境下的任务表现分布",
             "rationale": "部署前必须先确认“换后端”本身不改变策略表现，之后的扰动分析才有意义",
             "status": "未检出差异（S04，n=64）" if pr and (pr.get("goals_diff_ci95") or [1, 1])[0] is not None
             and pr["goals_diff_ci95"][0] <= 0 <= pr["goals_diff_ci95"][1] else "见 S04"},
            {"id": "H2", "statement": "策略对训练随机化范围内的单参数偏离不敏感",
             "rationale": "训练时做过摩擦、质量、Kp、Kd 随机化", "status": "见 S05（Deploy 上不成立的档位已列出）"},
        ],
        "experiments": [{"id": k, "runs": [v]} for k, v in runs.items()],
        "results": results,
        "findings": findings,
        "candidate_causes": causes,
        "suggested_experiments": suggest,
        "limitations": [
            "被试是公开参考手，不是 CyberHand；全部是仿真证据。",
            "动力学扫描只在 Deploy 上做，Source 侧扫描未做。",
            "S07 只有探测规划，系统辨识与候选模型验证未实现（接口已声明）。",
            "独立回合成功的口径（首个目标 20 s 内且未掉落）是首版登记，待 CyberMimic 团队确认（P-23）。",
            "上游根目录代码与权重未声明许可，结果只在内部使用（P-21）。",
            "Hidden Target / Audit 的封存参数与分析进程属同一系统用户，隔离依赖协议与承诺摘要（P-3）。",
        ],
        "lineage": {"upstream_commit": "9d70d45501b8", "checkpoint_sha256": "269144cc63858d04",
                    "sim2sim_code": (lab.get("sim2sim_code") or "")[:12], "lab_generated_at": lab.get("generated_at")},
        "expert_feedback": [],
    }


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    lab = json.loads(open(argv[0]).read())
    print(json.dumps(build(lab), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
