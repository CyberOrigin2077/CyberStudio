#!/usr/bin/env bash
# 拉取 Dex-SuperMimic 上游源码（固定 commit）与公开权重，并用 uv 按 uv.lock 建它的虚拟环境。
# 用法：fetch_dex_supermimic.sh <目标目录>          目标目录下会有 checkout/ 与 weights/
# 这个脚本随 sim2sim 包安装：源码检出里由 scripts/fetch_dex_supermimic.sh 调用，装成包时由
# `cyber provider setup sim2sim --opt fetch=1` 调用。固定的 commit 与摘要和 SOURCE.json 一致。
# macOS arm64 与 Linux x86_64（NVIDIA GPU）通用；缓存目录可用 UV_CACHE_DIR / WARP_CACHE_PATH 指到大容量磁盘。
# 会从网络下载：上游仓库、约 116 MB 的权重、上游环境的依赖（含 PyTorch，数 GB）。
set -euo pipefail

[ $# -ge 1 ] || { echo "用法：$0 <目标目录>" >&2; exit 2; }
DEST="$1"
REPO_URL="https://github.com/CumulusAlpha/Dex-Supermimic.git"
PINNED="9d70d45501b82ddf0a2d715c05e1d2f3db271979"
LOCK_SHA="cf077b018fd16480e011df36421099dfdd3fc3d9090d1ab45b0d87608b6d3943"
CKPT_URL="https://github.com/CumulusAlpha/Dex-Supermimic/releases/download/pretrained-wuji-v2/model_hand2_reorient_8000.pt"
CKPT_SHA="269144cc63858d04730f89a856ccadbc9a8a9a7a7961a21f993ff5aee03f1497"
ORT_VERSION="1.32.0"

sha256() { if command -v sha256sum >/dev/null; then sha256sum "$1" | cut -d' ' -f1; else shasum -a 256 "$1" | cut -d' ' -f1; fi; }
UV="${UV:-$(command -v uv || true)}"
[ -n "$UV" ] || { echo "需要 uv（https://docs.astral.sh/uv/）"; exit 2; }

mkdir -p "$DEST/weights"
if [ ! -d "$DEST/checkout/.git" ]; then
  git clone --quiet "$REPO_URL" "$DEST/checkout"
fi
git -C "$DEST/checkout" fetch --quiet origin || true
git -C "$DEST/checkout" checkout --quiet "$PINNED"
[ "$(git -C "$DEST/checkout" rev-parse HEAD)" = "$PINNED" ] || { echo "commit 不符"; exit 1; }
[ "$(sha256 "$DEST/checkout/uv.lock")" = "$LOCK_SHA" ] || { echo "uv.lock 摘要不符"; exit 1; }

CKPT="$DEST/weights/model_hand2_reorient_8000.pt"
if [ ! -f "$CKPT" ] || [ "$(sha256 "$CKPT")" != "$CKPT_SHA" ]; then
  curl -fL --retry 3 -o "$CKPT.part" "$CKPT_URL"
  mv "$CKPT.part" "$CKPT"
fi
[ "$(sha256 "$CKPT")" = "$CKPT_SHA" ] || { echo "权重摘要不符"; exit 1; }

(cd "$DEST/checkout" && "$UV" sync --frozen --python 3.13 && "$UV" pip install --python .venv/bin/python "onnxruntime==$ORT_VERSION")
echo "完成：commit $PINNED，权重 $CKPT_SHA，目录 $DEST"
