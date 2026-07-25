#!/usr/bin/env python3
# deploy_ssh.py - kaggle_ssh 部署助手: 生成 secrets.json 并经 kaggle_remote 框架推送运行
#
# 用法(从仓库根目录执行):
#   python kaggle_ssh/deploy_ssh.py run            # 生产隧道(keepalive, 自动 --detach)
#   python kaggle_ssh/deploy_ssh.py run --oneshot  # 一次性调试: 建隧道后返回并 persist 回传状态/日志
#   python kaggle_ssh/deploy_ssh.py run --stage 1  # 分阶段验证(仅下载 frpc + 静态 openssh)
#   python kaggle_ssh/deploy_ssh.py run --stage 2  # 分阶段验证(拉起 sshd + frpc 并确认 UP)
#   python kaggle_ssh/deploy_ssh.py diag           # 诊断 Kaggle 运行环境
#   python kaggle_ssh/deploy_ssh.py check          # PC 侧端到端验证隧道连通
#
# 安全说明:
#   kaggle_ssh 的 kremote.json 使用 upload_mode=relay + encrypt: 项目代码推到*公开* GitHub
#   中转仓库(relay 更可读, 代码可审阅), 其中的 secrets.json 在推送前被 kremote 加密为
#   secrets.json.enc(明文不进仓库); Kaggle 端 runner_cell 用写死的 DEFAULT_KEY 无参数解密
#   还原为 secrets.json, main.py 直接读取. 全程不依赖 Kaggle kernel Secrets: 令牌既不在
#   公网仓库以明文出现, 也不经另一套 Secret 机制注入. 解密密钥仅随私有 kernel 下发,
#   公开仓库只持 .enc, 因此即便仓库公开也拿不到明文. (本地 inline 调试同目录 secrets.json 兜底.)
import argparse
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from kaggle_remote import client  # noqa: E402

SSH_DIR = os.path.join(ROOT, "kaggle_ssh")
SECRETS = os.path.join(SSH_DIR, "secrets.json")
DEPLOY_CFG = os.path.join(ROOT, "kaggle", ".deploy.json")


def gen_secrets(oneshot=False):
    """从既有源(kaggle/.deploy.json + ~/.ssh/*.pub)生成 secrets.json, 不入库."""
    sec = {}
    if os.path.exists(SECRETS):
        try:
            sec = json.load(open(SECRETS, encoding="utf-8"))
        except Exception:  # noqa: BLE001
            sec = {}
    if not sec.get("FRPS_TOKEN") and os.path.exists(DEPLOY_CFG):
        try:
            sec["FRPS_TOKEN"] = json.load(open(DEPLOY_CFG, encoding="utf-8"))["FRPS_TOKEN"]
        except Exception:  # noqa: BLE001
            pass
    if not sec.get("PC_PUBKEY"):
        for cand in (os.path.expanduser("~/.ssh/id_rsa.pub"),
                     os.path.expanduser("~/.ssh/id_ed25519.pub")):
            if os.path.exists(cand):
                sec["PC_PUBKEY"] = open(cand, encoding="utf-8").read().strip()
                break
    sec["ONESHOT"] = bool(oneshot)
    with open(SECRETS, "w", encoding="utf-8") as f:
        json.dump(sec, f, indent=2)
    print(f"[deploy_ssh] secrets.json 就绪 (FRPS_TOKEN={'有' if sec.get('FRPS_TOKEN') else '缺'}, "
          f"PC_PUBKEY={'有' if sec.get('PC_PUBKEY') else '缺'}, ONESHOT={oneshot})")
    return sec


