"""为 v2 伪标签建立独立的 train/val 切分, 并写出 data.yaml.

为什么单独切分: v1 的 data.yaml 写的是 val: train/images, 与训练集完全同一份,
train_yolo.split_train_val 检测到 val 路径存在就直接返回、不做切分,
导致 mAP 在训练集上自评, 指标虚高。这里显式切出独立 val, 指标才可信。
"""

import json
import random
import shutil
import sys
from pathlib import Path

import yaml

root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/workspace/datasets/images/yolo/pseudo_v2")
val_ratio = float(sys.argv[2]) if len(sys.argv) > 2 else 0.2
seed = int(sys.argv[3]) if len(sys.argv) > 3 else 42

train_img_dir = root / "train" / "images"
train_lbl_dir = root / "train" / "labels"
val_img_dir = root / "val" / "images"
val_lbl_dir = root / "val" / "labels"

imgs = sorted([p for p in train_img_dir.iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png")])
if not imgs:
    print(f"[X] 无图片: {train_img_dir}")
    sys.exit(2)

# 有标签的才参与切分
imgs = [p for p in imgs if (train_lbl_dir / f"{p.stem}.txt").exists()]
random.Random(seed).shuffle(imgs)

n_val = max(1, int(len(imgs) * val_ratio))
val_imgs = imgs[:n_val]

val_img_dir.mkdir(parents=True, exist_ok=True)
val_lbl_dir.mkdir(parents=True, exist_ok=True)

moved = 0
for p in val_imgs:
    lbl = train_lbl_dir / f"{p.stem}.txt"
    if not lbl.exists():
        continue
    shutil.move(str(p), str(val_img_dir / p.name))
    shutil.move(str(lbl), str(val_lbl_dir / lbl.name))
    moved += 1

n_train = len(list(train_img_dir.iterdir()))
yaml_path = root / "data.yaml"
cfg = {
    "path": str(root),
    "train": "train/images",
    "val": "val/images",
    "nc": 1,
    "names": {0: "disease_region"},
}
yaml_path.write_text(yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False), encoding="utf-8")

print(f"切分完成: train={n_train}  val={moved}  (val_ratio={val_ratio}, seed={seed})")
print(f"data.yaml -> {yaml_path}")
print(yaml_path.read_text(encoding="utf-8"))
