#!/usr/bin/env bash
# bootstrap.sh - Kaggle 端一键拉起反向隧道 (portable openssh sshd + frpc)
# 由 kaggle_ssh/main.py 经 kremote 框架在 Kaggle 上调用; 幂等, 内核重启后重跑即可重建隧道
#
# 设计要点:
#   - 全程不依赖 apt. sshd/sftp-server 来自 jingjingxyk 的静态 openssh 包(含 sftp-server, VS Code Remote-SSH 需要)
#   - Kaggle 自带 openssh 客户端(ssh/ssh-keygen, OpenSSH_8.9), 故 host key 用系统 ssh-keygen 生成
#   - sshd 监听 127.0.0.1:12223, 仅 frpc 本机能连, 安全
#   - frpc 主动外连中转服务器 frps, 把本地 12223 反向映射到服务器 12223
#
# 函数化以便分阶段验证脚本按需调用:
#   download_bins   仅下载 frpc + openssh 二进制
#   bootstrap_main  下载 + 配置 + 启动 (完整流程)
set -euo pipefail

# ===================== 配置区 (按需修改) =====================
SERVER_ADDR="146.56.214.115"       # 中转服务器公网 IP
FRPS_TOKEN="${FRPS_TOKEN:-CHANGE_ME_FRPS_TOKEN}"  # 优先用部署侧注入的环境变量; 否则占位符
SSH_PORT=12223                     # sshd 监听 & frp 映射端口 (与服务器 ufw 放行的 12223/Tunnel SSH forward 一致)
WORK_BIN="/kaggle/working/bin"
HOME_DIR="$HOME"
# PC 的公钥(ssh-ed25519 AAAA... 或 ssh-rsa ...), 用于免密登录 Kaggle
PC_PUBKEY="${PC_PUBKEY:-}"
OPENSSH_VER="9.9p2"
OPENSSH_TAR="openssh-${OPENSSH_VER}-linux-x64.tar.xz"
# ============================================================

echo "==> [0] 准备目录与 PATH (whoami=$(whoami) uid=$(id -u))"
mkdir -p "$WORK_BIN"
export PATH="$WORK_BIN:$PATH"
mkdir -p "$HOME_DIR/.ssh"
chmod 700 "$HOME_DIR/.ssh"
mkdir -p /run/sshd   # openssh 特权分离目录

# 下载辅助: 依次尝试多个源, 任一成功即返回 0
try_dl() {
  local out="$1"; shift
  for u in "$@"; do
    echo "  try: $u"
    if curl -fSL --retry 2 --retry-delay 2 "$u" -o "$out" 2>_curl_err; then
      echo "  OK <- $u ($(stat -c%s "$out" 2>/dev/null || wc -c < "$out") bytes)"
      return 0
    else
      echo "  FAIL: $(cat _curl_err)"
    fi
  done
  return 1
}

# [1]+[2] 仅下载二进制(不启动任何服务), 供分阶段验证 stage1 调用
download_bins() {
  echo "==> [1] 获取 frpc (frp 静态客户端)"
  FRP_VERSION="0.61.1"
  if [ ! -x "$WORK_BIN/frpc" ]; then
    cd /tmp
    try_dl frp.tgz \
      "https://github.com/fatedier/frp/releases/download/v${FRP_VERSION}/frp_${FRP_VERSION}_linux_amd64.tar.gz" \
      "https://ghproxy.net/https://github.com/fatedier/frp/releases/download/v${FRP_VERSION}/frp_${FRP_VERSION}_linux_amd64.tar.gz" \
      "https://mirror.ghproxy.com/https://github.com/fatedier/frp/releases/download/v${FRP_VERSION}/frp_${FRP_VERSION}_linux_amd64.tar.gz"
    tar -xzf frp.tgz
    cp "frp_${FRP_VERSION}_linux_amd64/frpc" "$WORK_BIN/frpc"
    chmod +x "$WORK_BIN/frpc"
  fi

  echo "==> [2] 获取静态 openssh (sshd + sftp-server), 平替缺失的原生 sshd"
  if [ ! -x "$WORK_BIN/sshd" ]; then
    cd /tmp
    try_dl "$OPENSSH_TAR" \
      "https://github.com/jingjingxyk/build-static-openssh/releases/download/v1.0.0/${OPENSSH_TAR}" \
      "https://storage.jingjingxyk.com/openssh/${OPENSSH_TAR}"
    rm -rf openssh_extract
    mkdir -p openssh_extract
    if tar -xJf "$OPENSSH_TAR" -C openssh_extract 2>_oe_tar.err; then
      echo "  tar -xJf OK"
    else
      echo "  tar -xJf 失败, 退回 unxz|tar:"
      cat _oe_tar.err
      (unxz -c "$OPENSSH_TAR" 2>/dev/null | tar -xf - -C openssh_extract) 2>_oe_tar2.err \
        || cat _oe_tar2.err
    fi
    echo "  openssh_extract 内容: $(ls openssh_extract 2>/dev/null | tr '\n' ' ')"
    # 该静态 openssh 编译时把前缀写死为 /usr/local/swoole-cli/openssh,
    # 运行时按此绝对前缀找 libexec/sshd-session 等辅助文件. 因此整目录镜像到该前缀,
    # 让编译内路径全部命中(否则报 '.../libexec/sshd-session does not exist').
    OPENSSH_PREFIX="/usr/local/swoole-cli/openssh"
    mkdir -p "$(dirname "$OPENSSH_PREFIX")"
    rm -rf "$OPENSSH_PREFIX"
    cp -r openssh_extract "$OPENSSH_PREFIX"
    # 同时把常用二进制放到 $WORK_BIN (供 PATH 与 sshd_config 的 Subsystem 引用)
    for b in sbin/sshd bin/ssh bin/ssh-keygen bin/scp libexec/sftp-server; do
      base=$(basename "$b")
      if [ -f "$OPENSSH_PREFIX/$b" ]; then
        cp "$OPENSSH_PREFIX/$b" "$WORK_BIN/$base" && chmod +x "$WORK_BIN/$base" && echo "  got $base"
      fi
    done
    rm -rf openssh_extract
  fi
  if [ ! -x "$WORK_BIN/sshd" ] || [ ! -x "$WORK_BIN/sftp-server" ]; then
    echo "!! openssh 二进制缺失(sshd/sftp-server 未取到), 请检查下载源"
    return 1
  fi
}

