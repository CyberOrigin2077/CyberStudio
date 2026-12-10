#!/usr/bin/env bash
# Phase-1 baseline evaluation suite. Resumable: runs whose summary.json exists are skipped.
# Usage: scripts/run_eval_suite.sh [OUT_ROOT]
set -u
cd "$(dirname "$0")/.."
OUT=${1:-eval/phase1}
EVAL=.venv/bin/dex-supermimic-eval
RUN=logs/dex_supermimic/hand2-reorient/2026-12-04_19-01-10
OURS=$RUN/model_final.pt
OFFICIAL=logs/dex_supermimic/pretrained/model_hand2_reorient_8000.pt
MIDS=("$RUN/model_2000.pt" "$RUN/model_4000.pt" "$RUN/model_6000.pt")
SEEDS=(0 1 2)
mkdir -p "$OUT"
LOG="$OUT/suite.log"

run() {  # run NAME ARGS...
  local name=$1; shift
  if [[ -f "$OUT/$name/summary.json" ]]; then echo "skip $name" >>"$LOG"; return; fi
  echo "$(date +%T) start $name" >>"$LOG"
  if "$EVAL" --out-root "$OUT" --name "$name" "$@" >"$OUT/$name.stdout" 2>&1; then
    echo "$(date +%T) done  $name" >>"$LOG"; rm -f "$OUT/$name.stdout"
  else
    echo "$(date +%T) FAIL  $name (see $name.stdout)" >>"$LOG"
  fi
}

main_models=("ours:$OURS")
[[ -f "$OFFICIAL" ]] && main_models+=("official:$OFFICIAL") || echo "WARN official checkpoint missing" >>"$LOG"

# 1) Main models: nominal + train_dr, 3 seeds; strict threshold reference, seed 0.
for m in "${main_models[@]}"; do
  tag=${m%%:*}; ck=${m#*:}
  for s in "${SEEDS[@]}"; do
    run "${tag}__nominal__s$s"  --checkpoint "$ck" --condition nominal  --seed "$s"
    run "${tag}__train_dr__s$s" --checkpoint "$ck" --condition train_dr --seed "$s"
  done
  run "${tag}__nominal_thr0.1__s0"  --checkpoint "$ck" --condition nominal  --success-threshold 0.1 --seed 0
  run "${tag}__train_dr_thr0.1__s0" --checkpoint "$ck" --condition train_dr --success-threshold 0.1 --seed 0
done

# 2) One-factor sweeps on top of train_dr, seed 0.
declare -A SWEEP_VALUES=(
  [friction]="0.4 0.55 0.7 1.0 1.3 1.6"
  [mass]="0.4 1.0 1.6 2.0 2.5"
  [size]="0.75 0.85 1.0 1.15 1.25"
  [push]="0 0.15 0.25 0.35"
  [obs_noise]="1 2 4"
)
for m in "${main_models[@]}"; do
  tag=${m%%:*}; ck=${m#*:}
  for f in friction mass size push obs_noise; do
    for v in ${SWEEP_VALUES[$f]}; do
      run "${tag}__sweep-${f}-${v}__s0" --checkpoint "$ck" --condition sweep --sweep "$f" --value "$v" --seed 0
    done
  done
done

# 3) Learning curve: intermediate checkpoints, nominal + train_dr, 3 seeds.
for ck in "${MIDS[@]}"; do
  it=$(basename "$ck" .pt); it=${it#model_}
  for s in "${SEEDS[@]}"; do
    run "ours-it${it}__nominal__s$s"  --checkpoint "$ck" --condition nominal  --seed "$s"
    run "ours-it${it}__train_dr__s$s" --checkpoint "$ck" --condition train_dr --seed "$s"
  done
done

echo "$(date +%T) SUITE COMPLETE" >>"$LOG"
