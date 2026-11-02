"""评估重训产出的图像分类权重，并与线上权重做同口径对比。

用途
----
``backend/scripts/train_mobilenet_v2.py`` 产出的 ``best.pt`` 含有 arch / num_classes / labels /
state_dict，可直接在 **IP102 官方 test** 上按与线上评测完全一致的口径计算 micro / macro，
从而与线上 ``mobilenetv3_plant.pt`` 的 68.82% / 61.07% 直接对比。

关键口径（与 evaluation/image_deployed_eval.py 一致）
- 只评测 IP102 官方 test 划分（该部分未被训练使用）
- 只统计线上/新模型都认识的类（IP102 可覆盖 101 类）
- 同时输出 micro（总体）与 macro（各类平均）；IP102 每类 22~1723 张，必须并报
- 类别映射直接取 checkpoint 内保存的 labels，避免与线上 labels.json 顺序不一致

用法
----
    # 全量评测（22,284 张，约 30~60 分钟，取决于 CPU 负载）
    python backend/scripts/eval_checkpoint.py --checkpoint outputs/retrain/mbv3-frozen/best.pt

    # 快速对比（每类 20 张）
    python backend/scripts/eval_checkpoint.py --checkpoint outputs/retrain/mbv3-frozen/best.pt --max-per-class 20

    # 同时评估线上权重作为同轮对照
    python backend/scripts/eval_checkpoint.py --checkpoint outputs/retrain/mbv3-frozen/best.pt --also-baseline
"""

from __future__ import annotations

import argparse
import json
import random
import sys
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
sys.path.insert(0, str(_ROOT))
sys.path.insert(0, str(_SCRIPT_DIR))

from train_mobilenet import load_ip102_mapping, load_ip102_split  # noqa: E402


def build_model(arch: str, num_classes: int):
    import torch.nn as nn
    from torchvision import models

    if arch == "mobilenetv3_small":
        m = models.mobilenet_v3_small(weights=None)
        m.classifier[-1] = nn.Linear(m.classifier[-1].in_features, num_classes)
    elif arch == "mobilenetv3_large":
        m = models.mobilenet_v3_large(weights=None)
        m.classifier[-1] = nn.Linear(m.classifier[-1].in_features, num_classes)
    elif arch == "efficientnetv2_s":
        m = models.efficientnet_v2_s(weights=None)
        m.classifier[-1] = nn.Linear(m.classifier[-1].in_features, num_classes)
    else:
        raise ValueError(f"未知 arch: {arch}")
    return m


def micro_macro(total_by, correct_by):
    total = sum(total_by.values())
    correct = sum(correct_by.values())
    micro = round(correct / total * 100, 2) if total else 0.0
    ratios = [correct_by[c] / total_by[c] for c in total_by if total_by[c] > 0]
    macro = round(sum(ratios) / len(ratios) * 100, 2) if ratios else 0.0
    return micro, macro, total, correct


