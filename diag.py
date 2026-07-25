#!/usr/bin/env python3
# diag.py - kaggle_ssh 调试入口: 在 Kaggle 端诊断运行环境(原生 sshd/apt/conda 等).
# 用法: python3 kaggle_ssh/deploy_ssh.py diag
#   或: python3 -m kaggle_remote run ./kaggle_ssh --entry diag.py
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
r = subprocess.run(["bash", os.path.join(HERE, "diag.sh")],
                   cwd="/kaggle/working", check=False)
sys.exit(r.returncode)
