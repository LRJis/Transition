#!/usr/bin/env python3
# 本地推理: 加载 Kaggle 取回的 mnist_cnn_model.pt + samples/ 下 10 张图,
# 用纯 torch + PIL + numpy 完成预处理与预测(本地无需 torchvision, 也不需 MNIST 数据).
import os
import sys
import glob
import re
import importlib
import subprocess

for _pkg in ("torch",):
    try:
        importlib.import_module(_pkg)
    except ImportError:
        subprocess.run([sys.executable, "-m", "pip", "install", _pkg], check=True)

import torch
import numpy as np
from PIL import Image

# 必须与训练端 Net 定义一致
class Net(torch.nn.Module):
    def __init__(self):
        super().__init__()
        self.conv1 = torch.nn.Conv2d(1, 32, 3, 1)
        self.conv2 = torch.nn.Conv2d(32, 64, 3, 1)
        self.dropout1 = torch.nn.Dropout(0.25)
        self.dropout2 = torch.nn.Dropout(0.5)
        self.fc1 = torch.nn.Linear(9216, 128)
        self.fc2 = torch.nn.Linear(128, 10)

    def forward(self, x):
        x = torch.nn.functional.relu(self.conv1(x))
        x = torch.nn.functional.max_pool2d(torch.nn.functional.relu(self.conv2(x)), 2)
        x = self.dropout1(x)
        x = torch.flatten(x, 1)
        x = torch.nn.functional.relu(self.fc1(x))
        x = self.dropout2(x)
        return torch.nn.functional.log_softmax(self.fc2(x), dim=1)


MEAN, STD = 0.1307, 0.3081


def preprocess(pil_img):
    """PIL 灰度图 -> 归一化 tensor (1,1,28,28)."""
    arr = np.asarray(pil_img.convert("L"), dtype=np.float32) / 255.0
    arr = (arr - MEAN) / STD
    return torch.from_numpy(arr)[None, None, :, :]  # (1,1,28,28)


def load_model(model_path):
    ckpt = torch.load(model_path, map_location="cpu")
    model = Net()
    model.load_state_dict(ckpt["state_dict"])
    model.eval()
    return model


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    out_root = os.path.normpath(os.path.join(here, "..", "_kremote_out", "mnist_cnn"))
    model_path = os.path.join(out_root, "mnist_cnn_model.pt")
    samples_dir = os.path.join(out_root, "samples")

    if not os.path.exists(model_path):
        print(f"[predict] 未找到模型: {model_path}\n先运行 `kremote run ./mnist_cnn` 取回模型与样本图。")
        sys.exit(1)
    if not os.path.isdir(samples_dir):
        print(f"[predict] 未找到样本目录: {samples_dir}")
        sys.exit(1)

    model = load_model(model_path)
    print(f"[predict] 模型已加载: {model_path}")

    files = sorted(glob.glob(os.path.join(samples_dir, "sample_*.png")))
    if not files:
        print("[predict] samples/ 下没有 sample_*.png")
        sys.exit(1)

    name_re = re.compile(r"true(\d+)_pred(\d+)")
    correct = 0
    agree = 0
    print(f"\n{'file':38s} {'true':>4s} {'pred':>4s} {'match':>5s}  prob")
    print("-" * 60)
    for fp in files:
        base = os.path.basename(fp)
        m = name_re.search(base)
        true_lbl = int(m.group(1)) if m else -1
        kaggle_pred = int(m.group(2)) if m else -1
        x = preprocess(Image.open(fp))
        with torch.no_grad():
            logits = model(x)
            local_pred = int(logits.argmax(dim=1).item())
            prob = float(torch.exp(logits.max()).item())
        ok = (local_pred == true_lbl)
        same = (local_pred == kaggle_pred)
        if ok:
            correct += 1
        if same:
            agree += 1
        print(f"{base:38s} {true_lbl:>4d} {local_pred:>4d} "
              f"{'OK' if ok else 'X':>5s}  {prob:.3f}  (Kaggle pred={kaggle_pred} {'==' if same else '!='})")

    print("-" * 60)
    print(f"[predict] 本地 10 张样本准确率: {correct}/{len(files)} = {correct/len(files):.2%}")
    print(f"[predict] 本地预测与 Kaggle 预测一致: {agree}/{len(files)}")


if __name__ == "__main__":
    main()
