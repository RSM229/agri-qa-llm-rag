#!/usr/bin/env python3
"""数据集打包脚本: 将统一后的数据集打包成 tar, 便于上传到 GPU 云实例训练。

支持的打包目标(dataset):
  ip102 : datasets/images/sources/ip102/classification  (train/val/test 分类目录)
  pvpd  : PlantVillage + PlantDoc(由 manifests 解析出的有效图片) 打成扁平目录
  all   : ip102 + pvpd 全部

产物: <项目根>/datasets/images/packages/<dataset>.tar(.gz 可选)
用法:
    python package_dataset.py --dataset ip102
    python package_dataset.py --dataset ip102 --compress
    python package_dataset.py --dataset pvpd
    python package_dataset.py --dataset all
"""
import argparse
import json
import os
import sys
import tarfile
from collections import defaultdict
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
SOURCES = PROJECT_ROOT / "datasets" / "images" / "sources"
MANIFEST_DIR = PROJECT_ROOT / "datasets" / "images" / "manifests"
PACKAGE_DIR = PROJECT_ROOT / "datasets" / "images" / "packages"

IP102_CLS = SOURCES / "ip102" / "classification"


def collect_ip102():
    """收集 IP102 分类目录下所有样本 -> [(arc_path_relative_to_tar_root, real_path)]"""
    items = []
    for split in ("train", "val", "test"):
        split_dir = IP102_CLS / split
        if not split_dir.is_dir():
            continue
        for cls_dir in sorted(split_dir.iterdir()):
            if not cls_dir.is_dir():
                continue
            for ext in ("*.jpg", "*.png"):
                for img in cls_dir.glob(ext):
                    # tar 内目录与 train_mobilenet.py 期望一致:
                    #   .../ip102/classification/<split>/<cls>/<name>.jpg
                    rel = Path("ip102") / "classification" / split / cls_dir.name / img.name
                    items.append((rel, img))
    return items


def collect_manifest(ds_names):
    """从 manifests 收集 PlantVillage/PlantDoc 有效图 -> 扁平目录 pvpd/<新名>.<ext>"""
    rows = []
    for ds in ds_names:
        p = MANIFEST_DIR / f"{ds}_manifest.jsonl"
        if not p.exists():
            continue
        with open(p, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    rows.append(json.loads(line))
    seen_names = set()
    items = []
    for r in rows:
        if r.get("verification", 0) == 0:
            continue
        label = f"{r.get('crop', '')}|{r.get('disease', '')}"
        if not label or "|健康" in label:
            continue
        fp = PROJECT_ROOT / r["image_path"].replace("\\", "/")
        if not fp.exists():
            continue
        # 扁平名: crop_disease_<idx>.<ext>, 避免中文/重复
        safe_label = label.replace("|", "_").replace("/", "_").replace(" ", "")
        idx = 0
        while True:
            leaf = f"{safe_label}_{idx}{fp.suffix.lower()}"
            if leaf not in seen_names:
                seen_names.add(leaf)
                break
            idx += 1
        rel = Path("pvpd") / leaf
        items.append((rel, fp))
    return items


def main():
    parser = argparse.ArgumentParser(description="数据集打包脚本")
    parser.add_argument("--dataset", choices=("ip102", "pvpd", "all"), default="ip102")
    parser.add_argument("--compress", action="store_true", help="使用 gzip 压缩(.tar.gz)")
    parser.add_argument("--dry-run", action="store_true", help="仅统计数量,不生成文件")
    args = parser.parse_args()

    items = []
    if args.dataset in ("ip102", "all"):
        ip = collect_ip102()
        print(f"IP102: {len(ip)} 张")
        items.extend(ip)
    if args.dataset in ("pvpd", "all"):
        pv = collect_manifest(["plantvillage", "plantdoc"])
        print(f"PlantVillage+PlantDoc: {len(pv)} 张")
        items.extend(pv)

    if args.dry_run:
        by_ext = defaultdict(int)
        for _, fp in items:
            by_ext[fp.suffix.lower()] += 1
        print(f"\n总计: {len(items)} 张")
        for ext, c in sorted(by_ext.items()):
            print(f"  {ext}: {c}")
        est_gb = sum(fp.stat().st_size for _, fp in items) / 1024**3
        print(f"估算体积: {est_gb:.2f} GB")
        return

    PACKAGE_DIR.mkdir(parents=True, exist_ok=True)
    suffix = ".tar.gz" if args.compress else ".tar"
    out_path = PACKAGE_DIR / f"{args.dataset}{suffix}"
    mode = "w:gz" if args.compress else "w"

    print(f"\n开始打包 {len(items)} 张到 {out_path} ...")
    done = 0
    with tarfile.open(out_path, mode) as tar:
        for rel, fp in items:
            try:
                tar.add(str(fp), arcname=str(rel))
            except Exception as e:
                print(f"  [skip] {fp.name}: {e}")
            done += 1
            if done % 5000 == 0:
                print(f"  ... {done}/{len(items)}")
    size = out_path.stat().st_size / 1024**3
    print(f"完成! 打包 {done} 张, 文件大小 {size:.2f} GB")
    print(f"路径: {out_path}")


if __name__ == "__main__":
    main()
