#!/usr/bin/env bash
# stage2.sh - 阶段性验证 2: 拉起 sshd + frpc, 有界等待确认两者均 UP
# 由 kaggle_ssh/stage2.py 经 kremote 框架推送, 再 bash 执行.
# 配合 bootstrap.sh 使用. bootstrap_main 失败(如 sshd -t 不过)会返回非 0,
# 此时不进入轮询, 直接退出, 让本地轮询快速判定失败而不是干等.
set -uo pipefail

source /kaggle/working/bootstrap.sh

if ! bootstrap_main; then
  echo "!! bootstrap_main 失败, 不进入轮询"
  exit 1
fi

echo "==> 有界轮询 12x10s 确认 UP"
for i in $(seq 1 12); do
  F=$(kill -0 "$(cat "$WORK_BIN/frpc.pid" 2>/dev/null)" 2>/dev/null && echo UP || echo DOWN)
  S=$(kill -0 "$(cat "$WORK_BIN/sshd.pid" 2>/dev/null)" 2>/dev/null && echo UP || echo DOWN)
  echo "[$i] frpc=$F sshd=$S"
  if [ "$F" = "UP" ] && [ "$S" = "UP" ]; then
    echo "STAGE2_OK: 隧道组件均 UP"
    break
  fi
  sleep 10
done

echo "--- frpc.log tail ---"
tail -n 15 "$WORK_BIN/frpc.log" 2>/dev/null
echo "--- sshd.log tail ---"
tail -n 15 "$WORK_BIN/sshd.log" 2>/dev/null

# [9] 验证 [8] 的 ~/.bashrc CUDA 固化确实让"SSH 会话"能识别 cuda
# 静态 sshd 派生的会话不会继承内核的 LD_LIBRARY_PATH, 故用 env -u 模拟该剥离,
# 再开全新 login+interactive shell(读 ~/.bashrc / ~/.profile)看是否重新注入并可识别 cuda.
echo "==> [9] 验证 ~/.bashrc CUDA 固化 + 模拟 SSH 会话识别 cuda"
cat > /kaggle/working/bin/verify_cuda.py <<'PYEOF'
import torch, os
print("LD_LIBRARY_PATH =", os.environ.get("LD_LIBRARY_PATH"))
print("CUDA_HOME       =", os.environ.get("CUDA_HOME"))
print("cuda.is_available() =", torch.cuda.is_available())
if torch.cuda.is_available():
    print("device =", torch.cuda.get_device_name(0))
PYEOF
chmod +x /kaggle/working/bin/verify_cuda.py

echo "--- (a) ~/.bashrc 中的 kaggle_ssh CUDA 块 ---"
grep -n -A3 "kaggle_ssh: CUDA env for SSH sessions" "$HOME_DIR/.bashrc" 2>/dev/null || echo "(.bashrc 未找到 CUDA 块!)"

echo "--- (b) 模拟 SSH 会话(剥离 LD_LIBRARY_PATH/CUDA_HOME 后全新 login+interactive shell) ---"
if env -u LD_LIBRARY_PATH -u CUDA_HOME bash -lic "python3 /kaggle/working/bin/verify_cuda.py" 2>&1 | tail -n 30; then
  echo "STAGE2_CUDA_OK"
else
  echo "STAGE2_CUDA_FAIL"
fi

echo "--- (c) 负对照: 不读任何启动文件(bash --noprofile --norc) 应 cuda=False ---"
env -u LD_LIBRARY_PATH -u CUDA_HOME bash --noprofile --norc -c "python3 /kaggle/working/bin/verify_cuda.py" 2>&1 | tail -n 10