# [8] GPU 可用时把 CUDA 环境固化进 ~/.bashrc / ~/.profile, 让经反向隧道 SSH 进来的
#     交互式/登录 shell 也能用 cuda. 根因见 research_report_cuda_t4_location.md: 静态 sshd
#     派生的会话不继承内核的 LD_LIBRARY_PATH, 致 torch 找不到 libcuda.so -> cuda invalid.
#     仅当确有 NVIDIA 驱动库(/usr/local/nvidia/lib64/libcuda.so)时才写, 否则无意义也无害.
ensure_cuda_bashrc() {
  local nvlib="/usr/local/nvidia/lib64"
  local cuda_lib="/usr/local/cuda/lib64"
  if [ ! -f "$nvlib/libcuda.so" ] && [ ! -d "$nvlib" ] && ! command -v nvidia-smi >/dev/null 2>&1; then
    echo "  未检测到 NVIDIA 驱动库(/usr/local/nvidia/lib64 缺失), 跳过 ~/.bashrc CUDA 固化"
    return 0
  fi
  echo "  检测到 GPU, 固化 LD_LIBRARY_PATH / CUDA_HOME 到 shell 启动文件"

  local block
  block=$(cat <<'EOF'

# >>> kaggle_ssh: CUDA env for SSH sessions (GPU detected) >>>
export LD_LIBRARY_PATH=/usr/local/nvidia/lib64:/usr/local/cuda/lib64:/usr/local/cuda/lib64
export CUDA_HOME=/usr/local/cuda
# <<< kaggle_ssh <<<
EOF
)
  local marker="kaggle_ssh: CUDA env for SSH sessions"
  # 交互式非登录 shell 读 ~/.bashrc; 登录 shell 读 ~/.bash_profile 或 ~/.profile
  local f
  for f in "$HOME_DIR/.bashrc" "$HOME_DIR/.bash_profile" "$HOME_DIR/.profile"; do
    if [ -f "$f" ] || [ "$f" = "$HOME_DIR/.bashrc" ]; then
      if ! grep -q "$marker" "$f" 2>/dev/null; then
        printf '%s\n' "$block" >> "$f"
        echo "    已追加到 $f"
      else
        echo "    $f 已含 CUDA 块, 跳过(幂等)"
      fi
    fi
  done
}

