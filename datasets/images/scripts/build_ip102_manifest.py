#!/usr/bin/env python3
"""将 IP102 数据集(官方 xpwu95/IP102,102 类害虫)登记为三级标注 JSONL 清单。

只登记引用、不复制图片。类别映射依据 ip102_classes_cn.json(classes.txt 的中文参考)。
处理三种常见解压结构:
  1) 数字目录下含图片: .../ip102/1/xxx.jpg  (官方 image_list.txt 亦支持)
  2) 英文类名目录:      .../ip102/rice_leaf_roller/xxx.jpg
  3) 提供 image_list.txt: 每行 "<目录>/<文件> 类别" 或 "<文件> 类别"

标注规则:公开数据集中文名未经植保专家复核,一律 verification=0(待裁定);
映射文件里带"待核实"的类,写入 note 提醒人工核对后再升 L1/L2。
输出:datasets/images/manifests/ip102_manifest.jsonl
"""
import argparse
import json
import os
import re
import sys

IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp")


def load_mapping(mapping_path: str) -> dict:
    with open(mapping_path, encoding="utf-8") as f:
        data = json.load(f)
    crop_cn = data["_meta"]["crop_map"]
    classes = {}
    for idx, item in data["classes"].items():
        classes[int(idx)] = {
            "en": item["en"].strip().lower(),
            "cn": item["cn"],
            "crop": item["crop"],
            "crop_cn": crop_cn.get(item["crop"], "多种作物"),
            "uncertain": "待核实" in item["cn"],
        }
    return classes


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def find_num_dir(root: str) -> dict:
    """递归查找所有分类目录并返回 {class_idx: [dirpath, ...]} 或空。

    兼容三种常见解压结构(0-based 或 1-based,扁平或按 split 嵌套):
      1) .../ip102/1/xxx.jpg           (1-based 扁平)
      2) .../ip102/0/xxx.jpg           (0-based 扁平,目录 0 <=> 类 1)
      3) .../ip102/classification/train/0/xxx.jpg
         (0-based 嵌套,split=train/val/test,目录 i <=> 类 i+1)
    同一类号可能在多个 split(如 train/val/test)下重复出现,因此每个类号保存
    全部匹配目录,再统一按目录名数值归一到 1..102 的类号返回。
    """
    found = {}  # 数值idx -> [dirpath,...]
    split_paths = []  # (类号, relpath)
    has_zero = False
    for dirpath, _dirs, _files in os.walk(root):
        name = os.path.basename(dirpath)
        if name.isdigit() and int(name) <= 102:
            idx = int(name)
            if idx == 0:
                has_zero = True
            split_paths.append((idx, dirpath))
    if not split_paths:
        return {}
    for idx, d in split_paths:
        if has_zero:
            cls = idx + 1 if idx < 102 else idx
        else:
            cls = idx
        if not (1 <= cls <= 102):
            continue
        found.setdefault(cls, []).append(d)
    return found if len(found) >= 20 else {}


def find_name_dir(root: str, classes: dict) -> dict:
    """把英文类名目录模糊匹配到类别号,返回 {idx: dirpath}。"""
    name_to_idx = {norm(c["en"]): idx for idx, c in classes.items()}
    found = {}
    for name in os.listdir(root):
        p = os.path.join(root, name)
        if not os.path.isdir(p):
            continue
        idx = name_to_idx.get(norm(name))
        if idx is None:
            idx = name_to_idx.get(re.sub(r"[_\-]image[s]?$", "", norm(name)))
        if idx:
            found[idx] = p
    return found


