"""强化版图像分类训练：针对已部署权重的**过拟合**根因做系统修正。

背景（2026-10-30 实测）
----------------------
线上权重 ``mobilenetv3_plant.pt``（MobileNetV3-Small, 117 类）在 IP102 test 上
micro 68.82% / macro 61.07%，未达 80% 目标。逐类与逐划分分析定位到根因：

======================  ==========  ==========  ==========
划分                    每类20张    口径说明    是否被训练过
======================  ==========  ==========  ==========
IP102 **train**        89.70%     训练内      是
IP102 **val**          89.76%     训练内      **是**（train+val 合并训练）
IP102 **test**         60.84%     泛化        否
======================  ==========  ==========  ==========

train→test 落差 **28.9 个百分点**，是典型过拟合，而非单纯的长尾或类间歧义。
（先前按逐类相关系数 0.32 判断"长尾为主"是**误判**：长尾类与过拟合类高度重叠。）

原训练配方的问题（``backend/scripts/train_mobilenet.py``）
- 增广只有 ``Resize(256) + RandomCrop(224)``：无翻转、无颜色抖动、无遮挡模拟
- 无 label smoothing、无 mixup/cutmix
- ``--dataset all`` 时 **train 与 val 合并**训练，导致 val 不可作为泛化指标
- 按样本量自然分布采样，长尾类每轮见到的次数过少
- 以 accuracy 选 best，长尾类权重被大类淹没

本脚本的修正
------------
1. **留出集来自 train 内部**（按类 8%），官方 val 因并入训练而不再使用，
   杜绝"用训练过的数据当验证集"的自我欺骗。
2. **强增广**：RandomResizedCrop(0.6~1.0) + 水平翻转 + RandAugment + RandomErasing，
   直接压过拟合。
3. **label smoothing 0.1** + **AdamW(wd=0.05)** + cosine + warmup。
4. **长尾重采样**：WeightedRandomSampler，权重 ∝ 1/√(类样本数)。
5. **按 macro 选 best**（长尾与真实水平都由 macro 反映）。
6. 可选 **288 分辨率** 与 **efficientnetv2-s** 骨干（小病害细节 + 更强特征）。
7. ``--max-steps`` 便于在 CPU 上做小规模试跑与流水线验证。

用法
----
    # CPU 试跑（验证流程，10 分钟内出结果）
    python backend/scripts/train_mobilenet_v2.py --max-steps 60 --arch mobilenetv3_small --out-dir outputs/retrain/dryrun
    # 正式训练（过夜）
    python backend/scripts/train_mobilenet_v2.py --arch mobilenetv3_small --epochs 30 --out-dir outputs/retrain/mbv3
    # 换骨干 + 更高分辨率
    python backend/scripts/train_mobilenet_v2.py --arch efficientnetv2_s --res 288 --epochs 30 --out-dir outputs/retrain/effv2s288

注意：本脚本**不**改动线上权重；产物写入 ``--out-dir``，
只有在 IP102 test 上实测超过当前水平后，才可替换 ``backend/data/image_model/``。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import time
from collections import defaultdict
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent


def _detect_root(start: Path) -> Path:
    for cand in [start] + list(start.parents):
        if (cand / "datasets" / "images").is_dir() and (
            (cand / "backend" / "app").is_dir() or (cand / "app" / "routers").is_dir()
        ):
            return cand
    return start.parent.parent


_ROOT = _detect_root(_SCRIPT_DIR)
import sys  # noqa: E402

sys.path.insert(0, str(_ROOT))
sys.path.insert(0, str(_SCRIPT_DIR))

from train_mobilenet import (  # noqa: E402
    load_ip102_mapping,
    load_ip102_split,
    load_manifest_samples,
)


# --------------------------------------------------------------------------- 数据
def split_holdout(items, holdout_ratio: float, seed: int):
    """按类从训练集内部切出 holdout（每类至少留 1 张，比例不足则留 1）。

    官方 val 已并入训练（见模块文档），故验证集必须来自 train 内部，
    否则「验证准确率」只是训练集上的回读，不能反映泛化。
    """
    rng = random.Random(seed)
    by_label = defaultdict(list)
    for it in items:
        by_label[it[1]].append(it)
    train_part, holdout = [], []
    for label in sorted(by_label):
        group = list(by_label[label])
        rng.shuffle(group)
        n_hold = max(1, int(round(len(group) * holdout_ratio)))
        n_hold = min(n_hold, max(1, len(group) - 1))  # 至少保留 1 张训练样本
        holdout.extend(group[:n_hold])
        train_part.extend(group[n_hold:])
    return train_part, holdout


def build_transforms(res: int, train: bool, scale_min: float = 0.6, scale_max: float = 1.0):
    from torchvision import transforms

    normalize = transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225])
    if train:
        return transforms.Compose([
            transforms.RandomResizedCrop(res, scale=(scale_min, scale_max)),
            transforms.RandomHorizontalFlip(),
            transforms.RandAugment(num_ops=2, magnitude=9),
            transforms.ToTensor(),
            normalize,
            transforms.RandomErasing(p=0.25, scale=(0.02, 0.15)),
        ])
    return transforms.Compose([
        transforms.Resize(int(res * 1.15)),
        transforms.CenterCrop(res),
        transforms.ToTensor(),
        normalize,
    ])


# --------------------------------------------------------------------------- 评测
def evaluate(model, loader, device, num_classes) -> dict:
    import torch

    model.eval()
    total_by, correct_by = defaultdict(int), defaultdict(int)
    with torch.no_grad():
        for xb, yb in loader:
            xb = xb.to(device)
            logits = model(xb)
            pred = logits.argmax(dim=1).cpu().numpy()
            y = yb.numpy()
            for t, p in zip(y, pred):
                total_by[int(t)] += 1
                if int(t) == int(p):
                    correct_by[int(t)] += 1
    total = sum(total_by.values())
    correct = sum(correct_by.values())
    micro = correct / total if total else 0.0
    ratios = [correct_by[c] / total_by[c] for c in total_by if total_by[c] > 0]
    macro = sum(ratios) / len(ratios) if ratios else 0.0
    model.train()
    return {"micro": round(micro * 100, 2), "macro": round(macro * 100, 2),
            "correct": correct, "total": total}


# --------------------------------------------------------------------------- 主流程
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", default="all", choices=["ip102", "pvpd", "all"])
    ap.add_argument("--arch", default="mobilenetv3_small",
                    choices=["mobilenetv3_small", "mobilenetv3_large", "efficientnetv2_s"])
    ap.add_argument("--res", type=int, default=224)
    ap.add_argument("--epochs", type=int, default=30)
    ap.add_argument("--batch-size", type=int, default=64)
    ap.add_argument("--lr", type=float, default=3e-4)
    ap.add_argument("--weight-decay", type=float, default=0.05)
    ap.add_argument("--label-smoothing", type=float, default=0.1)
    ap.add_argument("--warmup-epochs", type=float, default=1.0)
    ap.add_argument("--holdout-ratio", type=float, default=0.08)
    ap.add_argument("--max-steps", type=int, default=0, help=">0 则按步数截断（CPU 试跑用）")
    ap.add_argument("--scale-min", type=float, default=0.6, help="RandomResizedCrop 下限")
    ap.add_argument("--scale-max", type=float, default=1.0)
    ap.add_argument("--freeze-features", action="store_true",
                    help="冻结骨干只训分类头：CPU 上每步快数倍，用于过夜微调")
    ap.add_argument("--train-last-blocks", type=int, default=0,
                    help="解冻骨干最后 N 个 stage（0=不额外解冻）")
    ap.add_argument("--limit-train-samples", type=int, default=0,
                    help=">0 则随机截断训练样本（CPU 时间预算用）")
    ap.add_argument("--threads", type=int, default=12)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out-dir", default="outputs/retrain/v2")
    ap.add_argument('--reviewed-data', default='', help='Extracted reviewed image export; held-out images never enter training')
    ap.add_argument("--resume-from", default="",
                    help="从 latest.pt 续训（含模型/优化器/轮次/历史），用于中途停机后续跑")
    args = ap.parse_args()

    try:
        import torch
        import torch.nn as nn
        from torch.utils.data import DataLoader, Dataset, WeightedRandomSampler
        from torchvision import models
    except ImportError as exc:
        print(f"[v2] 缺少依赖: {exc}")
        return 1

    torch.set_num_threads(max(1, args.threads))
    random.seed(args.seed)
    torch.manual_seed(args.seed)

    out_dir = _ROOT / args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    mapping = load_ip102_mapping()
    items = list(load_ip102_split("train", mapping))          # 仅用官方 train（val 已并入训练）
    print(f"[v2] IP102 train: {len(items)} 张")
    if args.dataset in ("pvpd", "all"):
        pv = load_manifest_samples(["plantvillage", "plantdoc"])
        items += pv
        print(f"[v2] + PlantVillage/PlantDoc: {len(pv)} 张 -> 合计 {len(items)} 张")

    # ---- 续训时以 checkpoint 的标签集为准 ----
    # 语料可能因去重/manifest 更新而变动类别数（实测出现过 117 -> 118），
    # 若沿用当前标签集会导致输出层维度不匹配、权重无法载入。
    _ck_labels = None
    if args.resume_from:
        _rp = Path(args.resume_from)
        if not _rp.is_absolute():
            _rp = _ROOT / _rp
        if _rp.exists():
            _probe = torch.load(_rp, map_location="cpu", weights_only=False)
            _ck_labels = _probe.get("labels")
            if _ck_labels:
                _keep = set(_ck_labels)
                _before = len(items)
                items = [(p, l) for p, l in items if l in _keep]
                print(f"[v2] 续训采用 checkpoint 标签集（{len(_ck_labels)} 类），"
                      f"语料过滤 {_before} -> {len(items)} 张")
    reviewed = {'train': [], 'val': [], 'test': []}
    if args.reviewed_data:
        from reviewed_data import load_reviewed_images, reject_reference_test_leakage
        reviewed = load_reviewed_images(args.reviewed_data)
        reject_reference_test_leakage(reviewed, load_ip102_split('test', mapping))
        items += reviewed['train']
        known = {label for _, label in items}
        if {label for _, label in reviewed['val'] + reviewed['test']} - known:
            raise ValueError('Reviewed validation/test has classes without training examples')
        print(f"[v2] reviewed data: { {key: len(value) for key, value in reviewed.items()} }")
    train_items, holdout_items = split_holdout(items, args.holdout_ratio, args.seed)
    holdout_items += reviewed['val']
    if args.limit_train_samples > 0 and len(train_items) > args.limit_train_samples:
        rng0 = random.Random(args.seed)
        rng0.shuffle(train_items)
        train_items = train_items[:args.limit_train_samples]
        print(f"[v2] 训练样本截断至 {len(train_items)} 张（时间预算）")
    if _ck_labels:
        labels_all = list(_ck_labels)
    else:
        labels_all = sorted({l for _, l in items})
    missing_training = set(labels_all) - {label for _, label in train_items}
    if missing_training:
        raise ValueError(f'Training limit or split dropped classes; increase sample limit: {sorted(missing_training)}')
    label2idx = {l: i for i, l in enumerate(labels_all)}
    num_classes = len(labels_all)
    print(f"[v2] 类别数 {num_classes} | 训练 {len(train_items)} | holdout {len(holdout_items)}")

    tf_train = build_transforms(args.res, True, args.scale_min, args.scale_max)
    tf_eval = build_transforms(args.res, False)

    class DS(Dataset):
        def __init__(self, data, tf, with_label=True):
            self.data, self.tf, self.with_label = data, tf, with_label

        def __len__(self):
            return len(self.data)

        def __getitem__(self, i):
            from PIL import Image
            path, label = self.data[i]
            img = self.tf(Image.open(path).convert("RGB"))
            return (img, label2idx[label]) if self.with_label else (img, 0)

    train_ds = DS(train_items, tf_train)
    holdout_ds = DS(holdout_items, tf_eval)

    # 长尾重采样：权重 ∝ 1/√(类样本数)
    counts = defaultdict(int)
    for _, l in train_items:
        counts[l] += 1
    # Persist taxonomy and split identity before the first epoch; historical
    # checkpoints lacked enough provenance to diagnose shifted class names.
    def split_digest(samples):
        payload = '\n'.join(sorted(f'{Path(p).relative_to(_ROOT).as_posix()}\t{label}'
                                   for p, label in samples))
        return hashlib.sha256(payload.encode('utf-8')).hexdigest()

    run_manifest = {
        'label_mapping': 'zero_based_folder_plus_one_to_official_id',
        'labels': labels_all, 'args': vars(args),
        'reviewed_data_counts': {key: len(value) for key, value in reviewed.items()},
        'reviewed_test_files_not_used_in_training': len(reviewed['test']),
        'train_samples': len(train_items), 'holdout_samples': len(holdout_items),
        'train_class_counts': dict(counts),
        'train_split_sha256': split_digest(train_items),
        'holdout_split_sha256': split_digest(holdout_items),
        'class_mapping_sha256': hashlib.sha256(
            (_ROOT / 'datasets/images/scripts/ip102_classes_cn.json').read_bytes()).hexdigest(),
        'loader_sha256': hashlib.sha256((_SCRIPT_DIR / 'train_mobilenet.py').read_bytes()).hexdigest(),
    }
    (out_dir / 'run_manifest.json').write_text(
        json.dumps(run_manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    weights = [1.0 / math.sqrt(counts[l]) for _, l in train_items]
    sampler = WeightedRandomSampler(torch.tensor(weights, dtype=torch.double),
                                    num_samples=len(weights), replacement=True)
    train_loader = DataLoader(train_ds, batch_size=args.batch_size, sampler=sampler,
                              num_workers=0, drop_last=True)
    holdout_loader = DataLoader(holdout_ds, batch_size=args.batch_size * 2, shuffle=False,
                                num_workers=0)

    # 模型
    if args.arch == "mobilenetv3_small":
        model = models.mobilenet_v3_small(weights="IMAGENET1K_V1")
        in_f = model.classifier[-1].in_features
        model.classifier[-1] = nn.Linear(in_f, num_classes)
    elif args.arch == "mobilenetv3_large":
        model = models.mobilenet_v3_large(weights="IMAGENET1K_V1")
        in_f = model.classifier[-1].in_features
        model.classifier[-1] = nn.Linear(in_f, num_classes)
    else:
        model = models.efficientnet_v2_s(weights="IMAGENET1K_V1")
        in_f = model.classifier[-1].in_features
        model.classifier[-1] = nn.Linear(in_f, num_classes)

    # 冻结策略：CPU 无 GPU 时，冻结骨干可把每步耗时降到 1/3~1/5，
    # 配合强增广仍能有效压制过拟合（增广作用于冻结特征，等价于强特征扰动）。
    frozen_modules = []
    if args.freeze_features:
        for p in model.features.parameters():
            p.requires_grad_(False)
        frozen_modules.append(model.features)
        print("[v2] 冻结骨干 features，只训练分类头")
    if args.train_last_blocks > 0 and hasattr(model, "features"):
        stages = list(model.features.children())
        for st in stages[-args.train_last_blocks:]:
            for p in st.parameters():
                p.requires_grad_(True)
            frozen_modules = [m for m in frozen_modules if m is not model.features]
        print(f"[v2] 额外解冻骨干最后 {args.train_last_blocks} 个 stage")

    device = "cuda" if torch.cuda.is_available() else "cpu"
    model.to(device)
    model.train()
    print(f"[v2] 模型 {args.arch} | 参数量 {sum(p.numel() for p in model.parameters())/1e6:.2f}M "
          f"| device={device}")

    optimizer = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=args.weight_decay)
    steps_per_epoch = max(1, len(train_loader))
    total_steps = args.max_steps if args.max_steps > 0 else steps_per_epoch * args.epochs
    warmup_steps = max(1, int(steps_per_epoch * args.warmup_epochs))

    def lr_at(step):
        if step < warmup_steps:
            return (step + 1) / warmup_steps
        p = (step - warmup_steps) / max(1, total_steps - warmup_steps)
        return 0.5 * (1 + math.cos(math.pi * min(1.0, p)))

    scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, lr_at)
    criterion = nn.CrossEntropyLoss(label_smoothing=args.label_smoothing)

    history = []
    best = {"macro": -1.0, "epoch": -1}
    step = 0
    start_epoch = 0
    # ---- 断点续训：从 latest.pt 恢复模型/优化器/调度器/轮次/历史 ----
    if args.resume_from:
        rp = Path(args.resume_from)
        if not rp.is_absolute():
            rp = _ROOT / rp
        if not rp.exists():
            print(f"[v2] ✗ --resume-from 指向的文件不存在: {rp}")
            return 1
        ck = torch.load(rp, map_location="cpu", weights_only=False)
        model.load_state_dict(ck["state_dict"])
        if ck.get("optimizer"):
            optimizer.load_state_dict(ck["optimizer"])
        if ck.get("scheduler"):
            scheduler.load_state_dict(ck["scheduler"])
        history = ck.get("history", [])
        best = ck.get("best", {"macro": -1.0, "epoch": -1})
        start_epoch = int(ck.get("epoch", -1)) + 1
        step = int(ck.get("step", 0))
        print(f"[v2] 从 {rp} 续训：起始 epoch {start_epoch}，已完成 {len(history)} 轮，"
              f"历史最优 macro {best.get('macro')}")
    t_start = time.time()
    stop = False
    def _set_frozen_bn_eval():
        """冻结部分的 BN 必须保持 eval，否则前向统计量会被破坏、反而更差。"""
        for mod in frozen_modules:
            for m in mod.modules():
                if isinstance(m, nn.BatchNorm2d):
                    m.eval()

    for epoch in range(start_epoch, args.epochs):
        model.train()
        _set_frozen_bn_eval()
        running, seen = 0.0, 0
        for xb, yb in train_loader:
            xb, yb = xb.to(device), yb.to(device)
            logits = model(xb)
            loss = criterion(logits, yb)
            optimizer.zero_grad()
            loss.backward()
            optimizer.step()
            scheduler.step()
            running += loss.item() * yb.size(0)
            seen += yb.size(0)
            step += 1
            if args.max_steps and step >= args.max_steps:
                stop = True
                break
        train_loss = running / max(1, seen)
        metrics = evaluate(model, holdout_loader, device, num_classes)
        metrics.update({"epoch": epoch, "step": step, "train_loss": round(train_loss, 4),
                        "lr": round(scheduler.get_last_lr()[0], 6),
                        "elapsed_min": round((time.time() - t_start) / 60, 1)})
        history.append(metrics)
        torch.save({"state_dict": model.state_dict(), "arch": args.arch,
                    "num_classes": num_classes, "labels": labels_all,
                    "res": args.res, "metrics": metrics,
                    "optimizer": optimizer.state_dict(),
                    "scheduler": scheduler.state_dict(),
                    "epoch": epoch, "step": step,
                    "history": history, "best": best},
                   out_dir / "latest.pt")
        print(f"[v2] epoch {epoch:>3} loss {train_loss:.4f} | holdout micro {metrics['micro']:>6.2f} "
              f"macro {metrics['macro']:>6.2f} | {metrics['elapsed_min']} min")
        if metrics["macro"] > best["macro"]:
            best = {"macro": metrics["macro"], "micro": metrics["micro"], "epoch": epoch}
            torch.save({"state_dict": model.state_dict(), "arch": args.arch,
                        "num_classes": num_classes, "labels": labels_all,
                        "res": args.res, "metrics": metrics,
                        "label_mapping": run_manifest['label_mapping']},
                       out_dir / "best.pt")
            print(f"[v2]   ↑ 新 best（按 holdout macro）已保存: {out_dir/'best.pt'}")
        (out_dir / "history.json").write_text(
            json.dumps({"history": history, "best": best, "args": vars(args)},
                       ensure_ascii=False, indent=2), encoding="utf-8")
        if stop:
            print("[v2] 达到 max-steps，停止")
            break

    print(f"[v2] 完成：best macro {best['macro']}（epoch {best['epoch']}），"
          f"耗时 {(time.time()-t_start)/60:.1f} 分钟")
    print(f"[v2] ⚠️ 权重未上线；须先在 IP102 test 上实测对比，再决定是否替换线上权重。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
