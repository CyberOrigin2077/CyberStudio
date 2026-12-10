#!/bin/bash
# D4 audit: scripted behaviours on Dex-Cut-Cyberdex2-K2a/b (play cfg, F = 2 N, 22 s), episode returns
cd ~/Dex-Supermimic
for task in Dex-Cut-Cyberdex2-K2a Dex-Cut-Cyberdex2-K2b; do
  for beh in "A_demo_hold_full_cut:" "B_other_hold_full_cut:HOLD_DX=-0.04" "C_demo_hold_half_cut:STOP_CUT=0.5" "D_hold_only:KNIFE_IDLE=1" "E_idle:KNIFE_IDLE=1 NOHOLD=1" "F_full_cut_knife_near_left:NEAR=1"; do
    name=${beh%%:*}; vars=${beh#*:}
    out=$(env $vars TASK=$task FORCE=2 EP=22 CUDA_VISIBLE_DEVICES=4 MUJOCO_GL=egl OUT=/tmp/audit_${task}_${name}.mp4 timeout 2400 .venv/bin/python scripts/cyberdex/replay_d2.py 2>&1)
    echo "== $task $name"; echo "$out" | grep -E "^RETURN|^RES|TERMIN|closest|Error"
  done
done
