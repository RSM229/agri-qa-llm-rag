"""图像识别可复现评测：固定确定性设置后重跑，验证方差是否消除。

背景：`evaluation/image_eval.py` 在完全相同配置下三次跑出 74.65/77.99/83.37%
（跨度 8.72pp 且跨越 PASS/FAIL 边界），根因是未固定线程数与确定性算法。
该脚本本体当前有另一会话的未提交改动（+71 行 split_by_source），不便直接修改，
故本脚本独立实现同一评测口径并接入 `evaluation.repro`，用于：
  1. 验证加上确定性设置后同配置重复跑能否得到**同一数字**；
  2. 产出带环境指纹的报告，作为图像指标的可复现依据。

划分口径与 HEAD 版 `image_eval.py` 一致（全局随机 shuffle + train_ratio=0.8），
以便与文档所载 90.06% 直接对比。

用法（容器内）：
  python -m evaluation.image_eval_repro --epochs 4 --repeat 2 --num-threads 1
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend")))

from evaluation.common import format_latency, write_report  # noqa: E402
from evaluation.repro import REPRO_DOC, environment_fingerprint, setup_determinism  # noqa: E402

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def load_manifests():
    rows = []
    for ds in ("plantvillage", "plantdoc"):
        p = os.path.join(PROJECT_ROOT, "datasets", "images", "manifests", f"{ds}_manifest.jsonl")
        if not os.path.exists(p):
            print(f"[warn] 缺少清单 {p}")
            continue
        with open(p, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    rows.append(json.loads(line))
    return rows


def build_dataset(rows, min_samples=120, max_per_class=400):
    """按 crop+disease 分组，过滤样本过少的类。与 image_eval 同口径（含跳过健康类）。"""
    from collections import defaultdict
    groups = defaultdict(list)
    for r in rows:
        if r.get("verification", 0) == 0:
            continue
        label = f"{r.get('crop', '')}|{r.get('disease', '')}"
        if not label or "|健康" in label:
            continue
        groups[label].append(r)
    out = {}
    for label, items in groups.items():
        if len(items) >= min_samples:
            random.seed(42)
            random.shuffle(items)
            out[label] = items[:max_per_class]
    return out


def split_random(samples, train_ratio):
    """HEAD 版口径：全局随机 shuffle 后按比例切分（非分层）。"""
    random.seed(42)
    random.shuffle(samples)
    n = int(len(samples) * train_ratio)
    return samples[:n], samples[n:]


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--epochs", type=int, default=4,
                    help="训练轮数。实测 epoch 3→4 有明显跳变（74.65%→89.05%），"
                         "3 轮尚未收敛，建议 ≥4")
    ap.add_argument("--repeat", type=int, default=2,
                    help="重复跑动次数，用于验证方差是否已消除（≥2 才有意义）")
    ap.add_argument("--num-threads", type=int, default=1,
                    help="torch 线程数。1 = 按位可复现但慢；>1 本机内通常一致")
    ap.add_argument("--min-samples", type=int, default=120)
    ap.add_argument("--max-per-class", type=int, default=400)
    ap.add_argument("--train-ratio", type=float, default=0.8)
    ap.add_argument("--batch-size", type=int, default=32)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--reject-threshold", type=float, default=0.5)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--report-dir",
                    default=os.path.join(os.path.dirname(__file__), "reports"))
    args = ap.parse_args()

    try:
        import torch
        import torch.nn as nn
        from PIL import Image
        from torch.utils.data import DataLoader, Dataset
        from torchvision import models, transforms
    except ImportError as exc:
        print(f"[repro] 缺少依赖: {exc}")
        return 1

    print(f"[repro] 确定性设置 seed={args.seed} num_threads={args.num_threads}")
    det = setup_determinism(seed=args.seed, num_threads=args.num_threads)
    print(f"[repro] 生效: {json.dumps(det, ensure_ascii=False)}")

    print("[repro] 加载清单 ...")
    rows = load_manifests()
    groups = build_dataset(rows, args.min_samples, args.max_per_class)
    labels = sorted(groups.keys())
    label2idx = {label: i for i, label in enumerate(labels)}
    print(f"[repro] 有效类别(>={args.min_samples}) = {len(labels)}")
    if len(labels) < 2:
        print("[repro] 类别过少，无法评测")
        return 1

    pool = []
    for label, items in groups.items():
        for r in items:
            fp = os.path.join(PROJECT_ROOT, r["image_path"].replace("\\", "/"))
            if os.path.exists(fp):
                pool.append((fp, label2idx[label]))
    train, test = split_random(pool, args.train_ratio)
    print(f"[repro] 总样本 {len(pool)} / 训练 {len(train)} / 测试 {len(test)}"
          f"（全局随机划分，与 HEAD 版 image_eval 同口径）")

    tf_train = transforms.Compose([
        transforms.Resize(256), transforms.RandomCrop(224),
        transforms.RandomHorizontalFlip(), transforms.ToTensor(),
        transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
    ])
    tf_test = transforms.Compose([
        transforms.Resize(256), transforms.CenterCrop(224), transforms.ToTensor(),
        transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
    ])

    class ImgDS(Dataset):
        def __init__(self, data, tf):
            self.data, self.tf = data, tf

        def __len__(self):
            return len(self.data)

        def __getitem__(self, i):
            fp, y = self.data[i]
            return self.tf(Image.open(fp).convert("RGB")), y

    # DataLoader 的洗牌也要固定 generator，否则 num_workers/全局 RNG 仍会漂移
    g = torch.Generator()
    g.manual_seed(args.seed)
    train_loader = DataLoader(ImgDS(train, tf_train), batch_size=args.batch_size,
                              shuffle=True, generator=g, num_workers=0)
    test_loader = DataLoader(ImgDS(test, tf_test), batch_size=args.batch_size,
                             shuffle=False, num_workers=0)

    device = "cuda" if torch.cuda.is_available() else "cpu"
    runs = []
    for run in range(1, args.repeat + 1):
        # 每次重跑都重置全部随机源，模拟"从零开始的独立跑动"
        setup_determinism(seed=args.seed, num_threads=args.num_threads)
        g.manual_seed(args.seed)

        model = models.mobilenet_v3_small(weights="IMAGENET1K_V1")
        model.classifier[-1] = nn.Linear(model.classifier[-1].in_features, len(labels))
        model.to(device)
        criterion = nn.CrossEntropyLoss()
        optimizer = torch.optim.Adam(model.parameters(), lr=args.lr)

        t0 = time.perf_counter()
        curve = []
        for epoch in range(args.epochs):
            model.train()
            tot = cor = 0
            for x, y in train_loader:
                x, y = x.to(device), y.to(device)
                optimizer.zero_grad()
                out = model(x)
                criterion(out, y).backward()
                optimizer.step()
                tot += y.size(0)
                cor += (out.max(1)[1] == y).sum().item()
            train_acc = round(cor / tot * 100, 2)

            model.eval()
            correct = total = rejected = 0
            lat = 0.0
            with torch.no_grad():
                for x, y in test_loader:
                    x, y = x.to(device), y.to(device)
                    tl = time.perf_counter()
                    probs, pred = torch.softmax(model(x), dim=1).max(1)
                    lat += time.perf_counter() - tl
                    for j in range(y.size(0)):
                        total += 1
                        # 与 image_eval 同口径：低于阈值的拒识样本计入分母但不算正确
                        if probs[j].item() < args.reject_threshold:
                            rejected += 1
                        elif y[j].item() == pred[j].item():
                            correct += 1
            test_acc = round(correct / total * 100, 2) if total else 0.0
            curve.append({"epoch": epoch + 1, "train_acc": train_acc,
                          "test_acc": test_acc, "rejected": rejected})
            print(f"  run{run} epoch {epoch + 1}/{args.epochs} "
                  f"train={train_acc:.2f}% test={test_acc:.2f}%", flush=True)

        train_sec = time.perf_counter() - t0
        runs.append({
            "run": run,
            "overall_accuracy": curve[-1]["test_acc"],
            "pass_target_80": curve[-1]["test_acc"] >= 80.0,
            "curve": curve,
            "train_time_s": round(train_sec, 1),
            "avg_inference_latency_s": round(lat / total, 4) if total else 0,
            "avg_inference_latency": format_latency(lat / total) if total else "-",
        })

    accs = [r["overall_accuracy"] for r in runs]
    spread = round(max(accs) - min(accs), 2)
    mean = round(sum(accs) / len(accs), 2) if accs else 0.0

    print(f"\n=== 可复现性验证（{args.repeat} 次同配置跑动）===")
    for r in runs:
        print(f"  run{r['run']}: {r['overall_accuracy']}% "
              f"({'PASS' if r['pass_target_80'] else 'FAIL'}) "
              f"耗时 {r['train_time_s']}s")
    print(f"  均值 {mean}% | 极差 {spread}pp | 各次: {accs}")
    if spread == 0:
        print("  ✅ 方差已消除：同配置重复跑得到完全相同的指标")
    else:
        print(f"  ⚠️ 仍有 {spread}pp 方差：存在未覆盖的随机源"
              f"（当前 num_threads={args.num_threads}）")

    report = {
        "module": "image_repro",
        "script": "evaluation/image_eval_repro.py",
        "split": "random_shuffle_seed42(HEAD版image_eval同口径,非分层)",
        "classes": len(labels),
        "train_samples": len(train),
        "test_samples": len(test),
        "epochs": args.epochs,
        "repeat": args.repeat,
        "seed": args.seed,
        "num_threads": args.num_threads,
        "reject_threshold": args.reject_threshold,
        "device": device,
        "determinism": det,
        "repro_doc": REPRO_DOC,
        "accuracies": accs,
        "mean_accuracy": mean,
        "spread_pp": spread,
        "variance_eliminated": spread == 0,
        "overall_accuracy": mean,
        "pass_target_80": mean >= 80.0,
        "documented_value": 90.06,
        "documented_value_reproduced": any(abs(a - 90.06) < 0.8 for a in accs),
        "runs": runs,
        "environment": environment_fingerprint(),
        "note": ("image_eval.py 未固定线程数与确定性算法，同配置三次实测 "
                 "74.65/77.99/83.37%（跨度 8.72pp，跨越 PASS/FAIL 边界）。"
                 "本脚本用 evaluation.repro 固定随机源后重跑，用于验证方差是否消除，"
                 "并为图像指标提供带环境指纹的可复现依据。"),
    }
    out = write_report(report, args.report_dir, "image_repro_report")
    print(f"\n[repro] 报告已写入: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
