#!/usr/bin/env python3
"""将地方农技站/农科院收集的照片批量登记到标注清单(广东特色作物采集入口)。

图片放置约定:  images/collections/gd/<来源>/<crop>_<disease>/xxx.jpg
登记时按目录名自动填入 crop/disease(需匹配 labels/crop_disease_kb.yaml 词表),
verification 默认 0(未标注),由农技人员随后在标注表中填写 L1,再交专家复核升 L2。

附带功能:
  1) scan   列出待登记图片,按词表自动匹配作物/病虫害
  2) build  生成 gd_collection_manifest.jsonl(pre-标注,verification=0)
  3) verify 需要农技人员确认,故在 jsonl 的 note 标注"待农技人员标注"
"""
import argparse
import json
import os
import re
import sys

IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp")

# 词表轻量副本: 便于目录名到标准名匹配(crop, disease)
KB = [
    ("水稻", "稻飞虱"), ("水稻", "稻瘟病"), ("水稻", "水稻纹枯病"),
    ("水稻", "稻纵卷叶螟"), ("水稻", "二化螟"),
    ("柑橘", "柑橘黄龙病"), ("柑橘", "柑橘红蜘蛛"), ("柑橘", "柑橘溃疡病"),
    ("柑橘", "柑橘木虱"),
    ("荔枝", "荔枝蒂蛀虫"), ("荔枝", "荔枝霜疫霉病"),
    ("香蕉", "香蕉枯萎病"), ("香蕉", "香蕉叶斑病"), ("香蕉", "香蕉象甲"),
    ("玉米", "草地贪夜蛾"), ("玉米", "玉米大斑病"), ("玉米", "玉米灰斑病"),
    ("玉米", "玉米锈病"),
    ("番茄", "早疫病"), ("番茄", "晚疫病"), ("番茄", "细菌性斑点病"),
    ("番茄", "叶霉病"), ("番茄", "斑枯病"), ("番茄", "黄化曲叶病毒病"),
    ("番茄", "二斑叶螨"),
    ("辣椒", "细菌性斑点病"),
    ("马铃薯", "早疫病"), ("马铃薯", "晚疫病"),
]


def match_dirname(name: str):
    """尝试把目录名匹配到 (crop, disease)。"""
    for crop, disease in KB:
        if crop in name and (disease in name or
                             any(k in name for k in disease.replace("病", "").split()) and disease[:2] in name):
            return crop, disease
    for crop, _ in KB:
        if crop in name:
            return crop, None
    return None, None


def scan(root: str) -> list:
    items = []
    for dirpath, _dirs, files in os.walk(root):
        for fn in sorted(files):
            if os.path.splitext(fn)[1].lower() not in IMAGE_EXTS:
                continue
            folder = os.path.basename(dirpath)
            crop, disease = match_dirname(folder)
            items.append({"path": os.path.relpath(os.path.join(dirpath, fn), root),
                          "crop": crop, "disease": disease})
    return items


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=os.path.abspath(os.path.join(
        os.path.dirname(__file__), "..", "collections", "gd")))
    ap.add_argument("--out", default=os.path.abspath(os.path.join(
        os.path.dirname(__file__), "..", "manifests", "gd_collection_manifest.jsonl")))
    args = ap.parse_args()

    if not os.path.isdir(args.root):
        print(f"[提示] 采集目录不存在(可创建后放入照片): {args.root}", file=sys.stderr)
        sys.exit(0)

    items = scan(args.root)
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    n = 0
    unmatched = 0
    with open(args.out, "w", encoding="utf-8") as f:
        for it in items:
            if not it["crop"] or not it["disease"]:
                unmatched += 1
                continue
            n += 1
            rec = {
                "image_id": f"gd_{n:05d}",
                "image_path": os.path.join("datasets", "images", "collections", "gd", it["path"]),
                "crop": it["crop"],
                "disease": it["disease"],
                "type": "pest" if it["disease"] in ("稻飞虱", "稻纵卷叶螟", "二化螟", "柑橘红蜘蛛",
                                                     "柑橘木虱", "荔枝蒂蛀虫", "香蕉象甲", "草地贪夜蛾",
                                                     "二斑叶螨") else "disease",
                "verification": 0,
                "annotator": "(待农技人员)",
                "reviewer": None,
                "verified_at": None,
                "source_dataset": "gd_collection",
                "note": "待农技人员标注(L1)后由专家复核升L2",
            }
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print(f"gd_collection: 已登记 {n} 张 -> {args.out}")
    if unmatched:
        print(f"[注意] {unmatched} 张无法按目录名匹配到作物/病虫害,已跳过。"
              f"请按 '作物_病虫害' 命名目录重新组织。", file=sys.stderr)


if __name__ == "__main__":
    main()