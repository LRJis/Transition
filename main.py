#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# transformer 文本分类任务: AG News (4 类) + DistilBERT, 由 kaggle_remote 在 Kaggle 上训练.
#
# 本地验证(小规模, CPU):
#   KREMOTE_OUT=./_local_out SMOKE=1 python main.py
#   -> 用 400 条训练 / 200 条验证, 1 epoch, 校验整条 pipeline 与产出落盘.
#
# Kaggle 全量训练(GPU): kremote 框架把本项目推到 Kaggle, kernel 内用完整 AG News 训练,
#   产出写到 /kaggle/working, 框架结束后按 kremote.json 的 persist 自动下载回本地项目根.
#
# 约定:
#   - 数据用 HuggingFace `datasets` 在 kernel 内下载(需 internet=true), 本地无需准备.
#   - 模型/指标写到 OUT_DIR(默认 /kaggle/working, 本地用 KREMOTE_OUT 覆盖).
import inspect
import json
import os
import time

import numpy as np
import torch
from datasets import load_dataset
from transformers import (
    AutoModelForSequenceClassification,
    AutoTokenizer,
    DataCollatorWithPadding,
    Trainer,
    TrainingArguments,
)

# ===================== 运行模式 =====================
# SMOKE=1: 本地小验证; 否则 Kaggle 全量.
SMOKE = os.environ.get("SMOKE") == "1"
USE_CUDA = (not SMOKE) and torch.cuda.is_available()
DEVICE = "cuda" if USE_CUDA else "cpu"

MODEL_NAME = "distilbert-base-uncased"
DATASET = "fancyzhx/ag_news"
NUM_LABELS = 4
MAX_LEN = 128

if SMOKE:
    EPOCHS = 1
    BATCH = 8
    LR = 5e-5
    TRAIN_N = 400
    EVAL_N = 200
else:
    EPOCHS = 2
    BATCH = 32
    LR = 5e-5
    TRAIN_N = None
    EVAL_N = None
SEED = 42

OUT_DIR = os.environ.get("KREMOTE_OUT", "/kaggle/working")
MODEL_DIR = os.path.join(OUT_DIR, "transformer_model")
RESULT_PATH = os.path.join(OUT_DIR, "result.json")


# ===================== 指标 =====================
def macro_f1(preds, labels, n):
    f1s = []
    for c in range(n):
        tp = int(((preds == c) & (labels == c)).sum())
        fp = int(((preds == c) & (labels != c)).sum())
        fn = int(((preds != c) & (labels == c)).sum())
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        rec = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = 2 * prec * rec / (prec + rec) if (prec + rec) else 0.0
        f1s.append(f1)
    return float(np.mean(f1s)) if f1s else 0.0


def compute_metrics(eval_pred):
    logits, labels = eval_pred
    preds = np.argmax(logits, axis=-1)
    acc = float((preds == labels).mean())
    f1 = macro_f1(preds, labels, NUM_LABELS)
    return {"accuracy": acc, "f1": f1}


# ===================== 主流程 =====================
def main():
    t0 = time.time()
    print(f"[transformer] device={DEVICE} SMOKE={SMOKE} model={MODEL_NAME} dataset={DATASET}")
    rng = np.random.default_rng(SEED)

    # 1) 载入数据
    raw = load_dataset(DATASET)
    if SMOKE:
        train_ds = raw["train"].select(range(TRAIN_N))
        eval_ds = raw["test"].select(range(EVAL_N))
    else:
        train_ds = raw["train"]
        eval_ds = raw["test"]
    print(f"[transformer] train={len(train_ds)} eval={len(eval_ds)} labels={NUM_LABELS}")

    # 2) 分词
    tokenizer = AutoTokenizer.from_pretrained(MODEL_NAME)

    def tok_fn(examples):
        return tokenizer(
            examples["text"], truncation=True, max_length=MAX_LEN, padding=False
        )

    train_tok = train_ds.map(tok_fn, batched=True)
    eval_tok = eval_ds.map(tok_fn, batched=True)
    # 仅保留模型所需列, 并设为 torch 格式
    keep = ["input_ids", "attention_mask", "label"]
    train_tok = train_tok.remove_columns(
        [c for c in train_tok.column_names if c not in keep]
    ).with_format("torch")
    eval_tok = eval_tok.remove_columns(
        [c for c in eval_tok.column_names if c not in keep]
    ).with_format("torch")

    # 3) 模型
    model = AutoModelForSequenceClassification.from_pretrained(
        MODEL_NAME, num_labels=NUM_LABELS
    )
    data_collator = DataCollatorWithPadding(tokenizer=tokenizer)

    # 4) TrainingArguments(兼容不同 transformers 版本的 eval 参数名)
    ta_params = inspect.signature(TrainingArguments.__init__).parameters
    ta_kwargs = dict(
        output_dir=os.path.join(OUT_DIR, "_trainer_tmp"),
        num_train_epochs=EPOCHS,
        per_device_train_batch_size=BATCH,
        per_device_eval_batch_size=BATCH * 2,
        learning_rate=LR,
        weight_decay=0.01,
        logging_strategy="epoch",
        save_strategy="no",
        report_to="none",
        seed=SEED,
        fp16=USE_CUDA,
        load_best_model_at_end=False,
        disable_tqdm=True,
    )
    if "eval_strategy" in ta_params:
        ta_kwargs["eval_strategy"] = "epoch"
    else:
        ta_kwargs["evaluation_strategy"] = "epoch"

    args = TrainingArguments(**ta_kwargs)

    trainer = Trainer(
        model=model,
        args=args,
        train_dataset=train_tok,
        eval_dataset=eval_tok,
        data_collator=data_collator,
        compute_metrics=compute_metrics,
    )

    # 5) 训练
    print(f"[transformer] 开始训练 {EPOCHS} epoch ...")
    trainer.train()

    # 6) 评估
    print("[transformer] 最终评估 ...")
    final = trainer.evaluate()
    print(f"[transformer] final eval: {final}")

    # 7) 逐 epoch 指标(取自 trainer 日志历史)
    epoch_metrics = []
    for entry in trainer.state.log_history:
        if "eval_accuracy" in entry:
            epoch_metrics.append({
                "epoch": entry.get("epoch"),
                "eval_loss": entry.get("eval_loss"),
                "eval_accuracy": entry.get("eval_accuracy"),
                "eval_f1": entry.get("eval_f1"),
            })

    # 8) 保存模型 + 分词器
    os.makedirs(MODEL_DIR, exist_ok=True)
    trainer.save_model(MODEL_DIR)
    tokenizer.save_pretrained(MODEL_DIR)
    print(f"[transformer] 模型已保存 -> {MODEL_DIR}")

    # 9) 结果 JSON
    result = {
        "dataset": DATASET,
        "model": MODEL_NAME,
        "num_labels": NUM_LABELS,
        "device": DEVICE,
        "smoke": SMOKE,
        "epochs": EPOCHS,
        "batch": BATCH,
        "learning_rate": LR,
        "train_samples": len(train_ds),
        "eval_samples": len(eval_ds),
        "epoch_metrics": epoch_metrics,
        "final_eval_accuracy": final.get("eval_accuracy"),
        "final_eval_f1": final.get("eval_f1"),
        "final_eval_loss": final.get("eval_loss"),
        "elapsed_sec": round(time.time() - t0, 1),
        "model_dir": MODEL_DIR,
    }
    with open(RESULT_PATH, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)
    print(f"[transformer] 结果已保存 -> {RESULT_PATH}")
    print("[transformer] result: " + json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
