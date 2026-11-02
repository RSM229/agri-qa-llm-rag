"""把 IP102 官方检测标注 (VOC XML) 转成 YOLO 格式, 不复制图片.

数据来源: ModelScope OmniData/IP102 的 Detection/VOC2007/Annotations.tar
  - 18,976 个 VOC XML, 农业专家人工标注边界框 (不是 GradCAM 伪标签)
  - 覆盖 IP102 全部类别, 与项目里 MobileNetV3 分类模型同源

设计取舍:
  ultralytics 的 img2label_paths 规则是"把路径里的 /images/ 换成 /labels/,
  不含该片段时直接把扩展名换成 .txt"。所以只要把 xxx.txt 写在 xxx.jpg 旁边,
  就能直接被识别, 完全不需要复制 1.5 万张图片(上一版复制方案在 Windows 挂载上
  要跑一小时)。train/val 改用路径列表 txt, 也不建 images/labels 目录树。

任务定义: nc=1 (pest_region)。系统中检测器只负责"哪里有害虫/病灶",
哪一类仍由 MobileNetV3(117 类) 判定, 因此不需要 102 类检测头。

用法:
  python voc2yolo_ip102.py --src /workspace/datasets/images/yolo/ip102_det
"""

from __future__ import annotations

import argparse
import random
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

import yaml


def build_image_index(img_dir: Path) -> dict[str, Path]:
    """一次 listdir 建立 stem -> 路径 的索引, 避免逐文件 stat。"""
    idx: dict[str, Path] = {}
    for p in img_dir.iterdir():
        if p.suffix.lower() in (".jpg", ".jpeg", ".png"):
            idx.setdefault(p.stem, p)
    return idx


def parse_xml(xml_path: Path) -> dict | None:
    try:
        root = ET.parse(xml_path).getroot()
    except Exception:
        return None

    fn = root.findtext("filename")
    if not fn:
        return None
    stem = fn.strip()

    size = root.find("size")
    if size is None:
        return None
    try:
        w = int(float(size.findtext("width", "0")))
        h = int(float(size.findtext("height", "0")))
    except (TypeError, ValueError):
        return None
    if w <= 0 or h <= 0:
        return None

    objs = []
    for obj in root.findall("object"):
        name = (obj.findtext("name") or "").strip()
        bb = obj.find("bndbox")
        if bb is None:
            continue
        try:
            x1 = float(bb.findtext("xmin"))
            y1 = float(bb.findtext("ymin"))
            x2 = float(bb.findtext("xmax"))
            y2 = float(bb.findtext("ymax"))
        except (TypeError, ValueError):
            continue
        x1, x2 = max(0.0, min(x1, w)), max(0.0, min(x2, w))
        y1, y2 = max(0.0, min(y1, h)), max(0.0, min(y2, h))
        bw, bh = x2 - x1, y2 - y1
        if bw <= 1 or bh <= 1:
            continue
        objs.append((name, x1, y1, bw, bh))

    if not objs:
        return None
    return {"stem": stem, "width": w, "height": h, "objects": objs}


def main() -> int:
    ap = argparse.ArgumentParser(description="IP102 VOC -> YOLO (nc=1, 不复制图片)")
    ap.add_argument("--src", required=True, help="含 Annotations/ 与 JPEGImages/ 的目录")
    ap.add_argument("--val-ratio", type=float, default=0.2)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    src = Path(args.src).resolve()
    ann_dir = src / "Annotations"
    img_dir = src / "JPEGImages"
    if not ann_dir.is_dir() or not img_dir.is_dir():
        print(f"[X] 目录不完整: {ann_dir} / {img_dir}")
        return 2

    print("建立图片索引 ...")
    img_index = build_image_index(img_dir)
    print(f"  图片: {len(img_index)} 张")

    xmls = sorted(ann_dir.glob("*.xml"))
    print(f"标注: {len(xmls)} 个 XML")

    records = []
    missing = 0
    no_box = 0
    for x in xmls:
        rec = parse_xml(x)
        if rec is None:
            no_box += 1
            continue
        img = img_index.get(rec["stem"])
        if img is None:
            missing += 1
            continue
        rec["img"] = img
        records.append(rec)

    print(f"可用样本: {len(records)}  (缺图 {missing}, 无有效框 {no_box})")
    if not records:
        return 2

    random.Random(args.seed).shuffle(records)
    n_val = max(1, int(len(records) * args.val_ratio))
    val_set, train_set = records[:n_val], records[n_val:]

    cls_counter: Counter = Counter()
    boxes_total = 0
    areas = []

    def write_set(items):
        nonlocal boxes_total
        paths = []
        for rec in items:
            w, h = rec["width"], rec["height"]
            lines = []
            for name, x1, y1, bw, bh in rec["objects"]:
                lines.append(
                    f"0 {(x1 + bw / 2) / w:.6f} {(y1 + bh / 2) / h:.6f} "
                    f"{bw / w:.6f} {bh / h:.6f}")
                cls_counter[name] += 1
                boxes_total += 1
                areas.append(bw * bh / (w * h))
            if not lines:
                continue
            # label 与图片同目录同名, ultralytics 会自动识别
            rec["img"].with_suffix(".txt").write_text(
                "\n".join(lines) + "\n", encoding="utf-8")
            paths.append(str(rec["img"]))
        return paths

    print("写入 label (与图片同目录) ...")
    train_paths = write_set(train_set)
    val_paths = write_set(val_set)

    (src / "train.txt").write_text("\n".join(train_paths) + "\n", encoding="utf-8")
    (src / "val.txt").write_text("\n".join(val_paths) + "\n", encoding="utf-8")

    yaml_path = src / "data.yaml"
    yaml_path.write_text(yaml.safe_dump({
        "path": str(src),
        "train": "train.txt",
        "val": "val.txt",
        "nc": 1,
        "names": {0: "pest_region"},
    }, allow_unicode=True, sort_keys=False), encoding="utf-8")

    areas.sort()
    print("\n=== 转换完成 ===")
    print(f"  train: {len(train_paths)} 张    val: {len(val_paths)} 张")
    print(f"  框总数: {boxes_total}  (平均 {boxes_total / max(len(records), 1):.2f} 框/图)")
    print(f"  框面积 中位数 {areas[len(areas)//2]:.4f}  p90 {areas[int(len(areas)*0.9)]:.4f}")
    print(f"  覆盖 IP102 原始类别: {len(cls_counter)} 类")
    print(f"  top8 类别: {cls_counter.most_common(8)}")
    print(f"  data.yaml: {yaml_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
