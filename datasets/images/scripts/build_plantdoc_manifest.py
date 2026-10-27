#!/usr/bin/env python3
"""将 PlantDoc 数据集整理为三级标注 JSONL 清单(不复制图片,仅登记引用)。

PlantDoc 为田间实拍图,部分类为健康叶(作为负样本保留)。类名中含义不确定的
类别标记 verification=0(待人工裁定),禁止直接进入训练集。
输出:datasets/images/manifests/plantdoc_manifest.jsonl
"""
import argparse
import json
import os
import sys

# PlantDoc 类名 -> (作物, 病虫害, 类型, 是否待裁定)
FOLDER_MAP = {
    "Apple leaf": ("苹果", "健康", "healthy", 0),
    "Apple rust leaf": ("苹果", "锈病", "disease", 1),
    "Apple Scab Leaf": ("苹果", "黑星病", "disease", 1),
    "Bell_pepper leaf": ("辣椒", "健康", "healthy", 0),
    "Bell_pepper leaf spot": ("辣椒", "细菌性斑点病", "disease", 1),
    "Blueberry leaf": ("蓝莓", "健康", "healthy", 0),
    "Cherry leaf": ("樱桃", "健康", "healthy", 0),
    "Corn Gray leaf spot": ("玉米", "灰斑病", "disease", 1),
    "Corn leaf blight": ("玉米", "大斑病", "disease", 0),
    "Corn rust leaf": ("玉米", "锈病", "disease", 1),
    "grape leaf": ("葡萄", "健康", "healthy", 0),
    "grape leaf black rot": ("葡萄", "黑腐病", "disease", 1),
    "Peach leaf": ("桃", "桃叶病害(待标定)", "disease", 0),
    "Potato leaf early blight": ("马铃薯", "早疫病", "disease", 1),
    "Potato leaf late blight": ("马铃薯", "晚疫病", "disease", 1),
    "Raspberry leaf": ("覆盆子", "健康", "healthy", 0),
    "Soyabean leaf": ("大豆", "健康", "healthy", 0),
    "Squash Powdery mildew leaf": ("南瓜", "白粉病", "disease", 1),
    "Strawberry leaf": ("草莓", "健康", "healthy", 0),
    "Tomato Early blight leaf": ("番茄", "早疫病", "disease", 1),
    "Tomato leaf": ("番茄", "健康", "healthy", 0),
    "Tomato leaf bacterial spot": ("番茄", "细菌性斑点病", "disease", 1),
    "Tomato leaf late blight": ("番茄", "晚疫病", "disease", 1),
    "Tomato leaf mosaic virus": ("番茄", "花叶病毒病", "disease", 1),
    "Tomato leaf yellow virus": ("番茄", "黄化曲叶病毒病", "disease", 0),
    "Tomato mold leaf": ("番茄", "叶霉病", "disease", 1),
    "Tomato Septoria leaf spot": ("番茄", "斑枯病", "disease", 1),
    "Tomato two spotted spider mites leaf": ("番茄", "二斑叶螨", "pest", 1),
}

IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp")


def main(src_root: str, out_path: str) -> int:
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    n = 0
    with open(out_path, "w", encoding="utf-8") as f:
        for split in ("train", "test"):
            split_root = os.path.join(src_root, split)
            if not os.path.isdir(split_root):
                continue
            for folder in sorted(os.listdir(split_root)):
                folder_path = os.path.join(split_root, folder)
                if not os.path.isdir(folder_path):
                    continue
                key = folder.strip()
                if key not in FOLDER_MAP:
                    print(f"[跳过]未映射类别: {split}/{folder}", file=sys.stderr)
                    continue
                crop, disease, dtype, verification = FOLDER_MAP[key]
                for img in sorted(os.listdir(folder_path)):
                    if os.path.splitext(img)[1].lower() not in IMAGE_EXTS:
                        continue
                    n += 1
                    rel = os.path.join("datasets", "images", "sources", "plantdoc", split, folder, img)
                    rec = {
                        "image_id": f"pdoc_{n:06d}",
                        "image_path": rel,
                        "crop": crop,
                        "disease": disease,
                        "type": dtype,
                        "verification": verification,
                        "annotator": "PlantDoc(公开数据集)",
                        "reviewer": None,
                        "verified_at": None,
                        "source_dataset": "plantdoc",
                        "note": "田间实拍;verification=0 类别待农技人员/专家裁定"
                                if verification == 0 else "公开数据集原始类别,专家复核后升级L2",
                    }
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print(f"PlantDoc: 已登记 {n} 张 -> {out_path}")
    return n


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=os.path.abspath(os.path.join(
        os.path.dirname(__file__), "..", "sources", "plantdoc")))
    ap.add_argument("--out", default=os.path.abspath(os.path.join(
        os.path.dirname(__file__), "..", "manifests", "plantdoc_manifest.jsonl")))
    args = ap.parse_args()
    main(args.src, args.out)