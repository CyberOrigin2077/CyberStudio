#!/usr/bin/env bash
# M1 final (v6a) robustness sweeps: train_dr base, one factor pinned. Resumable.
set -u; cd "$(dirname "$0")/../.."
OUT=eval/lunchbox_m1_sweeps; LOG=$OUT/sweeps.log; mkdir -p $OUT
C=logs/rsl_rl/wuji2_lunchbox_lift/2026-12-07_02-37-25/model_3999.pt
run() { local name=$1; shift; [[ -f "$OUT/$name/summary.json" ]] && return
  echo "$(date +%T) start $name" >>"$LOG"
  if .venv/bin/python scripts/lunchbox/eval_lift.py --checkpoint $C --variant=-v6a --condition train_dr --num-envs 1024 --out-root $OUT --name "$name" "$@" >"$OUT/$name.stdout" 2>&1; then rm -f "$OUT/$name.stdout"; echo "$(date +%T) done $name" >>"$LOG"; else echo "$(date +%T) FAIL $name" >>"$LOG"; fi; }
for v in 0.3 0.4 0.5 0.7 0.9 1.1 1.3; do run "v6a__friction-${v}" --set box_friction=${v}; done
for v in 0.06 0.10 0.15 0.20 0.25 0.30 0.40; do run "v6a__mass-${v}" --set box_mass=${v}; done
for v in 0.75 0.85 1.0 1.15 1.25; do run "v6a__size-${v}" --set box_size=${v}; done
echo "$(date +%T) SWEEPS COMPLETE" >>"$LOG"
