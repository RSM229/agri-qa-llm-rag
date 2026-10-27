#!/usr/bin/env python3
"""公开病虫害检测数据集准备脚本(转换为 YOLO 检测格式).

将公开的带框标注数据集统一整理为 Ultralytics YOLO 训练所需结构:
  <out>/<split>/images/xxx.jpg
  <out>/<split>/labels/xxx.txt   (归一化 cx cy w h 格式)
  <out>/data.yaml                (train/val 路径 + 类别名)

支持两种来源:
  roboflow : Roboflow Universe 导出的 YOLO 格式 zip/目录
             (roboflow.com/universe 搜索 "corn disease"/"tomato disease"/"plant disease",
              导出 Annotate->Export 选 "YOLOv12/YOLOv11 (Custom)"; 解压得到的目录即 ROOT)
  coco     : COCO 格式标注 (*.json + images/) 转 YOLO 格式
             (典型: AI Challenger 农作物病虫害检测数据集, 61 类带 bbox)

用法:
  python prepare_yolo_dataset.py --source roboflow --name corn --root <robofow导出目录>
  python prepare_yolo_dataset.py --source coco --name aichallenger \
         --coco-json datasets/raw/aich/annotations.json \
         --coco-images datasets/raw/aich/images --out datasets/images/yolo

产物: datasets/images/yolo/<name>/{train,val,test}/{images,labels} + data.yaml
"""
import argparse
import json
import os
import shutil
import sys
import zipfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_OUT = PROJECT_ROOT / "datasets" / "images" / "yolo"


