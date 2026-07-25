#!/usr/bin/env python3
# MNIST CNN - 由 kaggle_remote 上传到 Kaggle 运行.
#
# 约定:
#   - 不依赖本地数据: MNIST 在 Kaggle 内用 torchvision 的 download=True 拉取.
#   - 模型/结果/样本图写到 /kaggle/working, 框架结束后自动下载回来.
#   - 训练完删除数据集目录, 避免把 ~50MB 数据也算进产出下载.
#   - 环境直接用 Kaggle 默认预装 torch(含 sm_70/sm_75 内核). 推送时由 kaggle_remote
#     在 kernel 元数据里声明 accelerator=NvidiaTeslaT4 强制分配 T4(sm_75), 故无需
#     重装任何包, 默认 torch 即可直接走 CUDA.
import os
import json
import time
import shutil
import random
import torch
import torch.nn as nn
import torch.nn.functional as F
from torch.utils.data import DataLoader
from torchvision import datasets, transforms
from PIL import Image


from utils import tools

print(tools.get_file())


DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
GPU_INFO = ""
if torch.cuda.is_available():
    try:
        cap = torch.cuda.get_device_capability(0)
        GPU_INFO = f"{torch.cuda.get_device_name(0)} (sm_{cap[0]}{cap[1]})"
    except Exception:
        GPU_INFO = "cuda"

EPOCHS = 3
BATCH = 128
LR = 1.0          # Adadelta 默认学习率
NUM_SAMPLES = 10  # 取回多少张样本图
SEED = 42
DATA_ROOT = "/kaggle/working/mnist_data"
OUT_DIR = "/kaggle/working"
MODEL_PATH = os.path.join(OUT_DIR, "mnist_cnn_model.pt")
RESULT_PATH = os.path.join(OUT_DIR, "result.json")
SAMPLES_DIR = os.path.join(OUT_DIR, "samples")
SAMPLES_META = os.path.join(OUT_DIR, "samples_meta.json")


class Net(nn.Module):
    """轻量 LeNet 风 CNN."""
    def __init__(self):
        super().__init__()
        self.conv1 = nn.Conv2d(1, 32, 3, 1)
        self.conv2 = nn.Conv2d(32, 64, 3, 1)
        self.dropout1 = nn.Dropout(0.25)
        self.dropout2 = nn.Dropout(0.5)
        self.fc1 = nn.Linear(9216, 128)
        self.fc2 = nn.Linear(128, 10)

    def forward(self, x):
        x = F.relu(self.conv1(x))
        x = F.max_pool2d(F.relu(self.conv2(x)), 2)
        x = self.dropout1(x)
        x = torch.flatten(x, 1)
        x = F.relu(self.fc1(x))
        x = self.dropout2(x)
        return F.log_softmax(self.fc2(x), dim=1)


def train_epoch(model, loader, optimizer):
    model.train()
    for data, target in loader:
        data, target = data.to(DEVICE), target.to(DEVICE)
        optimizer.zero_grad()
        loss = F.nll_loss(model(data), target)
        loss.backward()
        optimizer.step()


def test(model, loader):
    model.eval()
    correct = 0
    n = 0
    with torch.no_grad():
        for data, target in loader:
            data, target = data.to(DEVICE), target.to(DEVICE)
            pred = model(data).argmax(dim=1)
            correct += pred.eq(target).sum().item()
            n += target.size(0)
    return correct / max(n, 1)


def save_samples(model, test_ds, indices):
    """对选定样本: 存原图 PNG + 模型预测, 写 samples_meta.json."""
    os.makedirs(SAMPLES_DIR, exist_ok=True)
    model.eval()
    meta = []
    for k, idx in enumerate(indices):
        arr = test_ds.data[idx].numpy().astype("uint8")  # (28,28) uint8
        true = int(test_ds.targets[idx])
        pil = Image.fromarray(arr, mode="L")
        x = transform(pil).unsqueeze(0).to(DEVICE)
        with torch.no_grad():
            pred = model(x).argmax(dim=1).item()
        fname = f"sample_{k:02d}_true{true}_pred{pred}.png"
        pil.save(os.path.join(SAMPLES_DIR, fname))
        meta.append({"file": fname, "test_index": int(idx),
                     "true": true, "pred": int(pred), "correct": true == pred})
        print(f"[mnist] 样本 {fname} true={true} pred={pred}")
    with open(SAMPLES_META, "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2)
    return meta


def main():
    global transform
    t0 = time.time()
    print(f"[mnist] device={DEVICE} {GPU_INFO}")

    transform = transforms.Compose([
        transforms.ToTensor(),
        transforms.Normalize((0.1307,), (0.3081,)),
    ])
    # download=True: 数据在 Kaggle 内下载, 本地无需准备
    train_ds = datasets.MNIST(DATA_ROOT, train=True, download=True, transform=transform)
    test_ds = datasets.MNIST(DATA_ROOT, train=False, download=True, transform=transform)
    train_loader = DataLoader(train_ds, batch_size=BATCH, shuffle=True, num_workers=2)
    test_loader = DataLoader(test_ds, batch_size=1000, shuffle=False)

    model = Net().to(DEVICE)
    optimizer = torch.optim.Adadelta(model.parameters(), lr=LR)

    accs = []
    for ep in range(1, EPOCHS + 1):
        train_epoch(model, train_loader, optimizer)
        acc = test(model, test_loader)
        accs.append(acc)
        print(f"[mnist] epoch {ep}/{EPOCHS} test_acc={acc:.4f}")

    # 取回 10 张样本图(固定随机种子, 可复现)
    rng = random.Random(SEED)
    indices = rng.sample(range(len(test_ds)), NUM_SAMPLES)
    save_samples(model, test_ds, indices)

    torch.save({"state_dict": model.state_dict(), "epochs": EPOCHS}, MODEL_PATH)
    result = {
        "device": DEVICE,
        "gpu": GPU_INFO,
        "epochs": EPOCHS,
        "test_acc_per_epoch": [round(a, 4) for a in accs],
        "final_test_acc": accs[-1],
        "elapsed_sec": round(time.time() - t0, 1),
        "model_path": MODEL_PATH,
        "samples_dir": SAMPLES_DIR,
        "num_samples": NUM_SAMPLES,
    }
    with open(RESULT_PATH, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2)

    print(f"[mnist] saved model -> {MODEL_PATH}")
    print(f"[mnist] result: {json.dumps(result)}")

    # 清理数据集, 避免产出下载把 ~50MB 数据一并带回
    shutil.rmtree(DATA_ROOT, ignore_errors=True)
    print("[mnist] done")


if __name__ == "__main__":
    main()
