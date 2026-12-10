#!/bin/bash
cd ~/Dex-Supermimic
CKPT=${1:-logs/dex_supermimic/hand2-reorient/2026-12-04_19-01-10/model_final.pt}
setsid nohup ~/.local/bin/uv run --offline dex-supermimic-play --checkpoint "$CKPT" > ~/Dex-Supermimic/play.log 2>&1 < /dev/null &
