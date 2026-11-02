"""评测**线上部署的** MobileNetV3 权重（117 类）在 IP102 测试集上的表现。

为什么需要本脚本
----------------
此前仓库里存在一个实质缺口：`evaluation/image_eval.py` 每次**临时训练**一个
13 类子集模型、跑完即弃（`torch.save` 出现 0 次，不产出权重），因此论文/软著/
交底书里的「图像识别准确率」测的**不是线上部署的那个模型**。线上权重
`backend/data/image_model/mobilenetv3_plant.pt`（117 类，9-13 训练）**没有任何
评测产物** —— 答辩若被问「你部署的模型效果如何」，此前只能用 13 类子集数字回答。

本脚本做**纯推理评测**（不训练），直接加载线上权重，输出带环境指纹的落盘产物。

⚠️ 覆盖率限制（必须在引用数字时一并说明）
  线上模型 117 类，而 IP102 test 只能覆盖其中 **101 类 / 22284 张**；
  剩余 16 类（南瓜|白粉病、番茄|叶霉病、玉米|锈病 等，来自 PlantVillage/PlantDoc）
  在 IP102 中无对应测试数据，**本次评测未覆盖**。
  因此得到的准确率是「IP102 可覆盖子集」上的值，不等于全部 117 类的表现。

同时输出 **micro（总体）与 macro（各类平均）** 两个口径：IP102 类别极不均衡
（每类样本 22~1723 张），只看 micro 会被大类主导，macro 才反映长尾类别的真实水平。
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import sys
import time
from collections import defaultdict, Counter

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.abspath(os.path.join(_HERE, ".."))
_BACKEND = os.path.join(_ROOT, "backend")
for _p in (_BACKEND, _ROOT, os.path.join(_BACKEND, "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from evaluation.common import format_latency, write_report  # noqa: E402
from evaluation.repro import REPRO_DOC, environment_fingerprint, setup_determinism  # noqa: E402


def file_sha256(path):
    with open(path, 'rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def build_per_class(covered, cls_total, cls_correct):
    """按类汇总 [{class,samples,correct,accuracy}]，accuracy 保留两位。

    ⚠️ accuracy 用**原始 correct/samples** 算后再四舍五入；
    macro 必须另行用原始值聚合（见 :func:`micro_macro`），
    **不可**对这些已舍入的 accuracy 求平均 —— 那会累积舍入误差。
    """
    out = []
    for name in covered:
        n = cls_total.get(name, 0)
        c = cls_correct.get(name, 0)
        out.append({"class": name, "samples": n, "correct": c,
                    "accuracy": round(c / n * 100, 2) if n else 0.0})
    out.sort(key=lambda x: x["accuracy"])
    return out


def micro_macro(cls_total, cls_correct):
    """返回 (micro%, macro%, total, correct)，均基于**原始计数**聚合。

    - micro（总体准确率）= Σ正确 / Σ样本：被大类主导；
    - macro（各类平均）= mean(每类 correct/n)：长尾类与大类等权，
      反映类别不均衡下小样本类的真实水平。
    IP102 每类 22~1723 张（中位 144），故 macro 通常明显低于 micro，
    引用时两者须并报。零样本类不计入 macro 分母（否则被当成 0% 拉低）。
    """
    total = sum(cls_total.values())
    correct = sum(cls_correct.values())
    micro = round(correct / total * 100, 2) if total else 0.0
    ratios = [cls_correct.get(name, 0) / cls_total[name]
              for name in cls_total if cls_total[name] > 0]
    macro = round(sum(ratios) / len(ratios) * 100, 2) if ratios else 0.0
    return micro, macro, total, correct


def coverage(model_labels, evaluable_labels):
    """返回 (covered_sorted, uncovered_sorted)：线上模型类别中哪些能/不能评测。

    必须在报告里显式披露 uncovered —— 否则"117类模型准确率X%"会让人误以为
    X% 覆盖全部117类，而实际可能只评到其中一部分（本次 101/117）。
    """
    covered = sorted(set(model_labels) & set(evaluable_labels))
    uncovered = sorted(set(model_labels) - set(evaluable_labels))
    return covered, uncovered


def export_diagnostics(predictions, directory):
    """Export held-out errors for review, never as additional training data."""
    os.makedirs(directory, exist_ok=True)
    fields = ['image_path', 'true_class', 'predicted_class', 'correct', 'confidence',
              'true_class_probability', 'top3_classes', 'split', 'usage']
    paths = {}
    for name, rows in (('predictions', predictions),
                       ('errors', [row for row in predictions if not row['correct']])):
        path = os.path.join(directory, f'image_{name}.csv')
        with open(path, 'w', encoding='utf-8-sig', newline='') as output:
            writer = csv.DictWriter(output, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
        paths[name] = path
    confusion = Counter((row['true_class'], row['predicted_class'])
                        for row in predictions if not row['correct'])
    path = os.path.join(directory, 'image_confusions.csv')
    with open(path, 'w', encoding='utf-8-sig', newline='') as output:
        writer = csv.DictWriter(output, fieldnames=['true_class', 'predicted_class', 'errors'])
        writer.writeheader()
        writer.writerows({'true_class': true, 'predicted_class': pred, 'errors': count}
                         for (true, pred), count in confusion.most_common())
    paths['confusions'] = path
    return paths


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--max-per-class", type=int, default=0,
                    help="每类最多评测多少张（0=全部）。IP102 类别极不均衡"
                         "（22~1723 张/类），全量跑约 2.2 万张")
    ap.add_argument("--split", default="test", choices=["test", "val"])
    ap.add_argument("--batch-size", type=int, default=64)
    ap.add_argument("--num-threads", type=int, default=1,
                    help="1=按位可复现（推理很快，无需为速度放宽）")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--report-dir", default=os.path.join(_HERE, "reports"))
    ap.add_argument('--export-diagnostics', action='store_true',
                    help='导出逐图预测、误分图路径及混淆计数；测试图仅供诊断，不回流训练')
    args = ap.parse_args()

    try:
        import torch
        import torch.nn as nn
        from PIL import Image
        from torch.utils.data import DataLoader, Dataset
        from torchvision import models, transforms
    except ImportError as exc:
        print(f"[deployed] 缺少依赖: {exc}")
        return 1

    model_path = os.path.join(_BACKEND, "data", "image_model", "mobilenetv3_plant.pt")
    labels_path = os.path.join(_BACKEND, "data", "image_model", "labels.json")
    if not os.path.exists(model_path):
        print(f"[deployed] ✗ 线上权重不存在: {model_path}")
        return 1
    if not os.path.exists(labels_path):
        print(f"[deployed] ✗ 标签文件不存在: {labels_path}")
        return 1

    det = setup_determinism(seed=args.seed, num_threads=args.num_threads)
    model_digest = file_sha256(model_path)
    labels_digest = file_sha256(labels_path)
    print(f"[deployed] 确定性设置: {json.dumps(det, ensure_ascii=False)}")
    print(f"[deployed] 线上权重: {model_path}")
    print(f"[deployed] 权重大小: {os.path.getsize(model_path)/1024/1024:.2f} MB")
    print(f"[deployed] 权重修改时间: "
          f"{time.strftime('%Y-%m-%d %H:%M', time.localtime(os.path.getmtime(model_path)))}")

    with open(labels_path, encoding="utf-8") as f:
        raw = json.load(f)
    labels = raw if isinstance(raw, list) else raw.get("labels", [])
    label2idx = {l: i for i, l in enumerate(labels)}
    print(f"[deployed] 线上模型类别数: {len(labels)}")

    # ---- 复用 train_mobilenet 的 IP102 加载逻辑，保证类名映射口径一致 ----
    from train_mobilenet import load_ip102_mapping, load_ip102_split

    class_mapping = load_ip102_mapping()
    # Preserve the historical evaluation convention for this existing checkpoint.
    # This measures legacy numeric consistency, not verified insect identities.
    samples = load_ip102_split(args.split, class_mapping, legacy_mapping=True)
    print(f"[deployed] IP102 {args.split} 原始样本: {len(samples)} 张")

    # 只保留线上模型认识的类；统计覆盖不到的类
    kept, dropped = [], defaultdict(int)
    for path, label in samples:
        if label in label2idx:
            kept.append((path, label))
        else:
            dropped[label] += 1
    covered, uncovered = coverage(labels, {label for _, label in kept})
    print(f"[deployed] 可评测: {len(kept)} 张 / {len(covered)} 类")
    print(f"[deployed] ⚠️ 线上模型有、本次覆盖不到的类: {len(uncovered)} 个")
    for u in uncovered:
        print(f"           - {u}")
    if dropped:
        print(f"[deployed] IP102 有、线上模型不认的类: {len(dropped)} 个"
              f"（共 {sum(dropped.values())} 张，已跳过）")

    if args.max_per_class and args.max_per_class > 0:
        import random
        by_label = defaultdict(list)
        for item in kept:
            by_label[item[1]].append(item)
        random.seed(args.seed)
        kept = []
        for label in sorted(by_label):
            items = by_label[label]
            random.shuffle(items)
            kept.extend(items[:args.max_per_class])
        print(f"[deployed] 按每类 {args.max_per_class} 张抽样后: {len(kept)} 张")

    if not kept:
        print("[deployed] 无可评测样本")
        return 1

    tf = transforms.Compose([
        transforms.Resize(256), transforms.CenterCrop(224), transforms.ToTensor(),
        transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
    ])

    class DS(Dataset):
        def __len__(self):
            return len(kept)

        def __getitem__(self, i):
            path, label = kept[i]
            return tf(Image.open(path).convert("RGB")), label2idx[label]

    loader = DataLoader(DS(), batch_size=args.batch_size, shuffle=False, num_workers=0)

    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = models.mobilenet_v3_small(weights=None)
    model.classifier[-1] = nn.Linear(model.classifier[-1].in_features, len(labels))
    state = torch.load(model_path, map_location=device, weights_only=True)
    model.load_state_dict(state)
    model.to(device)
    model.eval()
    print(f"[deployed] 权重加载成功，device={device}")

    correct = total = 0
    cls_correct, cls_total = defaultdict(int), defaultdict(int)
    lat_sum = 0.0
    n_batches = 0
    predictions = []
    t0_all = time.perf_counter()
    with torch.no_grad():
        for images, ys in loader:
            images = images.to(device)
            tb = time.perf_counter()
            outputs = model(images)
            lat_sum += time.perf_counter() - tb
            n_batches += 1
            _, predicted = outputs.max(1)
            offset = total
            if args.export_diagnostics:
                probabilities = outputs.softmax(dim=1).cpu()
                top3 = probabilities.topk(min(3, len(labels)), dim=1).indices.tolist()
            for pred, true in zip(predicted.cpu().numpy(), ys.numpy()):
                total += 1
                name = labels[true]
                cls_total[name] += 1
                if pred == true:
                    correct += 1
                    cls_correct[name] += 1
                if args.export_diagnostics:
                    local_index = total - offset - 1
                    image_path = kept[total - 1][0]
                    predictions.append({
                        'image_path': os.path.relpath(image_path, _ROOT).replace('\\', '/'),
                        'true_class': name, 'predicted_class': labels[pred],
                        'correct': bool(pred == true),
                        'confidence': float(probabilities[local_index, pred]),
                        'true_class_probability': float(probabilities[local_index, true]),
                        'top3_classes': json.dumps([labels[index] for index in top3[local_index]], ensure_ascii=False),
                        'split': args.split, 'usage': 'heldout_review_only_not_training',
                    })
            if total % 5000 < args.batch_size:
                print(f"  已评测 {total} 张，当前 micro acc={correct/total*100:.2f}%",
                      flush=True)
    elapsed = time.perf_counter() - t0_all

    if total == 0:
        print("[deployed] 无有效评测样本")
        return 1

    per_class = build_per_class(covered, cls_total, cls_correct)
    micro, macro, total, correct = micro_macro(cls_total, cls_correct)

    print(f"\n=== 线上部署模型（{len(labels)} 类）在 IP102 {args.split} 上的表现 ===")
    print(f"  micro（总体）准确率: {correct}/{total} = {micro}%")
    print(f"  macro（各类平均）准确率: {macro}%")
    print(f"  覆盖类别: {len(covered)}/{len(labels)}（未覆盖 {len(uncovered)} 类）")
    print(f"  平均单张推理延迟: {format_latency(lat_sum / total)}")
    print(f"  评测总耗时: {elapsed:.1f}s")
    print(f"\n  最差 8 类:")
    for c in per_class[:8]:
        print(f"    {c['class']:<34} {c['accuracy']:>6}%  ({c['samples']}张)")
    print(f"  最好 5 类:")
    for c in per_class[-5:][::-1]:
        print(f"    {c['class']:<34} {c['accuracy']:>6}%  ({c['samples']}张)")

    # 类别不均衡程度（micro 与 macro 差距的来源）
    counts = sorted((c["samples"] for c in per_class), reverse=True)
    report = {
        "module": "image_deployed",
        "label_mapping": "legacy_folder_id_as_official_id",
        "taxonomy_warning": "Historical mapping skips folder 0 and shifts insect names; scores do not establish semantic class accuracy. Retrain with corrected mapping before deployment claims.",
        "script": "evaluation/image_deployed_eval.py",
        "purpose": "评测线上部署权重（此前无任何评测产物，评测对象与部署对象脱节）",
        "model_path": os.path.relpath(model_path, _ROOT),
        "model_size_mb": round(os.path.getsize(model_path) / 1024 / 1024, 2),
        'model_sha256': model_digest,
        'labels_sha256': labels_digest,
        "model_mtime": time.strftime("%Y-%m-%d %H:%M",
                                     time.localtime(os.path.getmtime(model_path))),
        "model_classes": len(labels),
        "eval_split": args.split,
        "eval_samples": total,
        "covered_classes": len(covered),
        "uncovered_classes": uncovered,
        "coverage_note": (f"线上模型 {len(labels)} 类中仅 {len(covered)} 类可在 IP102 "
                          f"{args.split} 上评测；其余 {len(uncovered)} 类（多来自 "
                          f"PlantVillage/PlantDoc）无对应测试数据，本次未覆盖。"
                          f"故本准确率是「IP102 可覆盖子集」口径，不等于全部 117 类表现。"),
        "micro_accuracy": micro,
        "macro_accuracy": macro,
        "class_sample_min": counts[-1] if counts else None,
        "class_sample_median": counts[len(counts) // 2] if counts else None,
        "class_sample_max": counts[0] if counts else None,
        "imbalance_note": ("IP102 类别极不均衡，micro 会被大类主导；"
                           "macro 才反映长尾类别真实水平，引用时建议两者并报。"),
        "avg_inference_latency": format_latency(lat_sum / total),
        "avg_inference_latency_s": round(lat_sum / total, 5),
        "eval_wall_clock_s": round(elapsed, 1),
        "device": device,
        "seed": args.seed,
        "num_threads": args.num_threads,
        "determinism": det,
        "repro_doc": REPRO_DOC,
        "per_class": per_class,
        "environment": environment_fingerprint(),
        "relation_to_13class_subset": (
            "与 evaluation/image_eval.py 的「13 类评测子集」口径不同：后者每次临时训练"
            "一个新模型（跑完即弃、不保存权重），13 类已核验为线上 117 类的子集；"
            "本脚本评测的是**已部署的那份权重**。两个数字不可互相替代。"),
    }
    if file_sha256(model_path) != model_digest or file_sha256(labels_path) != labels_digest:
        raise ValueError('评测期间部署权重或标签发生变化，结果不发布，请重跑')
    if args.export_diagnostics:
        report['diagnostic_files'] = export_diagnostics(predictions, args.report_dir)
    out = write_report(report, args.report_dir, "image_deployed_report")
    print(f"\n[deployed] 报告已写入: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
