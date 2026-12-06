#!/usr/bin/env bash
# E0 (16k-iteration run) evaluation, same protocol as phase 1. Resumable.
set -u; cd "$(dirname "$0")/.."
OUT=eval/phase1; EVAL=.venv/bin/dex-supermimic-eval; LOG=$OUT/e0.log
RUN=logs/dex_supermimic/hand2-reorient/2026-12-05_19-30-37
run() { local name=$1; shift; [[ -f "$OUT/$name/summary.json" ]] && return
  echo "$(date +%T) start $name" >>"$LOG"
  if "$EVAL" --out-root "$OUT" --name "$name" "$@" >"$OUT/$name.stdout" 2>&1; then rm -f "$OUT/$name.stdout"; echo "$(date +%T) done $name" >>"$LOG"; else echo "$(date +%T) FAIL $name" >>"$LOG"; fi; }
for it in 16000 12000 8000; do ck=$RUN/model_$it.pt
  for s in 0 1 2; do run "e0-it${it}__nominal__s$s" --checkpoint $ck --condition nominal --seed $s
                     run "e0-it${it}__train_dr__s$s" --checkpoint $ck --condition train_dr --seed $s; done; done
ck=$RUN/model_16000.pt
for v in 0.4 0.55 0.7 1.0 1.3 1.6; do run "e0__sweep-friction-${v}__s0" --checkpoint $ck --condition sweep --sweep friction --value $v; done
for v in 0.4 1.0 1.6 2.0 2.5; do run "e0__sweep-mass-${v}__s0" --checkpoint $ck --condition sweep --sweep mass --value $v; done
for v in 0.75 0.85 1.0 1.15 1.25; do run "e0__sweep-size-${v}__s0" --checkpoint $ck --condition sweep --sweep size --value $v; done
echo "$(date +%T) E0 COMPLETE" >>"$LOG"
