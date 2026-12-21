#!/usr/bin/env python3
"""RS-1（Wuji，S2S）的回归：导出、部署侧评测，与冻结基线逐字节、逐回合比对。

    .venv/bin/python scripts/rs1_regress.py                       # 跑一遍
    .venv/bin/python scripts/rs1_regress.py --repeat 3 --platform --record docs/regression/<名字>.json

要在有上游环境（third_party/dex_supermimic/checkout 及其 .venv）、公开权重与基线产物包的机器上跑，只用 CPU；
缺任何一样都报错退出，不当作通过。固定执行环境下零容差；执行环境与参考环境（tests/regression/rs1_env.json）不同而结果
不一致时，要按数值等价标准 E0–E4 判定（scripts/rs1_equiv.py，docs/M1_DESIGN.md 的 M1-10），这里不作结论。

退出码：0 通过；1 不一致；2 缺环境、权重或产物包；4 执行环境变了且结果不一致，不作结论。
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
BASELINE = "wuji-reorient-v1"
BASELINE_FILE = REPO / "src" / "sim2sim" / "baselines" / f"{BASELINE}.json"
ENV_FILE = REPO / "tests" / "regression" / "rs1_env.json"
WEIGHTS = "model_hand2_reorient_8000.pt"
WORKERS = 8

PROBE = r"""
import hashlib, json, platform, sys
v = {"python": platform.python_version(), "system": platform.system(), "release": platform.release(),
     "machine": platform.machine()}
for m in ("numpy", "scipy", "onnxruntime", "onnx", "torch", "mujoco"):
    try:
        v[m] = __import__(m).__version__
    except Exception as e:
        v[m] = "缺失"
