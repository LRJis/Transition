#!/usr/bin/env python3
# check_tunnel.py - 不弹窗的端到端隧道检测 (纯 PC 侧发起, 可重复运行)
#
# 设计要点:
#   - 不弹任何控制台窗口, 不在后台 spawn 进程, 同步运行直接打印结果.
#   - 真正从 PC 发起 `ssh -p 12223 root@146.56.214.115`, 验证能否经服务器跳转进入
#     Kaggle 容器. 这才能证明整条链路(frpc 注册 12223 + sshd 监听)确实打通.
#   - 不依赖 Kaggle 日志里的 `frpc: UP`(那只是 kill -0 判进程存活, 假阳性);
#     本脚本以"能否真正 ssh 进去"为准.
#   - 失败时按 stderr 区分 Connection closed / timed out / refused, 给出针对性诊断.
import subprocess
import sys

SERVER_ADDR = "146.56.214.115"
SSH_PORT = 12223
HOST = f"root@{SERVER_ADDR}"


def main():
    print(f"[check] 端到端检测: ssh -p {SSH_PORT} {HOST}")
    try:
        r = subprocess.run(
            ["ssh", "-p", str(SSH_PORT),
             "-o", "StrictHostKeyChecking=no",
             "-o", "ConnectTimeout=20",
             "-o", "BatchMode=yes", HOST,
             "echo SSH_REACH_KAGGLE; hostname; whoami; date"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=40)
    except subprocess.TimeoutExpired:
        print("!! ssh 整体超时(>40s) -> 服务器 12223 无响应. "
              "可能 frpc 未成功注册到 frps, 或 ufw 未放行 12223.")
        sys.exit(2)

    if r.returncode == 0 and "SSH_REACH_KAGGLE" in r.stdout:
        print("==> 隧道 OK: 已通过服务器跳转进入 Kaggle 容器 (端到端连通).")
        print(r.stdout.strip())
        sys.exit(0)

    # 失败分支: 给出针对性诊断
    print(f"!! ssh 失败 rc={r.returncode}")
    err = r.stderr.strip()
    if "Connection closed" in err or "Connection reset" in err:
        print("   诊断: Connection closed/reset -> TCP 握手成功但对端立即断开.")
        print("        说明 12223 上有进程在监听, 但它不是 frpc->sshd 链路")
        print("        (可能是其它服务占用了 12223, 或 frpc 注册了但 sshd 没起来).")
    elif "timed out" in err.lower() or "Timeout" in err:
        print("   诊断: 超时 -> 12223 上没有任何监听, frpc 未成功注册到 frps.")
    elif "refused" in err.lower():
        print("   诊断: refused -> 12223 被防火墙 DROP, 或无进程监听.")
    else:
        print("   stderr:", err)
    sys.exit(1)


if __name__ == "__main__":
    main()
