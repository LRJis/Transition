#!/usr/bin/env bash
# stage1.sh - 阶段性验证 1: 仅下载 frpc + 静态 openssh, 验证二进制就绪
# 由 kaggle_ssh/stage1.py 经 kremote 框架推送到 Kaggle, 再 bash 执行.
# 配合 bootstrap.sh 使用(其定义了 download_bins 等函数).
# 注意: bootstrap.sh 顶部有 `set -euo pipefail`, 被 source 后对本脚本生效,
#       因此用 `|| echo` 兜底, 避免下载失败时整脚本直接退出导致无标记输出.
set -uo pipefail

source /kaggle/working/bootstrap.sh

download_bins || echo "DOWNLOAD_FAIL_CONTINUE"

echo "=== verify ==="
if [ -x "$WORK_BIN/frpc" ]; then
  "$WORK_BIN/frpc" -v
else
  echo "FRPC_MISSING"
fi
if [ -x "$WORK_BIN/sshd" ]; then
  "$WORK_BIN/ssh" -V
else
  echo "SSHD_MISSING"
fi

if [ -x "$WORK_BIN/frpc" ] && [ -x "$WORK_BIN/sshd" ] && [ -x "$WORK_BIN/sftp-server" ]; then
  echo "STAGE1_OK: 二进制下载就绪"
else
  echo "STAGE1_INCOMPLETE"
fi
