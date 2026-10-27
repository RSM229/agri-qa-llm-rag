#!/usr/bin/env python3
"""将 PlantVillage 数据集整理为三级标注 JSONL 清单(不复制图片,仅登记引用)。

标注规则:公开数据集类别视作"机构发布级"= L1(verification=1),专家复核后升级 L2。
输入:PlantVillage 目录(外层,含15个作物类别子目录)
输出:datasets/images/manifests/plantvillage_manifest.jsonl
"""
import argparse
import json
import os
import sys
from datetime import datetime

# PlantVillage 文件夹 -> (作物, 病虫害, 类型)
FOLDER_MAP = {
    "Tomato_Bacterial_spot": ("番茄", "细菌性斑点病", "disease"),
    "Tomato_Early_blight": ("番茄", "早疫病", "disease"),
    "Tomato_healthy": ("番茄", "健康", "healthy"),
    "Tomato_Late_blight": ("番茄", "晚疫病", "disease"),
    "Tomato_Leaf_Mold": ("番茄", "叶霉病", "disease"),
    "Tomato_Septoria_leaf_spot": ("番茄", "斑枯病", "disease"),
    "Tomato_Spider_mites_Two_spotted_spider_mite": ("番茄", "二斑叶螨", "pest"),
    "Tomato__Target_Spot": ("番茄", "靶斑病", "disease"),
    "Tomato__Tomato_mosaic_virus": ("番茄", "花叶病毒病", "disease"),
    "Tomato__Tomato_YellowLeaf__Curl_Virus": ("番茄", "黄化曲叶病毒病", "disease"),
    "Pepper__bell___Bacterial_spot": ("辣椒", "细菌性斑点病", "disease"),
    "Pepper__bell___healthy": ("辣椒", "健康", "healthy"),
    "Potato___Early_blight": ("马铃薯", "早疫病", "disease"),
    "Potato___healthy": ("马铃薯", "健康", "healthy"),
    "Potato___Late_blight": ("马铃薯", "晚疫病", "disease"),
}

IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp")


def build(src_root: str, out_path: str) -> int:
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    n = 0
    with open(out_path, "w", encoding="utf-8") as f:
        for folder in sorted(os.listdir(src_root)):
            folder_path = os.path.join(src_root, folder)
            if not os.path.isdir(folder_path):
                continue  # 跳过非目录项
            if folder not in FOLDER_MAP:
                print(f"[跳过]未映射的类别目录: {folder}", file=sys.stderr)
                continue
            crop, disease, dtype = FOLDER_MAP[folder]
            for img in sorted(os.listdir(folder_path)):
                ext = os.path.splitext(img)[1].lower()
                if ext not in IMAGE_EXTS:
                    continue
                n += 1
                rel = os.path.join("datasets", "images", "sources", "plantvillage", folder, img)
                rec = {
                    "image_id": f"pv_{n:06d}",
                    "image_path": rel,
                    "crop": crop,
                    "disease": disease,
                    "type": dtype,
                    "verification": 1,
                    "annotator": "PlantVillage(公开数据集)",
                    "reviewer": None,
                    "verified_at": None,
                    "source_dataset": "plantvillage",
                    "note": "公开数据集原始类别,专家复核后升级L2",
                }
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print(f"PlantVillage: 已登记 {n} 张 -> {out_path}")
    return n


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=os.path.abspath(os.path.join(
        os.path.dirname(__file__), "..", "sources", "plantvillage")))
    ap.add_argument("--out", default=os.path.abspath(os.path.join(
        os.path.dirname(__file__), "..", "manifests", "plantvillage_manifest.jsonl")))
    args = ap.parse_args()
    build(args.src, args.out)