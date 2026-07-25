#!/usr/bin/env python3
# main.py - kaggle_ssh 入口: 在 Kaggle 上拉起反向 SSH 隧道 (frpc + 静态 openssh sshd)
#
# 由 kremote 框架经 `python main.py` 在 Kaggle 端调用. 两种模式:
#   - 默认(生产): 建立隧道后进入 keepalive 无限循环, 维持 Kaggle 会话(最长约 9h),
#     隧道持续可用; PC 侧 `ssh -p 12223 root@<SERVER>` 进入 Kaggle.
#   - ONESHOT(secrets.json 里 ONESHOT=true, 或部署时 --oneshot): 建立隧道并确认 UP 后
#     正常返回, 触发框架 persist 把状态/日志回传本地用于调试.
#
# 密钥/令牌来源(按优先级):
#   所有令牌来自项目内 secrets.json: 由 deploy_ssh.py 从 kaggle/.deploy.json 与
#      ~/.ssh/*.pub 生成, 经 kremote 加密为 secrets.json.enc 随项目推到(公开)中转仓库;
#      Kaggle 端 runner_cell 用写死的 DEFAULT_KEY 无参数解密还原为本文件后 main.py 读取.
#      不再依赖 Kaggle kernel Secrets(避免令牌经另一套 Secret 机制注入). 密文进公网仓库
#      也安全: 解密密钥仅随私有 kernel 下发, 公开仓库只持 .enc, 拿不到明文.
import json
import os
import subprocess
import sys
import time
import torch

HERE = os.path.dirname(os.path.abspath(__file__))
BIN = "/kaggle/working/bin"
STATUS = os.path.join(BIN, "kaggle_tunnel.status")


def load_secrets():
    # 所有令牌来自项目内 secrets.json: 由 deploy_ssh.py 从 kaggle/.deploy.json 与
    # ~/.ssh/*.pub 生成, 经 kremote 加密为 secrets.json.enc 随项目推到(公开)中转仓库;
    # Kaggle 端 runner_cell 用写死的 DEFAULT_KEY 无参数解密还原为本文件后此处读取.
    # 不再依赖 Kaggle kernel Secrets(避免令牌经另一套 Secret 机制注入).
    sp = os.path.join(HERE, "secrets.json")
    if os.path.exists(sp):
        try:
            return json.load(open(sp, encoding="utf-8"))
        except Exception:  # noqa: BLE001
            pass
    return {}


def wait_up(timeout=180, interval=10):
    """轮询 kaggle_tunnel.status, 直到 frpc/sshd 均 UP, 返回是否成功."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if os.path.exists(STATUS):
            txt = open(STATUS, encoding="utf-8", errors="replace").read()
            frpc = "frpc:     UP" in txt
            sshd = "sshd:     UP" in txt
            if frpc and sshd:
                return True
        time.sleep(interval)
    return False


def main():
    secrets = load_secrets()
    tok = secrets.get("FRPS_TOKEN", "")
    pub = secrets.get("PC_PUBKEY", "")
    oneshot = str(secrets.get("ONESHOT", "false")).lower() in ("1", "true", "yes")
    if not tok:
        # relay 模式: 令牌来自项目内 secrets.json(经 kremote 加密为 secrets.json.enc 推送,
        # Kaggle 端自动解密). 缺失时坚决失败并退出, 避免带着占位符 token 进入 9h keepalive 空转.
        print("[kaggle_ssh] 致命错误: 未找到 FRPS_TOKEN, 隧道无法建立.", file=sys.stderr)
        print("[kaggle_ssh] 令牌应来自项目内 secrets.json(由 deploy_ssh.py 生成, 经 kremote", file=sys.stderr)
        print("    加密为 secrets.json.enc 随项目推送; Kaggle 端自动解密读取, 无需 Kaggle Secrets).", file=sys.stderr)
        print("    缺失时请本地先生成再部署:", file=sys.stderr)
        print("    1) python kaggle_ssh/deploy_ssh.py secrets   # 生成 secrets.json", file=sys.stderr)
        print("    2) python kaggle_ssh/deploy_ssh.py run        # 加密并推送(默认 keepalive)", file=sys.stderr)
        print("KREMOTE_TUNNEL_FAIL no_token")
        return
    if not pub:
        print("[kaggle_ssh] 警告: 未设置 PC_PUBKEY, 将无法用公钥免密登录 Kaggle.",
              file=sys.stderr)
    env = dict(os.environ)
    env["FRPS_TOKEN"] = tok
    env["PC_PUBKEY"] = pub

    print("[kaggle_ssh] 运行 bootstrap.sh 拉起 frpc + sshd ...")
    r = subprocess.run(["bash", os.path.join(HERE, "bootstrap.sh")],
                       cwd="/kaggle/working", env=env, check=False)
    if r.returncode != 0:
        print(f"KREMOTE_TUNNEL_FAIL rc={r.returncode}")
        return

    if wait_up():
        print("KREMOTE_TUNNEL_UP")
    else:
        print("KREMOTE_TUNNEL_NOT_UP (查看 bin/frpc.log / bin/sshd.log)")

    if oneshot:
        print("[kaggle_ssh] ONESHOT: 结束运行(触发 persist 回传状态/日志)")
        return
    # 生产保活: 维持 Kaggle 会话, 隧道持续. 停止 notebook 即拆除.
    # 每 5 分钟打一次心跳, 证明进程未阻塞(入口已用 `python -u` 无缓冲运行, 日志实时刷新).
    print("[kaggle_ssh] 进入 keepalive, 隧道维持中 (每 5 分钟心跳; 停止 notebook 即断开)")
    while True:
        print(f"cuda: {torch.cuda.is_available()}")
        time.sleep(300)
        line = ""
        if os.path.exists(STATUS):
            try:
                line = open(STATUS, encoding="utf-8", errors="replace").readline().strip()
            except Exception:  # noqa: BLE001
                line = ""
        print(f"[kaggle_ssh] keepalive @ {time.strftime('%F %T')} {line}", flush=True)


if __name__ == "__main__":
    main()
