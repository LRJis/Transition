#!/usr/bin/env python3
# stage2.py - kaggle_ssh 调试入口: 拉起 sshd + frpc 并确认两者均 UP.
# 用法: python3 -m kaggle_remote run ./kaggle_ssh --entry stage2.py
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
r = subprocess.run(["bash", os.path.join(HERE, "stage2.sh")],
                   cwd="/kaggle/working", check=False)
sys.exit(r.returncode)
