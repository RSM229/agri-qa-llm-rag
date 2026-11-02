#!/usr/bin/env python3
"""MobileNetV3 病虫害图像分类训练脚本(多数据集支持)

支持的数据集:
  ip102   : IP102 害虫数据集 (75K+ 图, 102 类害虫), 标签取自 ip102_classes_cn.json
  pvpd    : PlantVillage + PlantDoc 叶片病害 (来自 manifests, 标签为 作物|病虫害)
  all     : 上述全部合并, 统一为 作物|病虫害 标签空间

训练产物保存到 backend/data/image_model/ 供后端 local_image.py 调用:
  - mobilenetv3_plant.pt   (state_dict)
  - labels.json            (类别列表)

用法:
    python train_mobilenet.py                        # 默认 ip102 训练
    python train_mobilenet.py --dataset pvpd         # PlantVillage+PlantDoc 训练
    python train_mobilenet.py --dataset all          # 全部合并训练
    python train_mobilenet.py --epochs 10            # 指定轮次
    python train_mobilenet.py --batch-size 64        # 指定 batch size
    python train_mobilenet.py --lr 0.001             # 指定学习率
    python train_mobilenet.py --eval                 # 仅评估已训练模型
"""
import argparse
import json
import os
import random
import sys
import time
from collections import defaultdict
from pathlib import Path

import torch
import torch.nn as nn
from torch.utils.data import Dataset, DataLoader
from torchvision import models, transforms
from PIL import Image

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
IP102_DIR = PROJECT_ROOT / "datasets" / "images" / "sources" / "ip102" / "classification"
CLASSES_CN_PATH = PROJECT_ROOT / "datasets" / "images" / "scripts" / "ip102_classes_cn.json"
MANIFEST_DIR = PROJECT_ROOT / "datasets" / "images" / "manifests"
MODEL_DIR = PROJECT_ROOT / "backend" / "data" / "image_model"
MODEL_PATH = MODEL_DIR / "mobilenetv3_plant.pt"
LABELS_PATH = MODEL_DIR / "labels.json"

# 后端推理使用同样的 crop|disease 标签格式, 需保持一致
DATASETS = ("ip102", "pvpd", "all")


def load_ip102_mapping():
    """加载 IP102 中文类名映射 -> {cls_id: '作物|中文名'}"""
    with open(CLASSES_CN_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)
    classes = data.get("classes", {})
    crop_map = data.get("_meta", {}).get("crop_map", {})
    mapping = {}
    for cls_id, info in classes.items():
        cn = info.get("cn", info.get("en", ""))
        crop_en = info.get("crop", "general")
        crop_cn = crop_map.get(crop_en, crop_en)
        label = f"{crop_cn}|{cn}"
        mapping[int(cls_id)] = label
    return mapping


def load_ip102_split(split_name, class_mapping, *, legacy_mapping=False):
    """加载 IP102 训练/验证/测试集, 返回 [(path, label)]."""
    split_dir = IP102_DIR / split_name
    samples = []
    if not split_dir.is_dir():
        return samples
    for cls_dir in sorted(split_dir.iterdir()):
        if not cls_dir.is_dir():
            continue
        try:
            cls_id = int(cls_dir.name)
        except ValueError:
            continue
        # classification folders and split lists are zero-based; classes.json is one-based.
        cls_id = cls_id if legacy_mapping else cls_id + 1
        if cls_id not in class_mapping:
            continue
        label = class_mapping[cls_id]
        for img_path in cls_dir.glob("*.jpg"):
            samples.append((str(img_path), label))
        for img_path in cls_dir.glob("*.png"):
            samples.append((str(img_path), label))
    return samples