def read_json(path: Path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def count(path: Path, pattern: str) -> int:
    return len(list(path.glob(pattern)))


def write_roboflow(args):
    """Roboflow 导出的 YOLO 格式目录 -> 整理到 out/<name>."""
    root = Path(args.root)
    if not root.is_dir():
        print(f"[X] 目录不存在: {root}")
        return False

    out = args.out / args.name
    # 若输入本身就是 zip, 先解压
    if root.suffix.lower() == ".zip":
        tmp = out.parent / f"{args.name}_src"
        if tmp.exists():
            shutil.rmtree(tmp)
        with zipfile.ZipFile(root) as z:
            z.extractall(tmp)
        root = tmp

    # 定位 train/valid/test 分片(兼容大小写与嵌套一层)
    splits = {}
    for cand in root.iterdir():
        if not cand.is_dir():
            continue
        low = cand.name.lower()
        for key in ("train", "valid", "val", "test"):
            if low.startswith(key) or low == key:
                splits[key if key != "val" else "valid"] = cand
    if "train" not in splits:
        print("[X] 未找到 train 分片(检查解压目录结构)")
        return False

    out.mkdir(parents=True, exist_ok=True)
    # 原始 data.yaml 中的类别名优先
    src_yaml = next(root.glob("**/data.yaml"), None)
    class_names = []
    if src_yaml:
        for line in src_yaml.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if line.startswith("names") or (line.startswith("nc") and len(class_names)):
                continue
            if line.startswith("- "):
                class_names.append(line[2:].strip().strip("'\""))

    total = 0
    for key, src in splits.items():
        src_img = next((p for p in src.glob("*") if p.is_dir() and p.name.lower() in ("images", "imgs")), None)
        src_lbl = next((p for p in src.glob("*") if p.is_dir() and p.name.lower() in ("labels", "ann")), None)
        if src_img is None or src_lbl is None:
            continue
        dst_img = out / key / "images"
        dst_lbl = out / key / "labels"
        dst_img.mkdir(parents=True, exist_ok=True)
        dst_lbl.mkdir(parents=True, exist_ok=True)
        for img in src_img.rglob("*"):
            if img.suffix.lower() not in (".jpg", ".jpeg", ".png", ".bmp"):
                continue
            shutil.copy2(img, dst_img / img.name)
            lbl = src_lbl / f"{img.stem}.txt"
            if lbl.exists():
                shutil.copy2(lbl, dst_lbl / f"{img.stem}.txt")
        total += count(dst_img, "*.*")
        print(f"  {key}: 图片 {count(dst_img, '*.*')} / 标注 {count(dst_lbl, '*.txt*')}")

    # 补充类别名(若无 data.yaml 则跳过, 训练时可用 --classes 显式指定)
    if not class_names:
        print("[WARN] 未从 data.yaml 读取到类别名, 请用 --classes 'c1 c2 c3' 提供")
    print(f"完成: {out}  图片总数 {total}")
    return True


def coco_to_yolo(ann: dict, img_path: Path, out: Path):
    """单个 COCO 图片的标注 -> YOLO txt 行列表."""
    lines = []
    for a in ann:
        if a.get("is_crowd"):
            continue
        cat_id = a.get("category_id")
        if cat_id not in COCO_ID2YOLO:
            continue
        bbox = a.get("bbox")
        if not bbox:
            continue
        x, y, w, h = bbox
        if w <= 0 or h <= 0:
            continue
        iw, ih = img_size(img_path)
        if iw <= 0 or ih <= 0:
            continue
        cx, cy = x + w / 2, y + h / 2
        lines.append(f"{COCO_ID2YOLO[cat_id]} {cx/iw:.6f} {cy/ih:.6f} {w/iw:.6f} {h/ih:.6f}")
    return lines


IMG_SIZE_CACHE = {}


def img_size(path: Path):
    key = str(path)
    if key in IMG_SIZE_CACHE:
        return IMG_SIZE_CACHE[key]
    from PIL import Image
    try:
        with Image.open(path) as im:
            IMG_SIZE_CACHE[key] = im.size
            return im.size
    except Exception:
        return (0, 0)


def write_coco(args):
    """COCO 格式 -> YOLO 格式."""
    ann = read_json(Path(args.coco_json))
    images = {im["id"]: im for im in ann.get("images", [])}
    categories = ann.get("categories", [])
    global COCO_ID2YOLO
    if args.classes:
        cls_list = [c.strip() for c in args.classes.replace("，", ",").split(",") if c.strip()]
        COCO_ID2YOLO = {cat["id"]: i for i, cat in enumerate(categories) for c in cls_list
                        if cat.get("name", "") == c}
        for cat in categories:
            if cat["id"] in COCO_ID2YOLO:
                print(f"  类别映射: {cat.get('name')} -> {COCO_ID2YOLO[cat['id']]}")
    else:
        COCO_ID2YOLO = {cat["id"]: i for i, cat in enumerate(categories)}

    img_root = Path(args.coco_images)
    ann_by_img = {}
    for a in ann.get("annotations", []):
        ann_by_img.setdefault(a["image_id"], []).append(a)

    out = args.out / args.name
    # COCO 无分片概念, 默认全部进 train + 少量 val
    dst_img = out / "train" / "images"
    dst_lbl = out / "train" / "labels"
    val_img = out / "val" / "images"
    val_lbl = out / "val" / "labels"
    for d in (dst_img, dst_lbl, val_img, val_lbl):
        d.mkdir(parents=True, exist_ok=True)

    n_train = n_val = 0
    for i, (im_id, im) in enumerate(images.items()):
        fp = img_root / im["file_name"]
        if not fp.exists():
            continue
        lines = coco_to_yolo(ann_by_img.get(im_id, []), fp, out)
        if len([l for l in lines]) < 1:
            continue
        # 每 20 张取 1 张进 val
        is_val = (i % 20 == 0)
        (val_lbl if is_val else dst_lbl) / f"{fp.stem}.txt"  # ensure dirs
        if is_val:
            dst_lbl_d, dst_img_d, ctr = val_lbl, val_img, n_val
        else:
            dst_lbl_d, dst_img_d, ctr = dst_lbl, dst_img, n_train
        try:
            shutil.copy2(fp, dst_img_d / fp.name)
        except OSError:
            continue
        with open(dst_lbl_d / f"{fp.stem}.txt", "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        if is_val:
            n_val += 1
        else:
            n_train += 1
        if (n_train + n_val) % 500 == 0:
            print(f"  ... 已处理 {n_train + n_val} 张")

    print(f"  train: {n_train} 张, val: {n_val} 张")
    print(f"完成: {out}")
    return True


def write_data_yaml(args, class_names):
    """生成 data.yaml."""
    name = args.name
    out = args.out / name
    if args.source == "coco":
        class_names = [c.get("name", str(c.get("id"))) for c in
                       read_json(Path(args.coco_json)).get("categories", [])]
        if args.classes:
            cls_list = [c.strip() for c in args.classes.replace("，", ",").split(",") if c.strip()]
            class_names = cls_list
    yaml_path = out / "data.yaml"
    lines = [
        "# 自动生成: prepare_yolo_dataset.py",
        f"path: {out.as_posix()}",
        "train: train/images",
        "val: val/images",
        f"nc: {len(class_names)}",
        "names:",
    ]
    lines += [f"  {i}: {c}" for i, c in enumerate(class_names)]
    yaml_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"data.yaml -> {yaml_path}")
    # 若 val 为空, 提示用 --split-train-val 或后端会自动处理
    if count(out / "val" / "images", "*.*") == 0:
        print("[WARN] val 为空: 训练时建议 train_yolo.py 用 --val-from-train 自动切分")


def main():
    parser = argparse.ArgumentParser(description="公开病虫害检测数据集 → YOLO 格式")
    parser.add_argument("--source", choices=("roboflow", "coco"), required=True)
    parser.add_argument("--name", required=True, help="输出数据集名(目录名)")
    parser.add_argument("--root", help="Roboflow 导出目录或 zip 路径")
    parser.add_argument("--coco-json", help="COCO 标注 json 路径")
    parser.add_argument("--coco-images", help="COCO 图片目录")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help=f"输出根目录(默认 {DEFAULT_OUT})")
    parser.add_argument("--classes", help="可选的类别过滤/重命名, 逗号分隔(如 'corn_blight,corn_rust')")
    args = parser.parse_args()

    args.out = Path(args.out).resolve()
    args.out.mkdir(parents=True, exist_ok=True)

    ok = False
    if args.source == "roboflow":
        if not args.root:
            print("[X] --source roboflow 需要 --root")
            sys.exit(1)
        ok = write_roboflow(args)
    else:
        if not args.coco_json or not args.coco_images:
            print("[X] --source coco 需要 --coco-json 与 --coco-images")
            sys.exit(1)
        ok = write_coco(args)

    if ok:
        write_data_yaml(args, [])


if __name__ == "__main__":
    main()