print(json.dumps(v))
"""


class Missing(Exception):
    pass


def sha256(p: Path) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def last_json(text: str) -> dict:
    """子命令把结果打在最后一行 JSON 上，前面可能有进度输出。"""
    for line in reversed(text.strip().splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line)
            except ValueError:
                continue
    raise RuntimeError("没有找到结果 JSON：\n" + "\n".join(text.strip().splitlines()[-8:]))


class RS1:
    def __init__(self, data_root: Path, bundles: Path, out: Path):
        self.root, self.bundles, self.out = data_root, bundles, out
        self.checkout = data_root / "third_party" / "dex_supermimic" / "checkout"
        self.python = self.checkout / ".venv" / "bin" / "python"
        self.weights = data_root / "third_party" / "dex_supermimic" / "weights" / WEIGHTS
        self.doc = json.loads(BASELINE_FILE.read_text())
        # 产物包只写进 out：实验命令不认 SIM2SIM_RUNS_DIR（那是适配器用的），每条都要给 --out，否则会写进数据根目录
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("CYBER_", "SIM2SIM_"))} | {
            "PYTHONPATH": str(REPO / "src"), "SIM2SIM_ROOT": str(data_root), "SIM2SIM_RUNS_DIR": str(out),
            "OMP_NUM_THREADS": "1"}
        missing = [n for n, p in (("上游检出", self.checkout / "uv.lock"), ("上游环境的解释器", self.python),
                                  ("公开权重", self.weights),
                                  ("基线的模型包", bundles / self.doc["model"]["bundle"] / "manifest.json"),
                                  ("基线的策略导出包", bundles / self.doc["policy"]["export_bundle"] / "manifest.json"))
                   if not p.exists()]
        if missing:
            raise Missing("缺 " + "、".join(missing) + f"（数据根目录 {data_root}，产物包目录 {bundles}）")

    def sh(self, *args, timeout=1800) -> str:
        r = subprocess.run([str(a) for a in args], env=self.env, capture_output=True, text=True, timeout=timeout)
        if r.returncode not in (0, 3):                # baseline-verify 用 3 表示不一致，由结果判断
            raise RuntimeError(f"命令失败（退出码 {r.returncode}）：{' '.join(map(str, args))}\n" + r.stderr[-3000:])
        return r.stdout

    def s2s(self, *args) -> dict:
        return last_json(self.sh(self.python, "-m", "sim2sim.experiments", *args))

    def fingerprint(self) -> dict:
        v = json.loads(self.sh(self.python, "-c", PROBE).strip())
        v["upstream_commit"] = subprocess.run(["git", "-C", str(self.checkout), "rev-parse", "HEAD"],
                                              capture_output=True, text=True).stdout.strip()
        v["uv_lock_sha256"] = sha256(self.checkout / "uv.lock")
        v["checkpoint_sha256"] = sha256(self.weights)
        v["os_version"] = platform.mac_ver()[0] or platform.version()
        v["cpu"] = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True,
                                  text=True).stdout.strip() if sys.platform == "darwin" else platform.processor()
        v["threads"] = {"OMP_NUM_THREADS": 1, "onnxruntime": 1}
        return v

    def once(self, i: int) -> dict:
        n = self.doc["protocol"]["n_episodes"]
        t0 = time.time()
        ex = self.s2s("onnx", "--out", self.out / f"export{i}")
        t1 = time.time()
        dep = self.s2s("deploy", "--out", self.out / "deploy", "--source", self.bundles / self.doc["model"]["bundle"], "--onnx-bundle", ex["bundle"],
                       "--baseline", BASELINE, "--workers", WORKERS)
        t2 = time.time()
        ver = self.s2s("baseline-verify", "--out", self.out / "verify", "--id", BASELINE, "--runs", self.bundles, "--workers", WORKERS)
        summ = json.loads((Path(ver["bundle"]) / "summary.json").read_text())
        row = {"export": {"onnx_sha256": ex["onnx_sha256"], "ok": ex["onnx_sha256"] == self.doc["policy"]["onnx_sha256"],
                          "seconds": round(t1 - t0, 1)},
               "deploy": {"identical": dep["vs_baseline"]["trajectory_identical"], "n": n,
                          "ok": dep["vs_baseline"]["trajectory_identical"] == n, "seconds": round(t2 - t1, 1),
                          "bundle": Path(dep["bundle"]).name},
               "verify": {"identical": ver["identical"], "n": ver["n"], "results_sha256": summ["results_sha256"],
                          "ok": bool(ver["ok"]) and summ["results_sha256"] == self.doc["reference"]["results_sha256"],
                          "problems": ver["input_problems"], "seconds": round(time.time() - t2, 1)}}
        row["ok"] = all(row[k]["ok"] for k in ("export", "deploy", "verify"))
        return row

    def via_platform(self) -> dict:
        """经平台的登记、运行器与正式评测跑一遍：临时的实验库与 vault，不碰正式实验库。"""
        n = self.doc["protocol"]["n_episodes"]
        with tempfile.TemporaryDirectory(prefix="rs1-platform-") as td:
            home, runs = Path(td) / "var", self.out / "platform"
            runs.mkdir(parents=True, exist_ok=True)
            for rid in (self.doc["model"]["bundle"], self.doc["policy"]["export_bundle"]):
                if not (runs / rid).exists():
                    (runs / rid).symlink_to(self.bundles / rid, target_is_directory=True)
            env = self.env | {"CYBER_VAULT": str(Path(td) / "vault"), "SIM2SIM_RUNS_DIR": str(runs)}

            def cy(*args):
                r = subprocess.run([sys.executable, "-m", "cyberstudio.cli", "--home", str(home), *map(str, args)],
                                   env=env, capture_output=True, text=True, timeout=3600)
                if r.returncode != 0:
                    raise RuntimeError(f"cyber {' '.join(map(str, args))} 失败（{r.returncode}）：{r.stderr[-3000:]}")
                return r.stdout
            t0 = time.time()
            cy("--as", "platform", "init")
            cy("--as", "platform", "--json", "provider", "setup", "sim2sim", "--opt", f"upstream={self.checkout}",
               "--opt", f"content={self.bundles}")
            out = json.loads(cy("--as", "platform", "--json", "sim2sim", "export-eval", self.weights))
            res = out.get("result") or {}
            rid = out.get("run_id")
            arts = json.loads(cy("--as", "platform", "--json", "artifacts", rid)) if rid else []
            onnx = next((a["summary"].get("onnx_sha256") for a in arts if (a.get("summary") or {}).get("onnx_sha256")), None)
            vb = next((a["summary"]["vs_baseline"] for a in arts if (a.get("summary") or {}).get("vs_baseline")), {}) or {}
            row = {"run": rid, "status": res.get("status"), "failure": res.get("failure"), "onnx_sha256": onnx,
                   "identical": vb.get("trajectory_identical"), "n": n, "seconds": round(time.time() - t0, 1)}
            row["ok"] = (res.get("status") == "succeeded" and onnx == self.doc["policy"]["onnx_sha256"]
                         and vb.get("trajectory_identical") == n)
            return row


def diff_env(cur: dict) -> dict:
    if not ENV_FILE.exists():
        return {"": ["（没有参考环境）", ""]}
    ref = json.loads(ENV_FILE.read_text())["fingerprint"]
    return {k: [ref.get(k), cur.get(k)] for k in sorted(set(ref) | set(cur)) if ref.get(k) != cur.get(k)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="RS-1（Wuji）的回归：导出、评测与冻结基线逐字节、逐回合比对")
    ap.add_argument("--data-root", type=Path, default=None, help="含 third_party/dex_supermimic 的数据根目录（默认按 SIM2SIM_ROOT、CYBER_ROOT、仓库根目录）")
    ap.add_argument("--bundles", type=Path, default=None, help="产物包目录，只读（默认 <数据根目录>/var/sim2sim/runs）")
    ap.add_argument("--out", type=Path, default=None, help="新产物包写到这里（默认临时目录，跑完删除）")
    ap.add_argument("--repeat", type=int, default=1, help="完整重复几遍")
    ap.add_argument("--platform", action="store_true", help="另外经平台的登记、运行器与正式评测跑一遍（用临时的实验库）")
    ap.add_argument("--record", type=Path, default=None, help="把结果写成机器可读的记录")
    ap.add_argument("--write-env", action="store_true", help="全部一致时，把现在的执行环境写成参考环境")
    a = ap.parse_args(argv)

    sys.path.insert(0, str(REPO / "src"))
    from sim2sim import paths
    root = (a.data_root or paths.root()).expanduser().resolve()
    bundles = (a.bundles or root / "var" / "sim2sim" / "runs").expanduser().resolve()
    tmp = None if a.out else tempfile.mkdtemp(prefix="rs1-")
    out = (a.out or Path(tmp)).expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)
    try:
        rs = RS1(root, bundles, out)
    except (Missing, OSError) as e:
        print(f"✗ 不能跑 RS-1：{e}", file=sys.stderr)
        return 2
    try:
        cur = rs.fingerprint()
        diff = diff_env(cur)
        rows = []
        for i in range(max(1, a.repeat)):
            r = rs.once(i)
            rows.append(r)
            print(f"第 {i + 1} 遍：导出 {'一致' if r['export']['ok'] else '不一致'}（{r['export']['onnx_sha256'][:8]}…）；"
                  f"评测 {r['deploy']['identical']}/{r['deploy']['n']} 回合一致；核验 {r['verify']['identical']}/{r['verify']['n']}，"
                  f"总摘要 {r['verify']['results_sha256'][:8]}…（{sum(r[k]['seconds'] for k in ('export', 'deploy', 'verify')):.0f} 秒）", flush=True)
        plat = rs.via_platform() if a.platform else None
        if plat:
            print(f"经平台：{plat['status']}，导出 {str(plat['onnx_sha256'])[:8]}…，{plat['identical']}/{plat['n']} 回合一致（{plat['seconds']} 秒）")
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)

    ok = all(r["ok"] for r in rows) and (plat is None or plat["ok"])
    if ok:
        verdict, code = "pass", 0
    elif diff:
        verdict, code = "inconclusive", 4
    else:
        verdict, code = "fail", 1
    commit = subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    dirty = bool(subprocess.run(["git", "-C", str(REPO), "status", "--porcelain", "--untracked-files=no"],
                                capture_output=True, text=True).stdout.strip())
    rec = {"stack": "RS-1", "baseline": BASELINE, "verdict": verdict, "date": dt.date.today().isoformat(),
           "commit": commit + ("（有未提交的改动）" if dirty else ""),
           "reference": {"onnx_sha256": rs.doc["policy"]["onnx_sha256"], "results_sha256": rs.doc["reference"]["results_sha256"],
                         "n_episodes": rs.doc["protocol"]["n_episodes"]},
           "environment": cur, "environment_diff": diff, "runs": rows, "via_platform": plat,
           "evidence": "sim", "command": "scripts/rs1_regress.py " + " ".join(sys.argv[1:] if argv is None else argv)}
    if a.write_env:
        if not ok:
            print("✗ 没有全部一致，不写参考环境", file=sys.stderr)
        else:
            ENV_FILE.parent.mkdir(parents=True, exist_ok=True)
            ENV_FILE.write_text(json.dumps(
                {"baseline_id": BASELINE, "recorded_at": dt.date.today().isoformat(),
                 "note": f"RS-1 的参考执行环境：在它上面完整重复 {len(rows)} 遍，导出、64 回合评测与结果总摘要都和冻结基线逐字节一致。"
                         "基线冻结时（2026-12-07）没有记录环境，这一份是事后补记的",
                 "fingerprint": cur}, ensure_ascii=False, indent=2) + "\n")
    if a.record:
        a.record.parent.mkdir(parents=True, exist_ok=True)
        a.record.write_text(json.dumps(rec, ensure_ascii=False, indent=2) + "\n")
    changed = "；".join(f"{k} {x}→{y}" for k, (x, y) in diff.items()) if diff else ""
    print({"pass": "✓ 通过", "fail": "✗ 不一致：固定执行环境下的回归失败",
           "inconclusive": "△ 执行环境变了且结果不一致：要按 E0–E4 判定（scripts/rs1_equiv.py judge；只在本机模拟校准过），这里不作结论"}[verdict]
          + (f"；执行环境与参考环境不同：{changed}" if changed and ENV_FILE.exists() else ""))
    return code


if __name__ == "__main__":
    sys.exit(main())
