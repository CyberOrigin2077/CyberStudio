#!/usr/bin/env bash
# 源码检出里的入口：把上游拉到 third_party/dex_supermimic（脚本本体随 sim2sim 包安装）。
# 用法：scripts/fetch_dex_supermimic.sh [目标目录，默认 third_party/dex_supermimic]
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
exec bash "$ROOT/src/sim2sim/upstream/fetch_dex_supermimic.sh" "${1:-$ROOT/third_party/dex_supermimic}"