def evaluate(model, samples, label2idx, num_classes, res, batch_size, threads, tag):
    import torch
    from PIL import Image
    from torch.utils.data import DataLoader, Dataset
    from torchvision import transforms

    torch.set_num_threads(max(1, threads))
    norm = transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225])
    tf = transforms.Compose([
        transforms.Resize(int(res * 1.15)), transforms.CenterCrop(res),
        transforms.ToTensor(), norm,
    ])

    class DS(Dataset):
        def __len__(self):
            return len(samples)

        def __getitem__(self, i):
            path, label = samples[i]
            return tf(Image.open(path).convert("RGB")), label2idx[label]

    loader = DataLoader(DS(), batch_size=batch_size, shuffle=False, num_workers=0)
    total_by, correct_by = defaultdict(int), defaultdict(int)
    t0 = time.time()
    model.eval()
    with torch.no_grad():
        for xb, yb in loader:
            pred = model(xb).argmax(dim=1).numpy()
            for t, p in zip(yb.numpy(), pred):
                total_by[int(t)] += 1
                if int(t) == int(p):
                    correct_by[int(t)] += 1
    micro, macro, total, correct = micro_macro(total_by, correct_by)
    print(f"[eval] {tag}: micro={micro:.2f}%  macro={macro:.2f}%  ({correct}/{total})  "
          f"用时 {time.time()-t0:.0f}s")
    return {"micro": micro, "macro": macro, "correct": correct, "total": total,
            "covered_classes": len(total_by)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--checkpoint", required=True, help="train_mobilenet_v2.py 产出的 best.pt")
    ap.add_argument("--also-baseline", action="store_true", help="同时评测线上权重作为同轮对照")
    ap.add_argument("--split", default="test", choices=["test", "val"])
    ap.add_argument("--max-per-class", type=int, default=0, help="0=全部")
    ap.add_argument("--batch-size", type=int, default=64)
    ap.add_argument("--threads", type=int, default=12)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    try:
        import torch
    except ImportError as exc:
        print(f"[eval] 缺少依赖: {exc}")
        return 1

    from evaluation.repro import environment_fingerprint, setup_determinism

    det = setup_determinism(seed=args.seed, num_threads=args.threads)
    ckpt_path = Path(args.checkpoint)
    if not ckpt_path.is_absolute():
        ckpt_path = _ROOT / ckpt_path
    if not ckpt_path.exists():
        print(f"[eval] ✗ checkpoint 不存在: {ckpt_path}")
        return 1

    ckpt = torch.load(ckpt_path, map_location="cpu", weights_only=False)
    arch = ckpt.get("arch", "mobilenetv3_small")
    num_classes = ckpt.get("num_classes")
    labels = ckpt.get("labels")
    res = ckpt.get("res", 224)
    if labels is None or num_classes is None:
        print("[eval] ✗ checkpoint 内缺少 labels / num_classes")
        return 1
    label2idx = {l: i for i, l in enumerate(labels)}
    print(f"[eval] checkpoint: {ckpt_path}")
    print(f"[eval] arch={arch} classes={num_classes} res={res} "
          f"train_metrics={ckpt.get('metrics')}")

    mapping = load_ip102_mapping()
    items = [(p, l) for p, l in load_ip102_split(args.split, mapping) if l in label2idx]
    if args.max_per_class > 0:
        by_label = defaultdict(list)
        for it in items:
            by_label[it[1]].append(it)
        rng = random.Random(args.seed)
        picked = []
        for lab in sorted(by_label):
            grp = by_label[lab]
            rng.shuffle(grp)
            picked.extend(grp[:args.max_per_class])
        items = picked
    print(f"[eval] IP102 {args.split} 可评测样本: {len(items)} 张")

    model = build_model(arch, num_classes)
    model.load_state_dict(ckpt["state_dict"])
    model.eval()

    results = {"checkpoint": str(ckpt_path), "arch": arch, "split": args.split,
               "samples": len(items), "seed": args.seed, "determinism": det}
    results["new_weight"] = evaluate(model, items, label2idx, num_classes, res,
                                     args.batch_size, args.threads, "重训权重")

    if args.also_baseline:
        base_path = _ROOT / "backend" / "data" / "image_model" / "mobilenetv3_plant.pt"
        base_labels = json.loads((base_path.parent / "labels.json").read_text(encoding="utf-8"))
        base_labels = base_labels if isinstance(base_labels, list) else base_labels.get("labels", [])
        b2i = {l: i for i, l in enumerate(base_labels)}
        base_items = [(p, l) for p, l in load_ip102_split(args.split, mapping) if l in b2i]
        if args.max_per_class > 0:
            by_label = defaultdict(list)
            for it in base_items:
                by_label[it[1]].append(it)
            rng = random.Random(args.seed)
            picked = []
            for lab in sorted(by_label):
                grp = by_label[lab]
                rng.shuffle(grp)
                picked.extend(grp[:args.max_per_class])
            base_items = picked
        bmodel = build_model("mobilenetv3_small", len(base_labels))
        bmodel.load_state_dict(torch.load(base_path, map_location="cpu", weights_only=True))
        bmodel.eval()
        results["baseline"] = evaluate(bmodel, base_items, b2i, len(base_labels), 224,
                                       args.batch_size, args.threads, "线上权重(对照)")

    results["environment"] = environment_fingerprint()
    out = Path(args.out) if args.out else (ckpt_path.parent / "eval_on_ip102_test.json")
    if not out.is_absolute():
        out = _ROOT / out
    out.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[eval] 报告已写出: {out}")
    print("[eval] ⚠️ 结论未达标前不得替换线上权重。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
