#!/usr/bin/env bash
# diag.sh - 诊断 Kaggle 运行环境: 是否有原生 sshd / 能否直接起 ssh 服务 / apt&conda 可用性
# 由 kaggle_ssh/diag.py 经 kremote 框架推送, 再 bash 执行.
# 纯诊断, 不依赖 bootstrap.sh. 结尾打印 DIAG_DONE 作为完成标记.
set -uo pipefail

echo "=== arch ==="
uname -m
echo "=== apt-get? ==="
which apt-get 2>&1; apt-get --version 2>&1 | head -1
echo "=== openssh client (ssh/ssh-keygen/scp) ==="
which ssh ssh-keygen scp 2>&1
ssh -V 2>&1
echo "=== sshd 二进制是否存在 ==="
ls -la /usr/sbin/sshd 2>&1
which sshd 2>&1
echo "=== sftp-server 位置 ==="
find / -name sftp-server 2>/dev/null | head
echo "=== conda? (portable openssh 的备选路线) ==="
which conda 2>&1
echo "=== 实测: 能否直接起 sshd ==="
mkdir -p /tmp/diagssh
if ssh-keygen -t rsa -f /tmp/diagssh/host_key -N '' -q 2>/tmp/diagssh/key.err; then
  echo "HOSTKEY_OK"
else
  echo "HOSTKEY_FAIL"; cat /tmp/diagssh/key.err
fi
cat > /tmp/diagssh/sshd_config <<'EOF'
Port 2223
HostKey /tmp/diagssh/host_key
PidFile /tmp/diagssh/sshd.pid
AuthorizedKeysFile /tmp/diagssh/authorized_keys
PasswordAuthentication no
PubkeyAuthentication yes
UsePAM no
EOF
touch /tmp/diagssh/authorized_keys
if [ -x /usr/sbin/sshd ]; then
  if /usr/sbin/sshd -f /tmp/diagssh/sshd_config -t 2>/tmp/diagssh/test.err; then
    echo "SSHD_CONFIG_OK"
  else
    echo "SSHD_CONFIG_FAIL"; cat /tmp/diagssh/test.err
  fi
  /usr/sbin/sshd -f /tmp/diagssh/sshd_config -D -e 2>/tmp/diagssh/run.err &
  SSHPID=$!
  sleep 2
  if kill -0 $SSHPID 2>/dev/null; then
    echo "SSHD_RUNNING pid=$SSHPID"
    (ss -ltn 2>/dev/null || netstat -ltn 2>/dev/null) | grep 2223 || echo "NO_LISTEN_2223"
  else
    echo "SSHD_FAILED"; cat /tmp/diagssh/run.err
  fi
  kill $SSHPID 2>/dev/null
else
  echo "NO_SSHD_BINARY"
fi
echo "DIAG_DONE"
