"""图像识别评测:基于 MobileNetV3-small 迁移学习,评估病虫害分类准确率。

贪method: 从 PlantVillage + PlantDoc 的 L1 标注样本训练/测试。
  - 仅选用样本数 >= min_samples_per_class 的 crop+disease 类别
  - 默认 PlantVillage 训练、PlantDoc 独立测试，并排除跨集合重复文件/标注组
  - MobileNetV3-small 预训练权重 → 替换分类头 → 微调
指标:
  - overall_accuracy(要求 >= 80%)
  - per-class accuracy
  - confusion matrix(保存 top 主要类别)
用法:
  python -m evaluation.image_eval --epochs 3 --max-per-class 300
"""
import argparse
import hashlib
import json
import os
import random
import sys
import time
from collections import Counter, defaultdict

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend")))

from evaluation.common import write_report, format_latency  # noqa: E402

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def load_manifests():
    rows = []
    for ds in ["plantvillage", "plantdoc"]:
        p = os.path.join(PROJECT_ROOT, "datasets", "images", "manifests", f"{ds}_manifest.jsonl")
        if not os.path.exists(p):
            print(f"[warn] 缺少清单 {p}")
            continue
        with open(p, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                rows.append(json.loads(line))
    return rows


def build_dataset(rows, min_samples=120, max_per_class=400):
    """按 crop+disease 分组,过滤样本过少的类,返回 类名→样本列表。"""
    groups = defaultdict(list)
    for r in rows:
        if r.get("verification", 0) == 0:
            continue  # 仅用 L1/L2 标注
        label = f"{r.get('crop','')}|{r.get('disease','')}"
        if not r.get("crop") or not r.get("disease"):
            continue
        groups[label].append(r)
    out = {}
    for label, items in groups.items():
        if len(items) >= min_samples:
            random.seed(42)
            random.shuffle(items)
            out[label] = items[:max_per_class]
    return out


def split_by_source(rows, test_source, root=PROJECT_ROOT):
    """Hold out an entire source; remove train duplicates of held-out files/groups."""
    train, test = [], []
    for row in rows:
        if not row.get("verification") or not row.get("crop") or not row.get("disease"):
            continue
        if not row.get("source_dataset"):
            raise ValueError("有效图像必须标记source_dataset，以便隔离来源")
        path = os.path.join(root, row["image_path"].replace("\\", "/"))
        if not os.path.isfile(path):
            continue
        digest = hashlib.sha256()
        with open(path, "rb") as source:
            for block in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(block)
        entry = dict(row, content_sha256=digest.hexdigest())
        (test if row.get("source_dataset") == test_source else train).append(entry)
    hashes = {row["content_sha256"] for row in test}
    group_keys = ("plant_id", "capture_group", "duplicate_group")
    heldout_groups = {(key, str(row[key])) for row in test for key in group_keys if row.get(key)}
    clean_train = [row for row in train if row["content_sha256"] not in hashes
                   and not any((key, str(row[key])) in heldout_groups
                               for key in group_keys if row.get(key))]
    if not clean_train or not test:
        raise ValueError("独立来源划分后训练集或测试集为空；请提供两个有效来源")
    return clean_train, test, len(train) - len(clean_train)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--epochs", type=int, default=3)
    ap.add_argument("--min-samples", type=int, default=120)
    ap.add_argument("--max-per-class", type=int, default=400)
    ap.add_argument("--test-source", default="plantdoc", help="整个来源只用于测试，默认plantdoc")
    ap.add_argument("--reject-threshold", type=float, default=0.5)
    ap.add_argument("--batch-size", type=int, default=32)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--report-dir", default=os.path.join(os.path.dirname(__file__), "reports"))
    args = ap.parse_args()
    if not 0 <= args.reject_threshold <= 1:
        ap.error("reject-threshold必须在0和1之间")

    try:
        import torch
        import torch.nn as nn
        from torch.utils.data import Dataset, DataLoader
        from torchvision import models, transforms
        from PIL import Image
    except ImportError as e:
        print(f"[image] 缺少依赖: {e}")
        return 1

    print("[image] 加载清单 ...")
    torch.manual_seed(42)
    rows = load_manifests()
    train_rows, test_rows, duplicates_removed = split_by_source(rows, args.test_source)
    groups = build_dataset(train_rows, args.min_samples, args.max_per_class)
    labels = sorted(groups.keys())
    label2idx = {l: i for i, l in enumerate(labels)}
    print(f"[image] 有效类别(样本>={args.min_samples}): {len(labels)}")

    if len(labels) < 2:
        print("[image] 类别过少,无法评测")
        return 1

    # 汇总样本
    train = []  # (path, label_idx)
    for label, items in groups.items():
        for r in items:
            fp = os.path.join(PROJECT_ROOT, r["image_path"].replace("\\", "/"))
            if os.path.exists(fp):
                train.append((fp, label2idx[label]))
    test = [(os.path.join(PROJECT_ROOT, row["image_path"].replace("\\", "/")),
             label2idx.get(f"{row['crop']}|{row['disease']}", -1)) for row in test_rows]
    print(f"[image] 独立来源 {args.test_source} / 训练 {len(train)} / 测试 {len(test)}")

    tf_train = transforms.Compose([
        transforms.Resize(256), transforms.RandomCrop(224),
        transforms.RandomHorizontalFlip(),
        transforms.ToTensor(),
        transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
    ])
    tf_test = transforms.Compose([
        transforms.Resize(256), transforms.CenterCrop(224),
        transforms.ToTensor(),
        transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
    ])

    class ImgDS(Dataset):
        def __init__(self, data, tf):
            self.data = data
            self.tf = tf
        def __len__(self):
            return len(self.data)
        def __getitem__(self, i):
            fp, y = self.data[i]
            img = Image.open(fp).convert("RGB")
            return self.tf(img), y

    train_ds = ImgDS(train, tf_train)
    test_ds = ImgDS(test, tf_test)
    train_loader = DataLoader(train_ds, batch_size=args.batch_size, shuffle=True)
    test_loader = DataLoader(test_ds, batch_size=args.batch_size, shuffle=False)

    print("[image] 加载 MobileNetV3-small 预训练模型 ...")
    model = models.mobilenet_v3_small(weights="IMAGENET1K_V1")
    in_f = model.classifier[-1].in_features
    model.classifier[-1] = nn.Linear(in_f, len(labels))
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model.to(device)
    print(f"[image] device: {device}")

    criterion = nn.CrossEntropyLoss()
    optimizer = torch.optim.Adam(model.parameters(), lr=args.lr)

    train_t0 = time.perf_counter()
    for epoch in range(args.epochs):
        model.train()
        total, correct = 0, 0
        for x, y in train_loader:
            x, y = x.to(device), y.to(device)
            optimizer.zero_grad()
            out = model(x)
            loss = criterion(out, y)
            loss.backward()
            optimizer.step()
            _, pred = out.max(1)
            total += y.size(0)
            correct += (pred == y).sum().item()
        acc = correct / total * 100
        print(f"  epoch {epoch+1}/{args.epochs}  train_acc={acc:.2f}%")
    train_sec = time.perf_counter() - train_t0

    # 评测
    model.eval()
    correct, total = 0, 0
    perclass = defaultdict(lambda: [0, 0])
    conf = defaultdict(Counter)
    lat_sum = 0.0
    n_inf = 0
    unknown_total, unknown_rejected, known_rejected = 0, 0, 0
    with torch.no_grad():
        for x, y in test_loader:
            x, y = x.to(device), y.to(device)
            t0 = time.perf_counter()
            out = model(x)
            lat_sum += time.perf_counter() - t0
            n_inf += x.size(0)
            probabilities, pred = torch.softmax(out, dim=1).max(1)
            for j in range(y.size(0)):
                yy, pp = y[j].item(), pred[j].item()
                rejected = probabilities[j].item() < args.reject_threshold
                if yy == -1:
                    unknown_total += 1
                    unknown_rejected += int(rejected)
                    continue
                known_rejected += int(rejected)
                total += 1
                perclass[yy][1] += 1
                conf[yy][pp] += 1
                if yy == pp and not rejected:
                    correct += 1
                    perclass[yy][0] += 1

    overall = correct / total * 100 if total else 0
    per_class_report = []
    for li, lname in enumerate(labels):
        tp, n = perclass[li]
        per_class_report.append({
            "class": lname,
            "samples": n,
            "accuracy": round(tp / n * 100, 2) if n else 0,
        })
    per_class_report.sort(key=lambda x: -x["accuracy"])

    report = {
        "module": "image",
        "evaluation_scope": "trained_classifier_source_holdout_not_deployed_pipeline",
        "split": "source_holdout",
        "test_source": args.test_source,
        "cross_split_duplicates_removed": duplicates_removed,
        "healthy_classes_included": any(label.endswith("|健康") for label in labels),
        "healthy_test_samples": sum(row["disease"] == "健康" for row in test_rows),
        "known_test_samples": total,
        "accuracy_scope": "known_classes_after_rejection",
        "train_sources": sorted({row["source_dataset"] for items in groups.values() for row in items}),
        "split_fingerprint": hashlib.sha256(json.dumps({
            "train": sorted((row["image_path"], row["content_sha256"]) for items in groups.values() for row in items),
            "test": sorted((row["image_path"], row["content_sha256"]) for row in test_rows),
        }, sort_keys=True).encode()).hexdigest(),
        "unknown_samples": unknown_total,
        "unknown_rejection_rate": round(unknown_rejected / unknown_total * 100, 2) if unknown_total else None,
        "unknown_rejection_verified": unknown_total > 0,
        "known_rejected": known_rejected,
        "reject_threshold": args.reject_threshold,
        "classes": len(labels),
        "train_samples": len(train),
        "test_samples": len(test),
        "epochs": args.epochs,
        "device": device,
        "overall_accuracy": round(overall, 2),
        "pass_target_80": overall >= 80.0,
        "avg_inference_latency_s": round(lat_sum / n_inf, 4) if n_inf else 0,
        "avg_inference_latency": format_latency(lat_sum / n_inf) if n_inf else "-",
        "train_time_s": round(train_sec, 2),
        "per_class": per_class_report,
    }
    out = write_report(report, args.report_dir, "image_report")
    print(f"\n=== 图像识别结果 ===")
    print(f"  总体准确率: {overall:.2f}% (目标 >=80%) -> "
          f"{'PASS(达标)' if overall >= 80 else 'FAIL(未达标)'}")
    print(f"  测试样本: {total} | 类别: {len(labels)} | 设备: {device}")
    print(f"  平均推理延迟: {format_latency(lat_sum / n_inf) if n_inf else '-'}")
    print(f"  训练耗时: {train_sec:.1f}s")
    print(f"[image] 报告已写入: {out}")


if __name__ == "__main__":
    sys.exit(main())
