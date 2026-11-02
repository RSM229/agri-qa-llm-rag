"""部署图像模型的**零重训提准**评测：长尾先验校正（logit adjustment）+ 测试时增强（TTA）。

背景
----
线上权重 ``mobilenetv3_plant.pt``（MobileNetV3-Small + ImageNet 预训练）在 IP102 test 上
micro 68.82% / macro 61.07%，未达 80% 目标。逐类分析显示：
- 样本量与类准确率相关系数仅 **0.32**（<50 样本类均值 48.25%，>=1000 样本类均值 80.94%）；
- 最低分类集中在**近缘种 + 跨作物同虫**（多种作物|蓟马 26.79% vs 苜蓿|蓟马 38.26%、
  大地老虎 33.33% / 小地老虎 29.05%、麦长管蚜 25.51% vs 禾谷缢管蚜 93.15%）。
即长尾是部分原因，**类间视觉歧义**是另一部分原因。

本脚本只做**推理侧**提准，不改权重、不重训，因此可在当前 CPU 环境下当天出结论：

1. **长尾先验校正（logit adjustment）**
   Menon et al. 的长尾分类做法：对类别 c 的 logit 施加 ``tau * log(p_c)``，其中 ``p_c`` 为
   **训练集**类别先验；``tau`` 为校正强度，在 **val** 上网格搜索、**最大化 macro 准确率**。
   校验集与测试集严格分离，不存在用测试集调参的问题。
2. **测试时增强（TTA）**
   多尺度（256/288 短边 + 中心裁剪 224）+ 水平翻转，共 5 视图，logits 取平均。

口径与 ``evaluation/image_deployed_eval.py`` 完全一致（同一权重、同一标签映射、
同一 IP102 类名映射、同一确定性设置），并**同时输出 micro 与 macro**。

用法
----
    # 快速验证（每类 20 张，估增益量级）
    python evaluation/image_calibrate_tta.py --fit-max-per-class 20 --eval-max-per-class 20 --quick
    # 全量（val 拟合 + test 评测）
    python evaluation/image_calibrate_tta.py

输出：``outputs/image-calibration-20261030/``（JSON + 逐类结果）
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import sys
import time
from collections import defaultdict
from pathlib import Path

import numpy as np

_SCRIPT_DIR = Path(__file__).resolve().parent   # backend/scripts


def _detect_root(start: Path) -> Path:
    """向上定位项目根：同时含 datasets 与后端代码目录的那一层。

    宿主布局：<root>/backend/scripts/...、<root>/datasets/...
    容器布局：/app/scripts/...、/app/app/...、/app/datasets/...
    两种布局下 train_mobilenet 的 PROJECT_ROOT 推导规则不同，故这里自行探测。
    """
    for cand in [start] + list(start.parents):
        has_data = (cand / "datasets" / "images").is_dir()
        has_app = (cand / "backend" / "app").is_dir() or (cand / "app" / "routers").is_dir()
        if has_data and has_app:
            return cand
    return start.parent.parent


_ROOT = _detect_root(_SCRIPT_DIR)
_BACKEND = _ROOT / "backend" if (_ROOT / "backend" / "app").is_dir() else _ROOT / "app"
sys.path.insert(0, str(_ROOT))                  # 以包形式导入 evaluation.repro
sys.path.insert(0, str(_SCRIPT_DIR))            # train_mobilenet 与本脚本同目录

OUT_DIR = _ROOT / "outputs" / "image-calibration-20261030"


# --------------------------------------------------------------------------- 通用
def _micro_macro(total_by_class: dict, correct_by_class: dict) -> tuple:
    """micro = Σ正确/Σ样本；macro = 各类正确率的平均（零样本类不进分母）。"""
    total = sum(total_by_class.values())
    correct = sum(correct_by_class.values())
    micro = round(correct / total * 100, 2) if total else 0.0
    ratios = [correct_by_class[c] / total_by_class[c]
              for c in total_by_class if total_by_class[c] > 0]
    macro = round(sum(ratios) / len(ratios) * 100, 2) if ratios else 0.0
    return micro, macro, total, correct


def _sample_per_class(items: list, max_per_class: int, seed: int) -> list:
    """每类等量抽样（seed 固定，可复现）。"""
    if not max_per_class or max_per_class <= 0:
        return items
    by_label = defaultdict(list)
    for it in items:
        by_label[it[1]].append(it)
    rng = random.Random(seed)
    out = []
    for label in sorted(by_label):
        group = by_label[label]
        rng.shuffle(group)
        out.extend(group[:max_per_class])
    return out


# --------------------------------------------------------------------------- 主流程
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fit-split", default="val", help="用于拟合校正参数的划分")
    ap.add_argument("--eval-split", default="test", help="用于最终评测的划分")
    ap.add_argument("--fit-max-per-class", type=int, default=0, help="0=全部")
    ap.add_argument("--eval-max-per-class", type=int, default=0, help="0=全部")
    ap.add_argument("--quick", action="store_true", help="只跑基线与 TTA，跳过全量 test")
    ap.add_argument("--batch-size", type=int, default=64)
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    try:
        import torch
        import torch.nn as nn
        from PIL import Image
        from torch.utils.data import DataLoader, Dataset
        from torchvision import models, transforms
    except ImportError as exc:
        print(f"[calib] 缺少依赖: {exc}")
        return 1

    from evaluation.repro import environment_fingerprint, setup_determinism

    det = setup_determinism(seed=args.seed, num_threads=args.threads)
    torch.set_num_threads(max(1, args.threads))
    print(f"[calib] 确定性设置: {json.dumps(det, ensure_ascii=False)}")

    model_path = _BACKEND / "data" / "image_model" / "mobilenetv3_plant.pt"
    labels_path = _BACKEND / "data" / "image_model" / "labels.json"
    if not model_path.exists():
        print(f"[calib] ✗ 权重不存在: {model_path}")
        return 1
    raw = json.loads(labels_path.read_text(encoding="utf-8"))
    labels = raw if isinstance(raw, list) else raw.get("labels", [])
    label2idx = {l: i for i, l in enumerate(labels)}
    num_model_classes = len(labels)

    from train_mobilenet import load_ip102_mapping, load_ip102_split

    class_mapping = load_ip102_mapping()

    # ---- 训练集类别先验（logit adjustment 的 p_c）----
    train_items = load_ip102_split("train", class_mapping)
    train_counts = defaultdict(int)
    for _, label in train_items:
        if label in label2idx:
            train_counts[label2idx[label]] += 1
    train_total = sum(train_counts.values()) or 1
    prior = np.array([train_counts.get(i, 0) / train_total for i in range(num_model_classes)],
                      dtype=np.float64)
    log_prior = np.log(np.clip(prior, 1e-12, None))

    model = models.mobilenet_v3_small(weights=None)
    model.classifier[-1] = nn.Linear(model.classifier[-1].in_features, num_model_classes)
    model.load_state_dict(torch.load(model_path, map_location="cpu", weights_only=True))
    model.eval()

    norm = transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225])

    def make_tf(resize: int, flip: bool):
        ops = [transforms.Resize(resize), transforms.CenterCrop(224), transforms.ToTensor(), norm]
        if flip:
            ops.insert(2, transforms.RandomHorizontalFlip(p=1.0))
        return transforms.Compose(ops)

    views = [("base", make_tf(256, False)), ("flip", make_tf(256, True)),
             ("s288", make_tf(288, False)), ("s288flip", make_tf(288, True)),
             ("s224", make_tf(224, False))]

    cache_dir = OUT_DIR / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True)

    def collect(split: str, max_per_class: int):
        """返回 (per_view, labels, meta)；meta 含 covered/uncovered 的模型类索引。"""
        items = load_ip102_split(split, class_mapping)
        kept = [(p, l) for p, l in items if l in label2idx]
        kept = _sample_per_class(kept, max_per_class, args.seed)
        covered_model_idx = sorted({label2idx[l] for _, l in kept})
        uncovered_model_idx = [i for i in range(num_model_classes) if i not in set(covered_model_idx)]
        meta = {"covered_idx": covered_model_idx, "uncovered_idx": uncovered_model_idx,
                "n": len(kept)}
        print(f"[calib] {split}: 可评测 {len(kept)} 张，覆盖 {len(covered_model_idx)} 类"
              f"（未覆盖 {len(uncovered_model_idx)} 类）")
        if not kept:
            return None, None, meta

        cache_file = cache_dir / f"{split}_{max_per_class}_{args.seed}_{len(views)}v.npz"
        if cache_file.exists():
            z = np.load(cache_file)
            all_logits, y = z["logits"], z["y"]
            print(f"[calib]   命中缓存 {cache_file.name} {all_logits.shape}")
            per_view = [(views[i][0], all_logits[:, i, :]) for i in range(len(views))]
            return per_view, y, meta

        class DS(Dataset):
            """一次解码、多视图同步增强：同一张图只读一次，堆叠 5 个视图后一次前向。

            注：Windows 下 DataLoader 多进程走 spawn，局部类无法 pickle，
            故此处 num_workers=0；一次解码已把 I/O 开销压到最低。
            """

            def __len__(self):
                return len(kept)

            def __getitem__(self, i):
                path, label = kept[i]
                img = Image.open(path).convert("RGB")
                stacked = torch.stack([tf(img) for _, tf in views])
                return stacked, label2idx[label]

        loader = DataLoader(DS(), batch_size=args.batch_size, shuffle=False, num_workers=0)
        n_views = len(views)
        outs, ys = [], []
        t0 = time.time()
        with torch.no_grad():
            for xb, yb in loader:
                b, v = xb.shape[0], xb.shape[1]
                logits = model(xb.reshape(b * v, *xb.shape[2:])).numpy().reshape(b, v, -1)
                outs.append(logits)
                ys.append(yb.numpy())
        all_logits = np.concatenate(outs, axis=0)          # [N, V, C]
        per_view = [(views[i][0], all_logits[:, i, :]) for i in range(n_views)]
        y = np.concatenate(ys)
        print(f"[calib]   {len(kept)} 张 x {n_views} 视图，用时 {time.time() - t0:.0f}s")
        np.savez(cache_file, logits=all_logits, y=y)
        return per_view, y, meta

    def eval_variant(logits: np.ndarray, y: np.ndarray, tau: float,
                    mask_idx=None) -> tuple:
        adj = logits.astype(np.float64).copy()
        if mask_idx is not None and len(mask_idx) > 0:
            # 屏蔽 IP102 无对应数据的类：量化「117 类模型在 101 类子集上评测」的
            # 类空间稀释代价（不改变模型，只限制决策空间）
            adj[:, mask_idx] = -1e9
        adj = adj + tau * log_prior[None, :]
        pred = adj.argmax(axis=1)
        total_by, correct_by = defaultdict(int), defaultdict(int)
        for t, p in zip(y, pred):
            total_by[int(t)] += 1
            if int(t) == int(p):
                correct_by[int(t)] += 1
        return _micro_macro(total_by, correct_by)

    # ---------------- 1) val 上拟合 tau ----------------
    fit_views, y_fit, meta_fit = collect(args.fit_split, args.fit_max_per_class)
    if fit_views is None:
        return 1
    fit_base = fit_views[0][1]
    best_tau, best_macro = 0.0, -1.0
    tau_grid = [round(x * 0.1, 2) for x in range(0, 11)]
    print("[calib] 在 val 上搜索 tau（最大化 macro）:")
    for tau in tau_grid:
        _, macro, _, _ = eval_variant(fit_base, y_fit, tau)
        flag = ""
        if macro > best_macro:
            best_macro, best_tau, flag = macro, tau, "  <= 最优"
        print(f"[calib]   tau={tau:<5} macro={macro:>6.2f}%{flag}")
    print(f"[calib] 最优 tau={best_tau}（val macro={best_macro}%）")
    fit_tta = np.mean([v for _, v in fit_views], axis=0)
    _, tta_macro_fit, _, _ = eval_variant(fit_tta, y_fit, best_tau)
    # 叠加「屏蔽未覆盖类」后再搜一次 tau（mask 改变决策空间，最优强度可能不同）
    fit_uncovered = meta_fit["uncovered_idx"]
    best_tau_mask, best_macro_mask = 0.0, -1.0
    for tau in tau_grid:
        _, macro, _, _ = eval_variant(fit_base, y_fit, tau, fit_uncovered)
        if macro > best_macro_mask:
            best_macro_mask, best_tau_mask = macro, tau
    print(f"[calib] 叠加 mask 后最优 tau={best_tau_mask}（val macro={best_macro_mask}%）")

    # ---------------- 2) test 上评测 ----------------
    eval_views, y_eval, meta_eval = collect(args.eval_split, args.eval_max_per_class)
    if eval_views is None:
        return 1
    eval_base = eval_views[0][1]
    eval_tta = np.mean([v for _, v in eval_views], axis=0)

    uncovered = meta_eval["uncovered_idx"]
    variants = {
        "baseline": (eval_base, 0.0, None),
        "baseline+calib": (eval_base, best_tau, None),
        "baseline+mask": (eval_base, 0.0, uncovered),
        "baseline+mask+calib": (eval_base, best_tau_mask, uncovered),
        "tta": (eval_tta, 0.0, None),
        "tta+calib": (eval_tta, best_tau, None),
        "tta+mask": (eval_tta, 0.0, uncovered),
        "tta+mask+calib": (eval_tta, best_tau_mask, uncovered),
    }
    results = {}
    for name, (lg, tau, mask) in variants.items():
        micro, macro, total, correct = eval_variant(lg, y_eval, tau, mask)
        results[name] = {"micro": micro, "macro": macro, "correct": correct,
                          "total": total, "tau": tau,
                          "masked_classes": len(mask) if mask else 0}
        print(f"[calib] {name:<24} micro={micro:>6.2f}%  macro={macro:>6.2f}%  "
              f"({correct}/{total})")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    report = {
        "module": "image_calibration_tta",
        "purpose": "零重训提准：长尾先验校正(logit adjustment) + TTA，"
                   "针对线上 mobilenetv3_plant.pt 在 IP102 上 micro68.82/macro61.07 未达标",
        "model_path": str(model_path),
        "model_mtime": time.strftime("%Y-%m-%d %H:%M", time.localtime(model_path.stat().st_mtime)),
        "model_classes": num_model_classes,
        "fit_split": args.fit_split, "eval_split": args.eval_split,
        "fit_max_per_class": args.fit_max_per_class,
        "eval_max_per_class": args.eval_max_per_class,
        "views": [v[0] for v in views],
        "best_tau": best_tau, "val_macro_at_best_tau": best_macro,
        "best_tau_mask": best_tau_mask, "val_macro_at_best_tau_mask": best_macro_mask,
        "uncovered_model_classes": len(meta_eval["uncovered_idx"]),
        "val_macro_tta": tta_macro_fit,
        "results": results,
        "baseline_reference": {"micro": 68.82, "macro": 61.07,
                               "note": "历史全量 test 评测值（image_deployed_eval.py, 22284 张）"},
        "environment": environment_fingerprint(),
        "determinism": det,
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "caveat": "校准参数在 val 上拟合、test 上评测，二者严格分离；"
                  "若使用 --max-per-class 抽样，结果仅供判断增益量级，不可作为对外指标。",
    }
    out = OUT_DIR / "calibration_report.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[calib] 报告已写出: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
