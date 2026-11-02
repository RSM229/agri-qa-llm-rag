#!/usr/bin/env python3
"""YOLOv11 病虫害区域检测训练脚本.

用于训练"疑似病害区域定位"模型, 与 MobileNetV3 分类器深度集成:
  image_diagnosis.py 先由本模型检出疑似病害区域(边界框),
  再由 MobileNetV3 对每个区域/全局进行分类。

与参考仓库(steevian/yolov11-crop-disease-detection)的区别:
  - 这里 YOLO 只负责 LOCATION(区域检出), 类别为病害区域/病斑等粗粒度;
    病虫害细分类交给已有的 MobileNetV3 (如 作物|病虫害 标签)。
  - 因此类别数一般远小于 102 (常为 1~5 类), 训练更快、标注需求更低。

数据准备(公开带框数据集 → YOLO 格式):
  python prepare_yolo_dataset.py --source roboflow --name corn --root <导出目录>
  python prepare_yolo_dataset.py --source coco --name aich --coco-json ... --coco-images ...

伪标签数据闭环(GradCAM 自动产框, 用于扩充训练集):
  python pseudo_label_yolo.py --max-samples 2000       # → datasets/images/yolo/pseudo

训练:
  python train_yolo.py --data datasets/images/yolo/corn/data.yaml
  python train_yolo.py --data ... --model yolo11s --epochs 50 --imgsz 640
  python train_yolo.py --data ... --val-from-train     # data.yaml 无 val 时自动从 train 切 10%

部署: 训练产物 best.pt 自动复制到 backend/data/image_model/cropdisease_yolo.pt,
       local_yolo.py 引用该路径后即可在系统中生效。
"""
import argparse
import shutil
import sys
from pathlib import Path

import yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
MODEL_DIR = PROJECT_ROOT / "backend" / "data" / "image_model"
DEFAULT_ARTIFACT = MODEL_DIR / "cropdisease_yolo.pt"
RESULT_DIR = PROJECT_ROOT / "backend" / "data" / "yolo_runs"


def find_best(project: Path) -> Path | None:
    """从 Ultralytics runs 目录找最佳权重 best.pt."""
    for p in sorted(project.rglob("best.pt")):
        return p
    return None


def split_train_val(data_yaml: Path, val_ratio: float = 0.1):
    """data.yaml 无 val 分片时, 从 train 复制出 val 分片(仅首次)."""
    data = yaml.safe_load(data_yaml.read_text(encoding="utf-8"))
    base = Path(data.get("path", data_yaml.parent))
    train_imgs = Path(str(data["train"])) if not Path(str(data["train"])).is_absolute() \
        else Path(data["train"])
    train_imgs = (base / train_imgs).resolve()

    val_name = data.get("val")
    if val_name and (base / str(val_name)).exists():
        return data_yaml, 0

    tr_imgs = train_imgs if train_imgs.name == "images" else train_imgs / "images"
    tr_lbls = tr_imgs.parent / "labels"
    if not tr_imgs.is_dir():
        return data_yaml, 0
    data_root = tr_imgs.parent.parent
    val_imgs_d = data_root / "val" / "images"
    val_lbls_d = data_root / "val" / "labels"
    if val_imgs_d.exists():
        return data_yaml, 0

    imgs = sorted(tr_imgs.glob("*.*"))
    n_val = max(1, int(len(imgs) * val_ratio))
    val_imgs_d.mkdir(parents=True, exist_ok=True)
    val_lbls_d.mkdir(parents=True, exist_ok=True)
    moved = 0
    for i, img in enumerate(imgs[:n_val]):
        lbl = tr_lbls / f"{img.stem}.txt"
        if not lbl.exists():
            continue
        shutil.copy2(img, val_imgs_d / img.name)
        shutil.copy2(lbl, val_lbls_d / f"{img.stem}.txt")
        moved += 1

    # 更新 data.yaml 的 val 字段
    text = data_yaml.read_text(encoding="utf-8")
    lines = []
    replaced = False
    for line in text.splitlines():
        low = line.strip().lower()
        if not replaced and (low.startswith("val:") or low == "val:"):
            lines.append("val: val/images")
            replaced = True
        else:
            lines.append(line)
    data_yaml.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return data_yaml, moved


def publish_best(project: Path, save_to: Path) -> bool:
    """把 runs 目录下的 best.pt 复制到部署路径 (local_yolo.YOLO_WEIGHTS)."""
    best = find_best(project)
    if best is None:
        print(f"[WARN] 未找到 best.pt (project={project})")
        return False
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy2(best, save_to)
    print(f"\n✓ 最佳权重已复制到: {save_to}")
    print("  通过该路径替换 local_yolo.py/YOLO_WEIGHTS 即可在系统中启用")
    return True


