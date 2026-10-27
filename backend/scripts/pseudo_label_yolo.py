#!/usr/bin/env python3
"""GradCAM 伪标签数据闭环: 用已训好的 MobileNetV3 为分类数据自动生成 YOLO 检测框标注.

论文/答辩创新点(数据自增强闭环):
  1. 从 IP102 / PlantVillage / PlantDoc 等仅有图片级标签的分类数据出发
  2. 复用 local_image.py 的 GradCAM 注意力定位(localize_disease_regions)得到疑似病害区域框
  3. 过滤低置信/过小/全覆盖的伪框, 生成 YOLO 训练标注(归一化 txt)
  4. 与公开带框数据集合并, 训练 YOLO 区域检测器 → 检测器再回流新数据 → 迭代

产物: datasets/images/yolo/pseudo/<split>/{images,labels} + 清单
用法:
    python pseudo_label_yolo.py                     # 默认从 IP102 全量生成
    python pseudo_label_yolo.py --max-samples 2000  # 限制处理张数(CPU 冒烟)
    python pseudo_label_yolo.py --source ip102 --split train
    python pseudo_label_yolo.py --source pvpd       # PlantVillage+PlantDoc
    python pseudo_label_yolo.py --top-conf 0.6 --min-conf 0.4  # 框质量阈值
"""
import argparse
import json
import shutil
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
CLASSIFICATION = PROJECT_ROOT / "classification"
SOURCES = PROJECT_ROOT / "datasets" / "images" / "sources"
MANIFEST_DIR = PROJECT_ROOT / "datasets" / "images" / "manifests"
PSEUDO_OUT = PROJECT_ROOT / "datasets" / "images" / "yolo" / "pseudo"

# 默认伪标签类别名(所有区域统一为 "disease_region")
DEFAULT_CLASS = "disease_region"


def load_ip102_samples(split, max_samples):
    """IP102 分类目录 -> [(img_path)]."""
    base = SOURCES / "ip102" / "classification" / split
    if not base.is_dir():
        return []
    imgs = sorted(base.rglob("*.jpg")) + sorted(base.rglob("*.png"))
    return [str(p) for p in imgs[:max_samples]] if max_samples > 0 else [str(p) for p in imgs]