def load_txt_split(ds_name, split_name):
    """从 IP102 提供的 train.txt / val.txt / test.txt 加载 (仅文件名, 路径需拼 ip102/classification)."""
    txt = IP102_DIR / f"{split_name}.txt"
    if not txt.exists():
        return None
    mapping = load_ip102_mapping()
    samples = []
    with open(txt, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            parts = line.split()
            if len(parts) < 2:
                continue
            rel = parts[0]
            cls_id = int(parts[1]) + 1
            if cls_id not in mapping:
                continue
            fp = IP102_DIR / rel
            if fp.exists():
                samples.append((str(fp), mapping[cls_id]))
    return samples


def load_manifest_samples(ds_names, max_per_label=300, min_per_label=80):
    """从 manifests 加载 PlantVillage/PlantDoc, 返回 [(path, label)]. 只保留 verification>=1 且非健康."""
    rows = []
    for ds in ds_names:
        p = MANIFEST_DIR / f"{ds}_manifest.jsonl"
        if not p.exists():
            continue
        with open(p, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    rows.append(json.loads(line))
    groups = defaultdict(list)
    for r in rows:
        if r.get("verification", 0) == 0:
            continue
        label = f"{r.get('crop', '')}|{r.get('disease', '')}"
        if not label or "|健康" in label:
            continue
        groups[label].append(r)
    valid_groups = {k: v[:max_per_label] for k, v in groups.items() if len(v) >= min_per_label}
    samples = []
    for label, items in valid_groups.items():
        for r in items:
            fp = PROJECT_ROOT / r["image_path"].replace("\\", "/")
            if fp.exists():
                samples.append((str(fp), label))
    return samples


def build_train_val(samples, val_ratio=0.1):
    """按标签分层划分训练/验证集."""
    by_label = defaultdict(list)
    for path, label in samples:
        by_label[label].append(path)
    train_data, val_data = [], []
    for label, paths in by_label.items():
        random.seed(42)
        random.shuffle(paths)
        n_val = max(1, int(len(paths) * val_ratio))
        val_paths = set(paths[:n_val])
        for p in paths:
            item = (p, label)
            if p in val_paths:
                val_data.append(item)
            else:
                train_data.append(item)
    return train_data, val_data


def load_data(dataset, max_samples):
    """按数据集选择加载数据. 返回 (train_samples, val_samples)."""
    if dataset == "ip102":
        class_mapping = load_ip102_mapping()
        print(f"  类别数: {len(class_mapping)}")
        train_samples = load_ip102_split("train", class_mapping)
        val_samples = load_ip102_split("val", class_mapping)
        test_samples = load_ip102_split("test", class_mapping)
        print(f"  IP102 训练集: {len(train_samples)} 验证集: {len(val_samples)} 测试集: {len(test_samples)}")
        return train_samples, val_samples, test_samples

    if dataset == "pvpd":
        ds_names = ["plantvillage", "plantdoc"]
        samples = load_manifest_samples(ds_names)
        print(f"  PlantVillage+PlantDoc 有效样本: {len(samples)}")
        train_samples, val_samples = build_train_val(samples)
        print(f"  划分后 训练集: {len(train_samples)} 验证集: {len(val_samples)}")
        return train_samples, val_samples, []

    if dataset == "all":
        # 合并 IP102 与 PlantVillage+PlantDoc, 统一 crop|disease 标签空间
        class_mapping = load_ip102_mapping()
        combined = load_ip102_split("train", class_mapping)
        combined += load_ip102_split("val", class_mapping)
        test_samples = load_ip102_split("test", class_mapping)
        print(f"  IP102(train+val): {len(combined)} 张, 测试集: {len(test_samples)} 张")
        combined += load_manifest_samples(["plantvillage", "plantdoc"])
        print(f"  合并后总样本: {len(combined)} 张")
        train_samples, val_samples = build_train_val(combined)
        print(f"  划分后 训练集: {len(train_samples)} 验证集: {len(val_samples)}")
        return train_samples, val_samples, test_samples

    raise ValueError(f"未知数据集: {dataset}, 可选 {DATASETS}")


class PlantDataset(Dataset):
    def __init__(self, samples, label2idx, transform=None):
        self.samples = samples
        self.label2idx = label2idx
        self.transform = transform

    def __len__(self):
        return len(self.samples)

    def __getitem__(self, idx):
        path, label = self.samples[idx]
        img = Image.open(path).convert("RGB")
        if self.transform:
            img = self.transform(img)
        return img, self.label2idx[label]


def train(args):
    print("=" * 60)
    print(f"MobileNetV3 病虫害图像分类训练  数据集: {args.dataset}")
    print("=" * 60)

    device = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"设备: {device}")
    print(f"PyTorch: {torch.__version__}")

    if torch.cuda.is_available():
        print(f"GPU: {torch.cuda.get_device_name(0)}")
        print(f"显存: {torch.cuda.get_device_properties(0).total_mem / 1024**3:.1f} GB")
    else:
        print("[WARN] CPU 模式，训练会较慢")

    print()

    # 加载数据
    print("加载数据...")
    train_samples, val_samples, test_samples = load_data(args.dataset, args.max_samples)

    if len(train_samples) == 0:
        print("[ERROR] 训练集为空，请检查数据路径")
        return False

    # CPU 子采样
    rebuild_val = False
    if args.max_samples > 0 and len(train_samples) > args.max_samples:
        random.seed(42)
        train_samples = random.sample(train_samples, args.max_samples)
        if args.dataset in ("pvpd", "all"):
            # 子采样后需要按原划分重建验证集, 这里直接从训练集里再切
            m = int(len(train_samples) * 0.1)
            val_samples = train_samples[:m]
            train_samples = train_samples[m:]
        print(f"  [CPU模式] 训练集子采样至: {len(train_samples)} 张, 验证集 {len(val_samples)} 张")
    elif args.max_samples > 0 and len(val_samples) > args.max_samples // 5:
        random.seed(42)
        val_samples = random.sample(val_samples, args.max_samples // 5)
        print(f"  [CPU模式] 验证集子采样至: {len(val_samples)} 张")

    # 统计类别分布
    label_counts = defaultdict(int)
    for _, l in train_samples:
        label_counts[l] += 1

    print(f"\n类别分布 (前10类):")
    for label, count in sorted(label_counts.items(), key=lambda x: -x[1])[:10]:
        print(f"  {label}: {count}")

    # 构建标签映射: 用 train+val+test 的并集, 避免 val/test 出现训练集缺失类别而 KeyError
    all_label_set = set(s[1] for s in train_samples)
    all_label_set |= {s[1] for s in val_samples}
    all_label_set |= {s[1] for s in test_samples}
    all_labels = sorted(all_label_set)
    label2idx = {l: i for i, l in enumerate(all_labels)}
    num_classes = len(all_labels)
    print(f"\n有效类别数: {num_classes}")

    # 数据增强
    train_transform = transforms.Compose([
        transforms.Resize(256),
        transforms.RandomCrop(224),
        transforms.RandomHorizontalFlip(),
        transforms.ColorJitter(brightness=0.2, contrast=0.2, saturation=0.2),
        transforms.ToTensor(),
        transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
    ])

    val_transform = transforms.Compose([
        transforms.Resize(256),
        transforms.CenterCrop(224),
        transforms.ToTensor(),
        transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
    ])

    # 创建数据集
    train_ds = PlantDataset(train_samples, label2idx, train_transform)
    val_ds = PlantDataset(val_samples, label2idx, val_transform)

    train_loader = DataLoader(
        train_ds, batch_size=args.batch_size, shuffle=True,
        num_workers=args.num_workers, pin_memory=(device == "cuda"),
    )
    val_loader = DataLoader(
        val_ds, batch_size=args.batch_size * 2, shuffle=False,
        num_workers=args.num_workers, pin_memory=(device == "cuda"),
    )

    # 构建模型
    model_name = "mobilenet_v3_small" if args.model == "small" else "mobilenet_v3_large"
    print(f"\n构建 {model_name} (预训练 ImageNet)...")
    model = models.mobilenet_v3_small(weights="IMAGENET1K_V1") if args.model == "small" \
        else models.mobilenet_v3_large(weights="IMAGENET1K_V1")
    in_f = model.classifier[-1].in_features
    model.classifier[-1] = nn.Linear(in_f, num_classes)
    model.to(device)

    param_count = sum(p.numel() for p in model.parameters()) / 1e6
    print(f"  参数量: {param_count:.1f}M")

    # 优化器
    criterion = nn.CrossEntropyLoss()
    optimizer = torch.optim.Adam(model.parameters(), lr=args.lr, weight_decay=1e-4)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=args.epochs)

    # 训练
    print(f"\n开始训练 ({args.epochs} 轮, batch_size={args.batch_size})")
    print("-" * 60)

    best_val_acc = 0.0
    best_epoch = 0
    start_time = time.time()

    for epoch in range(args.epochs):
        epoch_start = time.time()

        # 训练
        model.train()
        train_loss = 0.0
        train_correct = 0
        train_total = 0

        for batch_idx, (images, labels) in enumerate(train_loader):
            images, labels = images.to(device), labels.to(device)

            optimizer.zero_grad()
            outputs = model(images)
            loss = criterion(outputs, labels)
            loss.backward()
            optimizer.step()

            train_loss += loss.item() * images.size(0)
            _, predicted = outputs.max(1)
            train_correct += predicted.eq(labels).sum().item()
            train_total += labels.size(0)

            if (batch_idx + 1) % 50 == 0:
                print(f"  batch {batch_idx+1}/{len(train_loader)} "
                      f"loss={loss.item():.4f}")

        train_loss /= train_total
        train_acc = train_correct / train_total * 100

        # 验证
        model.eval()
        val_loss = 0.0
        val_correct = 0
        val_total = 0

        with torch.no_grad():
            for images, labels in val_loader:
                images, labels = images.to(device), labels.to(device)
                outputs = model(images)
                loss = criterion(outputs, labels)
                val_loss += loss.item() * images.size(0)
                _, predicted = outputs.max(1)
                val_correct += predicted.eq(labels).sum().item()
                val_total += labels.size(0)

        val_loss /= val_total
        val_acc = val_correct / val_total * 100

        scheduler.step()

        epoch_time = time.time() - epoch_start
        lr = optimizer.param_groups[0]["lr"]

        print(f"Epoch {epoch+1}/{args.epochs} ({epoch_time:.0f}s) "
              f"lr={lr:.6f}")
        print(f"  Train: loss={train_loss:.4f} acc={train_acc:.1f}%")
        print(f"  Val:   loss={val_loss:.4f} acc={val_acc:.1f}%")

        # 保存最佳模型
        if val_acc > best_val_acc:
            best_val_acc = val_acc
            best_epoch = epoch + 1
            MODEL_DIR.mkdir(parents=True, exist_ok=True)
            torch.save(model.cpu().state_dict(), MODEL_PATH)
            model.to(device)
            print(f"  ✓ 保存最佳模型 (val_acc={val_acc:.1f}%)")

        print()

    total_time = time.time() - start_time
    print("=" * 60)
    print(f"训练完成! 总耗时: {total_time/60:.1f} 分钟")
    print(f"最佳验证准确率: {best_val_acc:.1f}% (epoch {best_epoch})")
    print(f"模型保存至: {MODEL_PATH}")

    # 保存标签
    labels_list = [all_labels[i] for i in range(num_classes)]
    with open(LABELS_PATH, "w", encoding="utf-8") as f:
        json.dump(labels_list, f, ensure_ascii=False, indent=2)
    print(f"标签保存至: {LABELS_PATH}")

    # 测试集评估(仅 ip102 有独立测试集)
    if test_samples and args.dataset == "ip102":
        print(f"\n测试集评估...")
        model.cpu()
        test_ds = PlantDataset(test_samples, label2idx, val_transform)
        test_loader = DataLoader(test_ds, batch_size=128, shuffle=False)

        model.eval()
        test_correct = 0
        test_total = 0

        with torch.no_grad():
            for images, labels in test_loader:
                outputs = model(images)
                _, predicted = outputs.max(1)
                test_correct += predicted.eq(labels).sum().item()
                test_total += labels.size(0)

        test_acc = test_correct / test_total * 100
        print(f"测试集准确率: {test_acc:.1f}%")

    return True


def evaluate(args):
    """评估已训练模型。"""
    if not MODEL_PATH.exists():
        print(f"[X] 模型文件不存在: {MODEL_PATH}")
        return False

    with open(LABELS_PATH, "r", encoding="utf-8") as f:
        labels = json.load(f)

    print(f"模型: {MODEL_PATH}")
    print(f"类别数: {len(labels)}")

    device = "cuda" if torch.cuda.is_available() else "cpu"

    model = models.mobilenet_v3_small(weights=None)
    in_f = model.classifier[-1].in_features
    model.classifier[-1] = nn.Linear(in_f, len(labels))

    state = torch.load(MODEL_PATH, map_location=device, weights_only=True)
    model.load_state_dict(state)
    model.to(device)
    model.eval()

    # 用与训练一致的数据源评估
    class_mapping = load_ip102_mapping()
    test_samples = load_ip102_split("test", class_mapping)

    label2idx = {}
    for i, l in enumerate(labels):
        label2idx[l] = i

    val_transform = transforms.Compose([
        transforms.Resize(256),
        transforms.CenterCrop(224),
        transforms.ToTensor(),
        transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
    ])

    test_ds = PlantDataset(test_samples, label2idx, val_transform)
    test_loader = DataLoader(test_ds, batch_size=128, shuffle=False)

    correct = 0
    total = 0
    class_correct = defaultdict(int)
    class_total = defaultdict(int)

    with torch.no_grad():
        for images, lbl_indices in test_loader:
            images = images.to(device)
            outputs = model(images)
            _, predicted = outputs.max(1)

            for pred, true in zip(predicted.cpu().numpy(), lbl_indices.numpy()):
                total += 1
                class_total[labels[true]] += 1
                if pred == true:
                    correct += 1
                    class_correct[labels[true]] += 1

    print(f"\n总准确率: {correct}/{total} = {correct/total*100:.1f}%")

    print(f"\n各类别准确率 (前20类):")
    accs = []
    for label in labels:
        if class_total[label] > 0:
            acc = class_correct[label] / class_total[label] * 100
            accs.append((label, acc, class_total[label]))

    accs.sort(key=lambda x: -x[1])
    for label, acc, cnt in accs[:20]:
        print(f"  {label}: {acc:.1f}% ({cnt}张)")

    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="MobileNetV3 病虫害分类训练(多数据集)")
    parser.add_argument("--dataset", choices=DATASETS, default="ip102",
                        help="数据集: ip102 / pvpd(PlantVillage+PlantDoc) / all (默认 ip102)")
    parser.add_argument("--model", choices=("small", "large"), default="small",
                        help="模型: small / large (默认 small)")
    parser.add_argument("--epochs", type=int, default=5, help="训练轮次 (默认 5)")
    parser.add_argument("--batch-size", type=int, default=32, help="batch size (默认 32)")
    parser.add_argument("--lr", type=float, default=1e-3, help="学习率 (默认 0.001)")
    parser.add_argument("--num-workers", type=int, default=0, help="数据加载线程数 (Windows 建议 0)")
    parser.add_argument("--max-samples", type=int, default=0, help="每 epoch 最大样本数 (0=全量, CPU 建议 5000)")
    parser.add_argument("--eval", action="store_true", help="仅评估已训练模型")
    args = parser.parse_args()

    if args.eval:
        evaluate(args)
    else:
        train(args)
