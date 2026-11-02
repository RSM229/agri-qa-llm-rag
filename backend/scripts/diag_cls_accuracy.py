# -*- coding: utf-8 -*-
"""分类模型真实准确率诊断（正确映射版）。

关键：模型输出索引 = 类别名在 labels.json 中「排序后」的位置，
不是分类目录名（IP102 cls_id）。train_mobilenet.py: all_labels = sorted(all_label_set)。
"""
import base64
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, "/app")

from app.services.ai.local_image import classify_image  # noqa: E402

ROOT = Path("/workspace/datasets/images/sources/ip102/classification/test")
labels = json.load(open("/app/data/image_model/labels.json", encoding="utf-8"))


def build_mapping():
    cls = json.load(open("/workspace/datasets/images/scripts/ip102_classes_cn.json", encoding="utf-8"))
    cm = cls["_meta"]["crop_map"]
    m = {}
    for k, v in cls["classes"].items():
        label = f"{cm.get(v.get('crop'), '多种作物')}|{v.get('cn')}"
        if label in labels:
            m[int(k)] = label
    return m


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 40
    mapping = build_mapping()
    print(f"映射成功 {len(mapping)} 类（共 {len(labels)} 类）")

    dirs = [d for d in sorted(ROOT.iterdir()) if d.is_dir()]
    picks = []
    for d in dirs:
        try:
            cid = int(d.name)
        except ValueError:
            continue
        if cid not in mapping:
            continue
        imgs = sorted([p for p in d.iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png")])
        if imgs:
            picks.append((random.Random(cid).choice(imgs), mapping[cid]))
    random.Random(11).shuffle(picks)
    picks = picks[:n]

    hit = 0
    rows = []
    for p, gt in picks:
        r = classify_image(base64.b64encode(p.read_bytes()).decode(), top_k=1)
        top = (r.get("top_k") or [{}])[0]
        pred = f"{top.get('crop')}|{top.get('disease')}"
        ok = pred == gt
        hit += ok
        rows.append({"file": p.name, "gt": gt, "pred": pred,
                     "conf": r.get("confidence"), "ok": ok})

    tot = len(rows)
    print(f"\n样本 {tot} | top-1 准确率 = {hit}/{tot} = {hit*100/max(1,tot):.1f}%")
    for r in rows[:15]:
        print(f"  {'✓' if r['ok'] else '✗'} {r['file']:<12} 真值={r['gt']:<22} 预测={r['pred']} conf={r['conf']}")
    Path("/workspace/outputs/cls_accuracy.json").write_text(
        json.dumps({"total": tot, "hit": hit, "acc": hit / max(1, tot), "rows": rows},
                   ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
