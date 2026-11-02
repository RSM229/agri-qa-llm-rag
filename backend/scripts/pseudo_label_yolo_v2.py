"""GradCAM 伪标签 v2: 多层融合 CAM + 强阈值 + 面积/边界约束 + 修正坐标映射.

背景(为什么 v1 的天花板很低):
  1. v1 只用 features[-1] 做 CAM, MobileNetV3-small 末端特征图仅 7x7,
     每个格子对应原图 32x32 像素 —— 最小可用框就是 1/7≈14% 宽高, 画不出病斑边界。
  2. v1 默认 quantile=0.6, 只要热力值进前 40% 就算病灶, 框均值覆盖 57% 宽高 / 36.7% 面积。
  3. v1 坐标直接按 x/W*iw 线性映射, 但预处理是 Resize(256)+CenterCrop(224),
     CAM 只对应原图中心的一个子区域, 框位置存在系统性偏移(边缘最大约 10%)。

v2 的三处改动:
  A. 多层融合: features[3](28x28) / features[8](14x14) / features[-1](7x7) 加权融合,
     以高分辨率层为主导, 边界精度提升约 16 倍。
  B. 强阈值 + 形态约束: quantile 0.6->0.90, 面积上限 35%, 剔除贴边框, 形态学开闭。
  C. 精确坐标反解: 按 Resize/CenterCrop 的缩放比与裁剪偏移把 CAM 坐标映射回原图。

用法(容器内, 需挂载整个项目到 /workspace):
  docker-compose run --rm --no-deps -T -v "$PWD:/workspace" backend \
      python /workspace/backend/scripts/pseudo_label_yolo_v2.py \
      --images-dir /workspace/datasets/images/yolo/pseudo/train/images \
      --out /workspace/datasets/images/yolo/pseudo_v2 --quantile 0.90 --limit 80
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

import numpy as np
from PIL import Image

PROJECT_ROOT = Path(__file__).resolve().parents[2]
MODEL_PATH = PROJECT_ROOT / "backend" / "data" / "image_model" / "mobilenetv3_plant.pt"
LABELS_PATH = PROJECT_ROOT / "backend" / "data" / "image_model" / "labels.json"

INPUT_SIZE = 224
RESIZE_SHORT = 256


def load_model():
    import torch
    import torch.nn as nn
    from torchvision import models, transforms

    if not MODEL_PATH.exists():
        raise FileNotFoundError(f"分类模型不存在: {MODEL_PATH}")
    with open(LABELS_PATH, encoding="utf-8") as f:
        labels = json.load(f)

    model = models.mobilenet_v3_small(weights=None)
    in_f = model.classifier[-1].in_features
    model.classifier[-1] = nn.Linear(in_f, len(labels))
    state = torch.load(MODEL_PATH, map_location="cpu", weights_only=True)
    model.load_state_dict(state)
    model.eval()

    transform = transforms.Compose([
        transforms.Resize(RESIZE_SHORT),
        transforms.CenterCrop(INPUT_SIZE),
        transforms.ToTensor(),
        transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
    ])
    return model, labels, transform


def geom_params(img_w: int, img_h: int) -> Tuple[float, int, int]:
    """复现 Resize(256)+CenterCrop(224) 的缩放比与裁剪偏移.

    返回 (scale, offset_x, offset_y):
      缩放后尺寸 = (round(img_w*s), round(img_h*s)), 短边为 256;
      从缩放图中心裁 224x224, 偏移 = (缩放后尺寸 - 224) / 2。
    """
    s = RESIZE_SHORT / min(img_w, img_h)
    nw, nh = int(round(img_w * s)), int(round(img_h * s))
    ox = max(0, (nw - INPUT_SIZE) // 2)
    oy = max(0, (nh - INPUT_SIZE) // 2)
    return s, ox, oy


def multi_layer_cam(
    model,
    tensor,
    layer_idx: Sequence[int],
    layer_w: Sequence[float],
) -> "np.ndarray":
    """一次前向+反向, 同时取多层 CAM 并融合成 224x224 热力图 (0~1)。"""
    import torch
    import torch.nn.functional as F

    feats = list(model.features.children())
    acts: Dict[int, Any] = {}
    grads: Dict[int, Any] = {}
    handles = []
    for i in layer_idx:
        def _fwd(_m, _inp, out, i=i):
            acts[i] = out

        def _bwd(_m, _gi, go, i=i):
            grads[i] = go[0]

        handles.append(feats[i].register_forward_hook(_fwd))
        handles.append(feats[i].register_full_backward_hook(_bwd))

    try:
        t = tensor.clone().requires_grad_(True)
        out = model(t)
        cls_idx = int(torch.argmax(out, dim=1).item())
        model.zero_grad(set_to_none=True)
        out[0, cls_idx].backward()
    finally:
        for h in handles:
            h.remove()

    fused = None
    for i, w in zip(layer_idx, layer_w):
        if i not in acts or i not in grads:
            continue
        a, g = acts[i], grads[i]
        alpha = g.mean(dim=(2, 3), keepdim=True)
        cam = F.relu((alpha * a).sum(dim=1, keepdim=True))
        cam = F.interpolate(cam, size=(INPUT_SIZE, INPUT_SIZE),
                            mode="bilinear", align_corners=False)[0, 0]
        peak = float(cam.max().item())
        if peak <= 0:
            continue
        cam = cam / peak
        fused = cam * w if fused is None else fused + cam * w

    if fused is None:
        return np.zeros((INPUT_SIZE, INPUT_SIZE), dtype=np.float32)
    m = float(fused.max().item())
    return (fused / m).detach().cpu().numpy() if m > 0 else fused.detach().cpu().numpy()


def cam_to_boxes(
    cam: "np.ndarray",
    img_w: int,
    img_h: int,
    quantile: float,
    min_frac: float,
    max_frac: float,
    edge_ratio: float,
    max_boxes: int,
) -> List[Dict[str, float]]:
    """热力图 -> 候选框 (原图坐标)。

    quantile:   热力分位阈值, 越高框越聚焦 (v2 默认 0.90)
    min_frac:   框面积占原图下限
    max_frac:   框面积占原图上限, 超限直接丢弃 (v1 允许到 72%, 是主要毒源)
    edge_ratio: 框与图像边界交叠超过该比例则视为"贴边无效框"
    """
    import scipy.ndimage as ndi

    thr = float(np.quantile(cam, quantile))
    mask = (cam > max(thr, 1e-4)).astype(np.uint8)
    if mask.sum() == 0:
        return []
    # 形态学: 先闭运算补洞, 再开运算去孤立噪点
    mask = ndi.binary_closing(mask, structure=np.ones((3, 3), np.uint8)).astype(np.uint8)
    mask = ndi.binary_opening(mask, structure=np.ones((3, 3), np.uint8)).astype(np.uint8)

    lab, n = ndi.label(mask)
    if n == 0:
        return []

    s, ox, oy = geom_params(img_w, img_h)
    frame_area = float(img_w * img_h)
    boxes: List[Dict[str, float]] = []

    for i in range(1, n + 1):
        ys, xs = np.where(lab == i)
        if len(xs) == 0:
            continue
        gx0, gx1 = xs.min(), xs.max()
        gy0, gy1 = ys.min(), ys.max()

        # C. 精确反解: CAM 网格坐标 -> 缩放图坐标 -> 原图坐标
        x1 = (gx0 + ox) / s
        x2 = (gx1 + 1 + ox) / s
        y1 = (gy0 + oy) / s
        y2 = (gy1 + 1 + oy) / s
        x1, x2 = max(0.0, min(x1, img_w)), max(0.0, min(x2, img_w))
        y1, y2 = max(0.0, min(y1, img_h)), max(0.0, min(y2, img_h))
        bw, bh = x2 - x1, y2 - y1
        if bw <= 1 or bh <= 1:
            continue

        frac = (bw * bh) / frame_area
        if frac < min_frac or frac > max_frac:
            continue

        # 贴边剔除: 框接触边界的边长占框自身长度的比例过高, 说明热点被图像边缘截断
        touch = 0.0
        if x1 <= img_w * edge_ratio:
            touch += (y2 - y1)
        if y1 <= img_h * edge_ratio:
            touch += (x2 - x1)
        if x2 >= img_w * (1 - edge_ratio):
            touch += (y2 - y1)
        if y2 >= img_h * (1 - edge_ratio):
            touch += (x2 - x1)
        if touch / (2 * (bw + bh)) > 0.35:
            continue

        boxes.append({
            "x1": round(x1, 2), "y1": round(y1, 2),
            "x2": round(x2, 2), "y2": round(y2, 2),
            "w": round(bw, 2), "h": round(bh, 2),
            "area_frac": round(frac, 4),
            "cam_mean": round(float(cam[ys, xs].mean()), 4),
        })

    boxes.sort(key=lambda b: -b["cam_mean"])
    return boxes[:max_boxes]


def yolo_line(box: Dict[str, float], img_w: int, img_h: int) -> str:
    cx = (box["x1"] + box["x2"]) / 2 / img_w
    cy = (box["y1"] + box["y2"]) / 2 / img_h
    w = (box["x2"] - box["x1"]) / img_w
    h = (box["y2"] - box["y1"]) / img_h
    return f"0 {cx:.6f} {cy:.6f} {w:.6f} {h:.6f}"


def generate(args) -> int:
    import torch

    src = Path(args.images_dir)
    if not src.exists():
        print(f"[X] 图片目录不存在: {src}")
        return 2
    imgs = sorted([p for p in src.iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png")])
    if args.limit > 0:
        imgs = imgs[: args.limit]
    if not imgs:
        print(f"[X] 目录中无图片: {src}")
        return 2

    print(f"输入图片: {len(imgs)} 张 <- {src}")
    model, _labels, transform = load_model()
    layer_idx = [int(x) for x in args.layers.split(",")]
    layer_w = [float(x) for x in args.weights.split(",")]
    if len(layer_idx) != len(layer_w):
        print("[X] --layers 与 --weights 数量必须一致")
        return 2

    out_root = Path(args.out)
    img_out = out_root / "train" / "images"
    lbl_out = out_root / "train" / "labels"
    img_out.mkdir(parents=True, exist_ok=True)
    lbl_out.mkdir(parents=True, exist_ok=True)

    areas: List[float] = []
    kept = 0
    dropped = 0
    log_lines: List[str] = []

    for n, p in enumerate(imgs, 1):
        try:
            img = Image.open(p).convert("RGB")
        except Exception as e:
            print(f"[!] 读取失败 {p.name}: {e}")
            dropped += 1
            continue

        w0, h0 = img.size
        tensor = transform(img).unsqueeze(0)
        cam = multi_layer_cam(model, tensor, layer_idx, layer_w)
        boxes = cam_to_boxes(
            cam, w0, h0,
            quantile=args.quantile,
            min_frac=args.min_frac,
            max_frac=args.max_frac,
            edge_ratio=args.edge_margin,
            max_boxes=args.max_boxes,
        )
        if not boxes:
            dropped += 1
            continue

        # 图片直接复制(小文件, 避免硬链接跨盘失败)
        shutil.copy2(p, img_out / p.name)
        with open(lbl_out / (p.stem + ".txt"), "w", encoding="utf-8") as f:
            for b in boxes:
                f.write(yolo_line(b, w0, h0) + "\n")
                areas.append(b["area_frac"])
        kept += 1
        log_lines.append(json.dumps({
            "file": p.name, "width": w0, "height": h0,
            "boxes": boxes, "source": "gradcam_v2_multilayer",
        }, ensure_ascii=False))

        if n % 200 == 0:
            print(f"  ... {n}/{len(imgs)}  保留 {kept}  丢弃 {dropped}")

    with open(out_root / "pseudo_v2_labels.jsonl", "w", encoding="utf-8") as f:
        f.write("\n".join(log_lines) + "\n")

    stats = {
        "input_images": len(imgs),
        "kept_images": kept,
        "dropped_images": dropped,
        "total_boxes": len(areas),
        "area_frac_median": round(float(np.median(areas)), 4) if areas else 0,
        "area_frac_mean": round(float(np.mean(areas)), 4) if areas else 0,
        "area_frac_p90": round(float(np.percentile(areas, 90)), 4) if areas else 0,
        "area_over_50pct": int(sum(1 for a in areas if a > 0.5)),
        "config": {
            "quantile": args.quantile,
            "min_frac": args.min_frac,
            "max_frac": args.max_frac,
            "edge_margin": args.edge_margin,
            "max_boxes": args.max_boxes,
            "layers": args.layers,
            "weights": args.weights,
        },
    }
    with open(out_root / "stats.json", "w", encoding="utf-8") as f:
        json.dump(stats, f, ensure_ascii=False, indent=2)

    print("\n=== v2 伪标签生成完成 ===")
    for k, v in stats.items():
        if k != "config":
            print(f"  {k}: {v}")
    print(f"  输出目录: {out_root}")
    print(f"  [对照 v1] 框面积中位数 0.367 / 均值 0.347 / >50% 占 35.0%")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="GradCAM 伪标签 v2 (多层融合 + 强阈值 + 修正映射)")
    ap.add_argument("--images-dir", required=True, help="输入图片目录")
    ap.add_argument("--out", required=True, help="输出根目录(生成 train/images 与 train/labels)")
    ap.add_argument("--quantile", type=float, default=0.90, help="热力分位阈值, 越高框越聚焦(默认0.90)")
    ap.add_argument("--min-frac", type=float, default=0.01, help="框面积下限(默认0.01)")
    ap.add_argument("--max-frac", type=float, default=0.35, help="框面积上限, 超限丢弃(默认0.35)")
    ap.add_argument("--edge-margin", type=float, default=0.02, help="贴边判定边距(默认0.02)")
    ap.add_argument("--max-boxes", type=int, default=2, help="单图最多保留框数(默认2)")
    ap.add_argument("--layers", default="3,8,12", help="参与融合的 features 层下标(默认3,8,12)")
    ap.add_argument("--weights", default="0.5,0.3,0.2", help="对应层权重(默认0.5,0.3,0.2)")
    ap.add_argument("--limit", type=int, default=0, help="仅处理前 N 张(调试用, 0=全部)")
    args = ap.parse_args()
    return generate(args)


if __name__ == "__main__":
    sys.exit(main())