# [3]+[4]+[5] 生成密钥/授权文件/配置, [6]+[7] 启动隧道
bootstrap_main() {
  download_bins

  echo "==> [3] 生成 sshd host key (用系统 ssh-keygen, Kaggle 自带 OpenSSH 8.9)"
  HOST_KEY="$WORK_BIN/ssh_host_rsa_key"
  if [ ! -f "$HOST_KEY" ]; then
    ssh-keygen -t rsa -b 2048 -f "$HOST_KEY" -N "" -q
  fi
  chmod 600 "$HOST_KEY"

  echo "==> [4] 写入 PC 公钥到 authorized_keys"
  if [ -n "$PC_PUBKEY" ]; then
    echo "$PC_PUBKEY" >> "$HOME_DIR/.ssh/authorized_keys"
    sort -u "$HOME_DIR/.ssh/authorized_keys" -o "$HOME_DIR/.ssh/authorized_keys"
    chmod 600 "$HOME_DIR/.ssh/authorized_keys"
  else
    echo "警告: 未设置 PC_PUBKEY, 将无法公钥免密登录. 请设置 PC_PUBKEY."
  fi

  echo "==> [5] 生成 frpc.toml + sshd_config"
  cat > "$WORK_BIN/frpc.toml" <<EOF
serverAddr = "$SERVER_ADDR"
serverPort = 7000
auth.token = "$FRPS_TOKEN"

[[proxies]]
name = "kaggle-ssh"
type = "tcp"
localIP = "127.0.0.1"
localPort = $SSH_PORT
remotePort = $SSH_PORT
EOF

  cat > "$WORK_BIN/sshd_config" <<EOF
Port $SSH_PORT
ListenAddress 127.0.0.1
AddressFamily inet
HostKey $HOST_KEY
PidFile $WORK_BIN/sshd.pid
AuthorizedKeysFile $HOME_DIR/.ssh/authorized_keys
PasswordAuthentication no
PubkeyAuthentication yes
StrictModes no
Subsystem sftp $WORK_BIN/sftp-server
EOF

  echo "==> [5.5] 确保特权分离用户/目录存在 (静态 openssh 必需)"
  # 该静态 openssh 编译时把特权分离目录写死为 /var/empty
  mkdir -p /var/empty && chmod 755 /var/empty
  if ! id sshd >/dev/null 2>&1; then
    if command -v useradd >/dev/null 2>&1; then
      useradd -r -s /usr/sbin/nologin sshd 2>/dev/null \
        || useradd -M -s /usr/sbin/nologin sshd 2>/dev/null || true
    fi
    # 兜底: 直接写 /etc/passwd (容器 root 可写); 非 root 时此步会失败并被下方 -t 暴露
    if ! id sshd >/dev/null 2>&1; then
      echo 'sshd:x:999:999::/run/sshd:/usr/sbin/nologin' >> /etc/passwd
    fi
  fi

  echo "==> [6] 关闭旧实例并拉起 sshd + frpc (后台常驻)"
  pkill -f "sshd_config" 2>/dev/null || true
  pkill -f "frpc -c" 2>/dev/null || true
  sleep 1

  if ! "$WORK_BIN/sshd" -f "$WORK_BIN/sshd_config" -t 2>"$WORK_BIN/sshd_test.err"; then
    echo "!! sshd 配置校验失败, 详情:"
    cat "$WORK_BIN/sshd_test.err"
    return 1
  fi

  nohup "$WORK_BIN/sshd" -f "$WORK_BIN/sshd_config" -D -e > "$WORK_BIN/sshd.log" 2>&1 &
  echo $! > "$WORK_BIN/sshd.pid"
  nohup "$WORK_BIN/frpc" -c "$WORK_BIN/frpc.toml" > "$WORK_BIN/frpc.log" 2>&1 &
  echo $! > "$WORK_BIN/frpc.pid"

  echo "==> [7] 心跳/状态文件 (供 PC 看门狗与人工排查)"
  STATUS="$WORK_BIN/kaggle_tunnel.status"
  ( while true; do
      {
        echo "updated:  $(date '+%F %T')"
        echo "user:     $(whoami)"
        echo "server:   $SERVER_ADDR"
        echo "endpoint: ssh -p $SSH_PORT $(whoami)@$SERVER_ADDR"
        echo "frpc:     $(kill -0 "$(cat "$WORK_BIN/frpc.pid" 2>/dev/null)" 2>/dev/null && echo UP || echo DOWN)"
        echo "sshd:     $(kill -0 "$(cat "$WORK_BIN/sshd.pid" 2>/dev/null)" 2>/dev/null && echo UP || echo DOWN)"
      } > "$STATUS"
      sleep 15
    done ) &

  sleep 2
  echo "=========================================================="
  cat "$STATUS"
  echo "=========================================================="
  echo "若 frpc=UP 且 sshd=UP, 即可在 PC 执行:  ssh -p $SSH_PORT $(whoami)@$SERVER_ADDR"
  echo "若不行, 查看日志:  cat $WORK_BIN/frpc.log   cat $WORK_BIN/sshd.log"
  echo "==> [8] (GPU 可用时) 把 CUDA 环境固化到 ~/.bashrc / ~/.profile, 让 SSH 会话也能用 cuda"
  ensure_cuda_bashrc

  echo "==> [7.5] 诊断: frpc/sshd 真实日志尾部 (验证连通性, 非 kill -0 假阳性)"
  echo "---- frpc.log ----"; tail -n 25 "$WORK_BIN/frpc.log" 2>/dev/null || echo "(无 frpc.log)"
  echo "---- sshd.log ----"; tail -n 25 "$WORK_BIN/sshd.log" 2>/dev/null || echo "(无 sshd.log)"
}

# 直接执行(非 source)时跑完整流程; 被 source 时不自动运行, 由调用方决定调用哪个函数
if [ "${BASH_SOURCE[0]}" = "$0" ]; then
  bootstrap_main
fi