def iter_images(root_dir: str, num_dir: dict = None, name_dir: dict = None) -> list:
    """返回 [(idx, relpath, abspath)]。num_dir 值为该类的目录列表(可能跨 split)。"""
    out = []
    if num_dir:
        for idx, dirs in sorted(num_dir.items()):
            for d in dirs:
                for fn in sorted(os.listdir(d)):
                    if os.path.splitext(fn)[1].lower() in IMAGE_EXTS:
                        out.append((idx, os.path.relpath(os.path.join(d, fn), root_dir),
                                    os.path.join(d, fn)))
    if name_dir:
        for idx, d in sorted(name_dir.items()):
            for fn in sorted(os.listdir(d)):
                if os.path.splitext(fn)[1].lower() in IMAGE_EXTS:
                    out.append((idx, os.path.relpath(os.path.join(d, fn), root_dir),
                                os.path.join(d, fn)))
    return out


def parse_image_list(root: str, classes: dict) -> list:
    """官方 image_list.txt: 每行 '<某目录>/<文件> 类别号'。返回 [(idx, rel, abs)]。"""
    out = []
    for fn in ("image_list.txt", "Image_list.txt", "train.txt", "val.txt", "test.txt"):
        p = os.path.join(root, fn)
        if not os.path.exists(p):
            continue
        with open(p, encoding="utf-8", errors="ignore") as f:
            for line in f:
                parts = line.strip().split()
                if len(parts) < 2:
                    continue
                rel, label = parts[0], parts[-1]
                try:
                    idx = int(label)
                except ValueError:
                    continue
                if idx not in classes:
                    continue
                full = os.path.join(root, rel)
                if os.path.exists(full) and os.path.splitext(full)[1].lower() in IMAGE_EXTS:
                    out.append((idx, rel, full))
        if out:
            break
    return out


def build(src_root: str, out_path: str, mapping_path: str) -> int:
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    classes = load_mapping(mapping_path)

    if not os.path.isdir(src_root):
        print(f"[提示] IP102 目录不存在,请先用 download_ip102.py 下载: {src_root}",
              file=sys.stderr)
        return 0

    items = None
    kind = ""
    num_dir = find_num_dir(src_root)
    if num_dir:
        items = iter_images(src_root, num_dir=num_dir)
        kind = "数字类别目录"
    else:
        name_dir = find_name_dir(src_root, classes)
        if name_dir:
            items = iter_images(src_root, name_dir=name_dir)
            kind = "英文类名目录"
    if items is None:
        items = parse_image_list(src_root, classes)
        kind = "image_list.txt"
    if not items:
        print("[失败] 未能识别 IP102 目录结构,请人工确认解压后目录;"
              "支持:数字目录 1..102、英文类名目录、image_list.txt。",
              file=sys.stderr)
        return 0

    uncertain_total = 0
    n = 0
    with open(out_path, "w", encoding="utf-8") as f:
        for idx, rel, _abs in items:
            c = classes[idx]
            if c["uncertain"]:
                uncertain_total += 1
            n += 1
            rec = {
                "image_id": f"ip102_{n:06d}",
                "image_path": os.path.join("datasets", "images", "sources", "ip102", rel),
                "crop": c["crop_cn"],
                "disease": c["cn"],
                "type": "pest",
                "verification": 0,
                "annotator": "IP102(公开数据集)",
                "reviewer": None,
                "verified_at": None,
                "source_dataset": "ip102",
                "note": "IP102 公开类目,中文名待植保专家复核后升L1/L2"
                        + ("; 中文名待核实" if c["uncertain"] else ""),
            }
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    print(f"IP102: 登记 {n} 张({kind}),含待核实中文名 {uncertain_total} 张 -> {out_path}")
    print("提示:verification=0(待裁定),并入报表前请先抽样复核中文类目。")
    return n


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=os.path.abspath(os.path.join(
        os.path.dirname(__file__), "..", "sources", "ip102")))
    ap.add_argument("--mapping", default=os.path.abspath(os.path.join(
        os.path.dirname(__file__), "ip102_classes_cn.json")))
    ap.add_argument("--out", default=os.path.abspath(os.path.join(
        os.path.dirname(__file__), "..", "manifests", "ip102_manifest.jsonl")))
    args = ap.parse_args()
    build(args.src, args.out, args.mapping)