def cmd_run(args):
    sec = gen_secrets(oneshot=args.oneshot)
    # relay + encrypt 模式: secrets.json 随项目加密为 secrets.json.enc 推送, Kaggle 端
    # 自动解密, 无需 Kaggle kernel Secrets. 这里仅打印本地已就绪的令牌供你确认.
    print("[deploy_ssh] relay+encrypt 模式: secrets.json 将随项目加密(secrets.json.enc)")
    print("            推送到公开中转仓库, Kaggle 端自动解密读取, 无需 Kaggle kernel Secrets.")
    print(f"  FRPS_TOKEN = {sec.get('FRPS_TOKEN', '(缺失: 检查 kaggle/.deploy.json)')}")
    print(f"  PC_PUBKEY  = {sec.get('PC_PUBKEY', '(缺失: 检查 ~/.ssh/*.pub)')}")
    if args.stage:
        entry = f"stage{args.stage}.py"
        detach = False  # 分阶段验证需阻塞等结果 + persist 回传
    else:
        entry = "main.py"
        # 生产隧道 detach(keepalive 永不结束); 一次性调试则阻塞等 persist
        detach = not args.oneshot
    # 上传模式由 kremote.json 决定(relay + encrypt): 项目推到公开 GitHub 中转仓库,
    # secrets.json 加密为 .enc 随项目推送, Kaggle 端解密后 main.py 读取.
    res = client.run(
        SSH_DIR,
        entry=entry,
        internet=True,
        gpu="none",
        detach=detach,
        follow=not detach,
        timeout=480,
    )
    print(f"\n[kaggle_ssh] status={res.status} rc={res.rc} slug={res.slug}")
    if res.output_dir:
        print(f"[kaggle_ssh] 产出目录: {res.output_dir}")


def cmd_diag(args):
    gen_secrets()
    res = client.run(SSH_DIR, entry="diag.py", internet=True, gpu="none",
                     detach=False, follow=True, timeout=20)
    print(f"\n[kaggle_ssh] diag status={res.status}")


def cmd_secrets(args):
    """打印本地已就绪的令牌值(FRPS_TOKEN / PC_PUBKEY)供确认.

    relay+encrypt 模式: 这些令牌将随项目加密为 secrets.json.enc 推送, Kaggle 端自动
    解密读取, 不再需要 Kaggle kernel Secrets. 此处仅本地查看, 勿外传.
    """
    sec = gen_secrets()
    print("[deploy_ssh] 本地 secrets.json 已就绪(将随项目加密推送, Kaggle 端自动解密):")
    print(f"  FRPS_TOKEN = {sec.get('FRPS_TOKEN', '(缺失: 检查 kaggle/.deploy.json)')}")
    print(f"  PC_PUBKEY  = {sec.get('PC_PUBKEY', '(缺失: 检查 ~/.ssh/*.pub)')}")
    print("确认后运行 `python kaggle_ssh/deploy_ssh.py run` 即可部署(无需 Kaggle Secrets).")


def cmd_check(args):
    r = subprocess.run(["python", os.path.join(SSH_DIR, "check_tunnel.py")],
                       cwd=SSH_DIR, check=False)
    sys.exit(r.returncode)


def main():
    ap = argparse.ArgumentParser(prog="deploy_ssh",
                                 description="经 kaggle_remote 框架部署 kaggle_ssh 反向隧道")
    sub = ap.add_subparsers(dest="cmd", required=True)
    pr = sub.add_parser("run", help="运行隧道(默认 keepalive)/分阶段验证/一次性调试")
    pr.add_argument("--oneshot", action="store_true", help="建隧道后返回并 persist 回传(调试)")
    pr.add_argument("--stage", type=int, choices=[1, 2], help="分阶段验证(1=下载二进制, 2=拉起服务)")
    sub.add_parser("diag", help="诊断 Kaggle 运行环境")
    sub.add_parser("check", help="PC 侧端到端验证隧道")
    sub.add_parser("secrets", help="打印本地已就绪的令牌值(将随项目加密推送)")
    a = ap.parse_args()
    if a.cmd == "run":
        cmd_run(a)
    elif a.cmd == "diag":
        cmd_diag(a)
    elif a.cmd == "check":
        cmd_check(a)
    elif a.cmd == "secrets":
        cmd_secrets(a)


if __name__ == "__main__":
    main()
