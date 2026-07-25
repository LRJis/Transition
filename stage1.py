#!/usr/bin/env python3
# stage1.py - kaggle_ssh 调试入口: 仅下载 frpc + 静态 openssh 二进制并验证就绪.
# 用法: python3 -m kaggle_remote run ./kaggle_ssh --entry stage1.py
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
r = subprocess.run(["bash", os.path.join(HERE, "stage1.sh")],
                   cwd="/kaggle/working", check=False)
sys.exit(r.returncode)
