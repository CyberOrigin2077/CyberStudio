#!/bin/bash
# K2c audit (2026-12-09): scripted behaviours on Dex-Cut-Cyberdex2-K2c (play cfg, F = 2 N, 22 s)
cd ~/Dex-Supermimic
run() { name=$1; shift
  out=$(env "$@" TASK=Dex-Cut-Cyberdex2-K2c FORCE=2 EP=22 CUDA_VISIBLE_DEVICES=${GPU:-4} MUJOCO_GL=egl OUT=/tmp/k2c_$name.mp4 timeout 2400 .venv/bin/python scripts/cyberdex/replay_d2.py 2>&1)
  echo "== $name"; echo "$out" | grep -E "^RETURN|^RES|^TERM |Error|Traceback" | cut -c1-400; }
run A_demo_grip_full_cut X=1 &
GPU=5 run B_palm_on_top_full_cut LEFT_TOP=1 &
GPU=6 run C_no_hold_full_cut NOHOLD=1 &
GPU=7 run D_demo_grip_half_cut STOP_CUT=0.5 &
wait
run E_hold_only KNIFE_IDLE=1 &
GPU=5 run F_idle KNIFE_IDLE=1 NOHOLD=1 &
GPU=6 run G_knife_2cm_from_left HOLD_DX=-0.04 &
wait