def load_manifest_samples(ds_names, max_samples):
    """从 manifests 加载 PlantVillage/PlantDoc 已复核为病变的图片路径."""
    rows, files = [], []
    for ds in ds_names:
        p = MANIFEST_DIR / f"{ds}_manifest.jsonl"
        if not p.exists():
            continue
        with open(p, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    rows.append(json.loads(line))
    for r in rows:
        if r.get("verification", 0) == 0:
            continue
        label = f"{r.get('crop', '')}|{r.get('disease', '')}"
        if not label or "|健康" in label or "|healthy" in label.lower():
            continue
        fp = PROJECT_ROOT / r["image_path"].replace("\\", "/")
        if fp.exists():
            files.append(str(fp))
    return files[:max_samples] if max_samples > 0 else files


def generate(args):
    # 延迟导入, 便于脚本在无 torch 环境先报数据统计
    from PIL import Image
    import sys as _sys
    sys.path.insert(0, str(PROJECT_ROOT / "backend"))
    from app.services.ai.local_image import localize_disease_regions

    if args.source == "ip102":
        files = load_ip102_samples(args.split, args.max_samples)
    elif args.source == "pvpd":
        files = load_manifest_samples(["plantvillage", "plantdoc"], args.max_samples)
    else:
        raise ValueError(f"未知来源: {args.source}")

    print(f"待处理图片: {len(files)} 张 (来源={args.source}, 分片={args.split})")
    if not files:
        print("[X] 无可用图片, 请检查路径")
        return False

    out_train_img = PSEUDO_OUT / "train" / "images"
    out_train_lbl = PSEUDO_OUT / "train" / "labels"
    for d in (out_train_img, out_train_lbl):
        d.mkdir(parents=True, exist_ok=True)

    n_ok, n_skip = 0, 0
    box_log = PSEUDO_OUT / "pseudo_labels.jsonl"
    for i, fp in enumerate(files):
        try:
            img = Image.open(fp).convert("RGB")
        except Exception:
            n_skip += 1
            continue

        res = localize_disease_regions(
            img, quantile=args.quantile, min_frac=args.min_frac, max_boxes=args.max_boxes,
        )
        boxes = [b for b in res.get("boxes", []) if b.get("confidence", 0) >= args.min_conf]
        if not boxes:
            n_skip += 1
            continue

        # 复制图片 + 写 YOLO 标注
        w, h = img.size
        src = Path(fp)
        dst_name = f"pseudo_{src.stem}_{src.parent.name}{src.suffix}"
        shutil.copy2(src, out_train_img / dst_name)
        lines = []
        for b in boxes:
            cx = (b["x1"] + b["x2"]) / 2 / w
            cy = (b["y1"] + b["y2"]) / 2 / h
            bw = (b["x2"] - b["x1"]) / w
            bh = (b["y2"] - b["y1"]) / h
            lines.append(f"0 {cx:.6f} {cy:.6f} {bw:.6f} {bh:.6f}")
        (out_train_lbl / f"{Path(dst_name).stem}.txt").write_text("\n".join(lines), encoding="utf-8")
        with open(box_log, "a", encoding="utf-8") as f:
            f.write(json.dumps({
                "src": fp, "dst": str(out_train_img / dst_name),
                "boxes": boxes, "width": w, "height": h, "source": "gradcam",
            }, ensure_ascii=False) + "\n")
        n_ok += 1
        if (i + 1) % 200 == 0:
            print(f"  ... 已处理 {i+1}/{len(files)}  产框 {n_ok} 跳过 {n_skip}")

    # 生成 data.yaml
    yaml_path = PSEUDO_OUT / "data.yaml"
    yaml_path.write_text(
        "\n".join([
            "# 自动生成: pseudo_label_yolo.py (GradCAM 伪标签数据闭环)",
            f"path: {PSEUDO_OUT.as_posix()}",
            "train: train/images",
            f"val: train/images",  # 伪标签数据不单独做 val, 用 --val-from-train
            f"nc: 1",
            "names:",
            f"  0: {args.class_name}",
        ]) + "\n", encoding="utf-8")

    print(f"\n完成: 生成 {n_ok} 张伪标注图, 跳过 {n_skip} 张")
    print(f"输出: {PSEUDO_OUT}")
    print(f"清单: {box_log}")
    if n_ok == 0:
        print("[WARN] 未生成任何伪标签, 可能原因: MobileNetV3 模型未训练 / 图片质量问题")
        print("       先运行 backend/scripts/train_mobilenet.py 生成模型后再试")
        return False
    print("提示: 与公开数据集合并后使用 train_yolo.py --val-from-train 训练")
    return n_ok


def main():
    parser = argparse.ArgumentParser(description="GradCAM 伪标签数据闭环")
    parser.add_argument("--source", choices=("ip102", "pvpd"), default="ip102")
    parser.add_argument("--split", default="train", help="IP102 分片: train/val/test")
    parser.add_argument("--max-samples", type=int, default=0, help="限制处理张数(0=全量, CPU 建议 <=3000)")
    parser.add_argument("--quantile", type=float, default=0.6, help="GradCAM 热力值分位阈值(0~1, 越高框越聚焦)")
    parser.add_argument("--min-conf", type=float, default=0.4, help="伪框最低置信度")
    parser.add_argument("--min-frac", type=float, default=0.02, help="框最小面积占比")
    parser.add_argument("--max-boxes", type=int, default=3, help="单图最多保留框数")
    parser.add_argument("--class-name", default=DEFAULT_CLASS)
    args = parser.parse_args()
    generate(args)


if __name__ == "__main__":
    main()