def train(args):
    from ultralytics import YOLO

    # --- 续训分支: 从 last.pt 恢复 epoch / 优化器 / 数据配置 ---
    if args.resume:
        ckpt = Path(args.resume_weights).resolve()
        if not ckpt.exists():
            print(f"[X] 续训权重不存在: {ckpt}")
            return False
        print("=" * 60)
        print("YOLO 病虫害区域检测 —— 续训 (resume)")
        print(f"  断点: {ckpt}")
        print("=" * 60)
        model = YOLO(str(ckpt))
        # resume=True 会读取断点内的 train_args(含 data/project/name/epochs),
        # 因此不需要(也不应)再传 data/epochs 等参数, 否则会覆盖成新训练。
        model.train(resume=True)
        publish_best(RESULT_DIR / args.run_name, args.save_to)
        return True

    if not args.data:
        print("[X] 非续训模式必须提供 --data")
        return False

    data_yaml = Path(args.data).resolve()
    if not data_yaml.exists():
        print(f"[X] data.yaml 不存在: {data_yaml}")
        return False

    if args.val_from_train:
        _, moved = split_train_val(data_yaml, args.val_ratio)
        if moved:
            print(f"  [val-from-train] 从 train 切出 {moved} 张到 val")
        else:
            print("  [val-from-train] val 分片已存在, 跳过")

    print("=" * 60)
    print(f"YOLO 病虫害区域检测训练")
    print(f"  数据: {data_yaml}")
    print(f"  模型: {args.model}")
    print(f"  轮次: {args.epochs}  imgsz: {args.imgsz}  batch: {args.batch}")
    print("=" * 60)

    base_weights = f"{args.model}.pt" if not Path(args.pretrained).exists() else str(args.pretrained)
    print(f"  预训练权重: {base_weights}")
    model = YOLO(base_weights)

    RESULT_DIR.mkdir(parents=True, exist_ok=True)
    results = model.train(
        data=str(data_yaml),
        epochs=args.epochs,
        batch=args.batch,
        imgsz=args.imgsz,
        device=args.device,
        workers=args.workers,
        project=str(RESULT_DIR),
        name=args.run_name,
        exist_ok=True,
        seed=args.seed,
    )

    publish_best(RESULT_DIR / args.run_name, args.save_to)
    return True


def evaluate(args):
    from ultralytics import YOLO

    model_path = Path(args.weights).resolve()
    if not model_path.exists():
        # 回退到部署产物
        model_path = args.save_to if args.save_to.exists() else None
    if model_path is None or not model_path.exists():
        print(f"[X] 权重不存在: {args.weights}")
        return False

    if not args.data:
        print("[X] --eval 模式必须提供 --data")
        return False
    data_yaml = Path(args.data).resolve()
    model = YOLO(str(model_path))
    results = model.val(data=str(data_yaml), imgsz=args.imgsz,
                        project=str(RESULT_DIR), name=f"{args.run_name}_eval",
                        exist_ok=True)
    print(f"\n验证完成: mAP50={results.box.map50:.3f}  mAP50-95={results.box.map:.3f}")
    return True


def main():
    parser = argparse.ArgumentParser(description="YOLOv11 病虫害区域检测训练")
    parser.add_argument("--data", help="YOLO 数据集的 data.yaml 路径 (续训时可不传)")
    parser.add_argument("--resume", action="store_true",
                        help="从 last.pt 续训(恢复 epoch/优化器/数据配置, 忽略 --data/--epochs)")
    parser.add_argument("--resume-weights", default=str(RESULT_DIR / "cropdisease" / "weights" / "last.pt"),
                        help="续训断点路径(默认 runs/cropdisease/weights/last.pt)")
    parser.add_argument("--model", default="yolo11n", help="模型变体: yolo11n/s/m/l/x (默认 yolo11n)")
    parser.add_argument("--pretrained", default="", help="预训练权重路径(默认自动下载 {model}.pt)")
    parser.add_argument("--epochs", type=int, default=30, help="训练轮次 (默认 30)")
    parser.add_argument("--batch", type=int, default=16, help="batch size (GPU 建议 16-64)")
    parser.add_argument("--imgsz", type=int, default=640, help="输入尺寸 (默认 640)")
    parser.add_argument("--device", default="", help="cuda:0 / cpu / ''(自动)")
    parser.add_argument("--workers", type=int, default=2, help="数据加载线程")
    parser.add_argument("--run-name", default="cropdisease", help="runs 子目录名")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--save-to", type=Path, default=DEFAULT_ARTIFACT,
                        help=f"部署权重输出路径(默认 {DEFAULT_ARTIFACT})")
    parser.add_argument("--val-from-train", action="store_true",
                        help="data.yaml 无 val 时自动从 train 切 10%%")
    parser.add_argument("--val-ratio", type=float, default=0.1)
    parser.add_argument("--weights", help="评估用权重路径(--eval 时)")
    parser.add_argument("--eval", action="store_true", help="仅评估已训练模型")
    args = parser.parse_args()

    args.save_to = Path(args.save_to).resolve()
    if args.eval:
        evaluate(args)
    else:
        train(args)


if __name__ == "__main__":
    main()