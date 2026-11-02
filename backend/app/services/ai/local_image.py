"""本地病虫害图像识别 (MobileNetV3) 与图片质量检测。

模型文件由 backend/scripts/train_mobilenet.py 生成:
  backend/data/image_model/mobilenetv3_plant.pt
  backend/data/image_model/labels.json

依赖(可选): torch, torchvision, pillow, numpy。未安装时优雅降级。
"""
from app.services.ai.image_worker import bounded_image_inference

import base64
import io
import json
import logging
import os
import threading
from functools import wraps
from typing import Any, Dict, List, Optional

import numpy as np

try:
    from PIL import Image, ImageDraw, ImageFilter
except ImportError:  # pragma: no cover
    Image = None
    ImageDraw = None
    ImageFilter = None

logger = logging.getLogger(__name__)

_MODEL_DIR = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "..", "data", "image_model")
)
_MODEL_PATH = os.path.join(_MODEL_DIR, "mobilenetv3_plant.pt")
_LABELS_PATH = os.path.join(_MODEL_DIR, "labels.json")

# 图片质量阈值
_BLUR_THRESHOLD = 80.0        # 拉普拉斯/边缘方差,越低越模糊
_DARK_THRESHOLD = 45.0        # 平均亮度,越低越暗
_BRIGHT_THRESHOLD = 220.0     # 平均亮度,越高越过曝
_MIN_SIDE = 100               # 最短边像素

_model_lock = threading.Lock()
_inference_lock = threading.RLock()


def _isolated_inference(function):
    @wraps(function)
    def run(*args, **kwargs):
        with _inference_lock:
            return function(*args, **kwargs)
    return run
_cached_model = None
_cached_labels: Optional[List[str]] = None
_cached_transform = None


def _decode_image(image_base64: str) -> Optional["Image.Image"]:
    if Image is None:
        return None
    data = image_base64
    if "," in data and data.strip().startswith("data:"):
        data = data.split(",", 1)[1]
    try:
        raw = base64.b64decode(data)
        return Image.open(io.BytesIO(raw)).convert("RGB")
    except Exception:
        return None


def check_image_quality(image_base64: str) -> Dict[str, Any]:
    """检测图片是否模糊/过暗/过曝/过小,返回质量评估结果。"""
    result: Dict[str, Any] = {
        "passed": False,
        "issues": [],
        "blur_score": None,
        "brightness": None,
        "width": None,
        "height": None,
    }

    img = _decode_image(image_base64)
    if img is None:
        result["issues"].append("图片无法解析")
        return result

    width, height = img.size
    result["width"] = width
    result["height"] = height

    gray = img.convert("L")
    arr = np.asarray(gray, dtype=np.float32)
    result["brightness"] = round(float(arr.mean()), 2)

    # 模糊检测: 边缘图方差(近似拉普拉斯方差)
    edges = gray.filter(ImageFilter.FIND_EDGES)
    edge_arr = np.asarray(edges, dtype=np.float32)
    blur_score = float(edge_arr.var())
    result["blur_score"] = round(blur_score, 2)

    if min(width, height) < _MIN_SIDE:
        result["issues"].append("图片分辨率过低，请靠近拍摄对象")
    if blur_score < _BLUR_THRESHOLD:
        result["issues"].append("图片较模糊，请保持稳定并重新拍摄")
    if result["brightness"] < _DARK_THRESHOLD:
        result["issues"].append("光线过暗，请在光线充足处拍摄")
    if result["brightness"] > _BRIGHT_THRESHOLD:
        result["issues"].append("画面过曝，请避免强光直射")

    result["passed"] = len(result["issues"]) == 0
    if result["passed"]:
        result["message"] = "图片质量良好"
    else:
        result["message"] = "；".join(result["issues"])
    return result


def _load_model():
    global _cached_model, _cached_labels, _cached_transform
    if _cached_model is not None:
        return _cached_model, _cached_labels, _cached_transform

    with _model_lock:
        if _cached_model is not None:
            return _cached_model, _cached_labels, _cached_transform

        import torch
        import torch.nn as nn
        from torchvision import models, transforms

        if not os.path.exists(_MODEL_PATH) or not os.path.exists(_LABELS_PATH):
            raise FileNotFoundError("本地图像模型文件不存在")

        with open(_LABELS_PATH, encoding="utf-8") as f:
            labels = json.load(f)

        model = models.mobilenet_v3_small(weights=None)
        in_f = model.classifier[-1].in_features
        model.classifier[-1] = nn.Linear(in_f, len(labels))
        state = torch.load(_MODEL_PATH, map_location="cpu", weights_only=True)
        model.load_state_dict(state)
        model.eval()

        transform = transforms.Compose([
            transforms.Resize(256),
            transforms.CenterCrop(224),
            transforms.ToTensor(),
            transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
        ])

        _cached_model, _cached_labels, _cached_transform = model, labels, transform
        return _cached_model, _cached_labels, _cached_transform


@_isolated_inference
@bounded_image_inference
def classify_pil_image(img: "Image.Image", top_k: int = 3) -> Dict[str, Any]:
    """本地模型识别 PIL RGB 图片。返回 {success, crop, disease, confidence, top_k}。"""
    result: Dict[str, Any] = {"success": False, "top_k": []}
    if img is None:
        result["error"] = "图片无法解析"
        return result

    try:
        import torch
        model, labels, transform = _load_model()
        tensor = transform(img).unsqueeze(0)
        with torch.no_grad():
            logits = model(tensor)
            probs = torch.softmax(logits, dim=1)[0]
            k = min(top_k, len(labels))
            top = torch.topk(probs, k)

        top_list = []
        for score, idx in zip(top.values.tolist(), top.indices.tolist()):
            label = labels[idx]
            crop, _, disease = label.partition("|")
            top_list.append({
                "label": label,
                "crop": crop,
                "disease": disease or label,
                "confidence": round(float(score), 4),
            })

        result["top_k"] = top_list
        if top_list:
            best = top_list[0]
            result.update({
                "success": True,
                "crop": best["crop"],
                "disease": best["disease"],
                "confidence": best["confidence"],
                "label": best["label"],
            })
    except ImportError:
        result["error"] = "未安装 torch/torchvision，无法使用本地图像识别"
    except FileNotFoundError:
        result["error"] = "本地图像模型文件未找到"
    except Exception as e:  # pragma: no cover
        result["error"] = f"图像识别失败: {e}"

    return result


@bounded_image_inference
def classify_image(image_base64: str, top_k: int = 3) -> Dict[str, Any]:
    """本地模型识别病虫害。返回 {success, crop, disease, confidence, top_k, quality}。"""
    quality = check_image_quality(image_base64)
    result: Dict[str, Any] = {"success": False, "quality": quality, "top_k": []}

    img = _decode_image(image_base64)
    if img is None:
        result["error"] = "图片无法解析"
        return result

    classification = classify_pil_image(img, top_k=top_k)
    result.update(classification)
    return result


def attention_crop_geometry(size):
    """Exact inverse geometry for torchvision Resize(256), CenterCrop(224)."""
    width, height = size
    resized = (int(256 * width / height), 256) if width >= height else (256, int(256 * height / width))
    left, top = round((resized[0] - 224) / 2), round((resized[1] - 224) / 2)
    return resized, left, top


def attention_box_to_original(size, grid_size, box):
    (rw, rh), left, top = attention_crop_geometry(size)
    width, height = size
    gw, gh = grid_size
    x1, y1, x2, y2 = box
    return (max(0, round((left + x1 * 224 / gw) * width / rw)),
            max(0, round((top + y1 * 224 / gh) * height / rh)),
            min(width, round((left + x2 * 224 / gw) * width / rw)),
            min(height, round((top + y2 * 224 / gh) * height / rh)))


def attention_map_to_original(size, cam):
    width, height = size
    x1, y1, x2, y2 = attention_box_to_original(size, (1, 1), (0, 0, 1, 1))
    result = np.zeros((height, width), dtype=np.float32)
    result[y1:y2, x1:x2] = np.asarray(Image.fromarray(cam).resize((x2 - x1, y2 - y1), Image.BILINEAR))
    return result


@_isolated_inference
@bounded_image_inference
def localize_disease_regions(
    img: "Image.Image",
    quantile: float = 0.6,
    min_frac: float = 0.02,
    max_boxes: int = 3,
) -> Dict[str, Any]:
    """GradCAM 注意力定位疑似病害区域 (无需框标注数据)。

    基于 MobileNetV3 最后一层特征图对预测类别的梯度生成热力图,
    对热力图做阈值 + 连通域分析得到候选区域框 (坐标映射回原图)。

    quantile: 热力值分位阈值(0~1), 高于该分位的响应才视为候选区域, 而非"置信度阈值"。
              默认 0.6 表示取热力值第 60 分位以上区域, 过滤背景噪声。

    返回: {
      success, boxes: [{x1,y1,x2,y2,w,h,confidence,source:"attention"}],
      count, heatmap_peak, error
    }
    """
    result: Dict[str, Any] = {
        "success": False,
        "boxes": [],
        "count": 0,
        "heatmap_peak": 0.0,
    }
    if img is None:
        result["error"] = "图片无法解析"
        return result

    try:
        import numpy as np
        import scipy.ndimage as ndi
        import torch
        import torch.nn.functional as F

        model, labels, transform = _load_model()
        target_layer = model.features[-1]

        captures: Dict[str, Any] = {}
        activations = {}
        gradients = {}
        captures["hook"] = (activations, gradients)

        def _fwd_hook(module, inp, out):
            activations["a"] = out

        def _bwd_hook(module, grad_in, grad_out):
            gradients["g"] = grad_out[0]

        h1 = target_layer.register_forward_hook(_fwd_hook)
        h2 = target_layer.register_full_backward_hook(_bwd_hook)

        try:
            tensor = transform(img).unsqueeze(0)
            tensor.requires_grad_(True)
            with torch.enable_grad():
                out = model(tensor)
                probs = torch.softmax(out, dim=1)[0]
                cls_idx = int(torch.argmax(probs).item())
                out[0, cls_idx].backward()
        finally:
            h1.remove()
            h2.remove()

        a = captures["hook"][0]["a"][0]  # [C,H,W]
        g = captures["hook"][1]["g"][0]  # [C,H,W]
        alpha = g.mean(dim=(1, 2), keepdim=True)
        cam = F.relu((alpha * a).sum(dim=0))
        if cam.max().item() <= 0:
            result["error"] = "GradCAM 热力值无效"
            return result
        cam = cam / (cam.max() + 1e-8)
        peak = float(cam.max().item())
        result["heatmap_peak"] = round(peak, 4)

        cam_np = cam.detach().cpu().numpy()  # [H,W]
        H, W = cam_np.shape
        thr = float(np.quantile(cam_np, quantile))
        mask = (cam_np > max(thr, 1e-4)).astype(np.uint8)

        lab, n = ndi.label(mask)
        frame_area = float(W * H)
        boxes: List[Dict[str, Any]] = []
        for i in range(1, n + 1):
            ys, xs = np.where(lab == i)
            if len(xs) == 0:
                continue
            xmin, xmax = xs.min(), xs.max()
            ymin, ymax = ys.min(), ys.max()
            bw, bh = xmax - xmin + 1, ymax - ymin + 1
            if bw * bh < min_frac * frame_area:
                continue
            # 跳过"准整图"的框。注意坐标系：这里比较的是特征图（MobileNetV3 末端只有 7x7），
            # 阈值不能用 0.95——6/7≈0.86 的连通域就能骗过它，映射回原图却是覆盖 86% 的无意义大框。
            # 病灶若真占了 3/4 以上宽高，局部裁切也已无定位价值，交给全局分类更稳。
            if bw > 0.75 * W and bh > 0.75 * H:
                continue
            mean_cam = float(cam_np[ys, xs].mean())
            # 坐标映射回原图
            x1, y1, x2, y2 = attention_box_to_original(
                img.size, (W, H), (xmin, ymin, xmax + 1, ymax + 1))
            boxes.append({
                "x1": x1,
                "y1": y1,
                "x2": x2,
                "y2": y2,
                "w": x2 - x1,
                "h": y2 - y1,
                "confidence": round(mean_cam, 4),
                "source": "attention",
            })

        boxes.sort(key=lambda b: -b["confidence"])
        boxes = boxes[:max_boxes]
        result["boxes"] = boxes
        result["count"] = len(boxes)
        result["success"] = True
        # 顺带产出可视化叠加图（热力图矩阵上面已经算好，这里只是渲染，不额外跑推理）
        result["heatmap_image"] = render_attention_overlay(img, attention_map_to_original(img.size, cam_np), boxes)
    except ImportError:
        result["error"] = "未安装 torch/torchvision/scipy，无法使用注意力定位"
    except FileNotFoundError:
        result["error"] = "本地图像模型文件未找到"
    except Exception as e:  # pragma: no cover
        result["error"] = f"注意力定位失败: {e}"

    return result


_BOX_COLOR = (255, 193, 7)  # 琥珀色框，在绿叶背景上对比度足够


def _jet_colormap(cam01: "np.ndarray") -> "np.ndarray":
    """0-1 热力值 -> RGB(H,W,3) uint8，经典 jet 色阶。

    手写分段线性近似，避免为了一张叠加图把 matplotlib 拉进依赖。
    """
    r = np.clip(1.5 - np.abs(4.0 * cam01 - 3.0), 0, 1)
    g = np.clip(1.5 - np.abs(4.0 * cam01 - 2.0), 0, 1)
    b = np.clip(1.5 - np.abs(4.0 * cam01 - 1.0), 0, 1)
    return (np.stack([r, g, b], axis=-1) * 255).astype(np.uint8)


def _encode_jpeg_data_url(img) -> str:
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def draw_region_boxes(img, boxes: List[Dict[str, Any]]) -> str:
    """在原图上画出候选区域框，返回 data URL。"""
    if Image is None or not boxes:
        return ""
    try:
        out = img.convert("RGB").copy()
        draw = ImageDraw.Draw(out)
        w, h = out.size
        line_w = max(2, int(min(w, h) * 0.006))
        for b in boxes:
            draw.rectangle(
                [b["x1"], b["y1"], b["x2"], b["y2"]],
                outline=_BOX_COLOR,
                width=line_w,
            )
        return _encode_jpeg_data_url(out)
    except Exception as e:  # pragma: no cover
        logger.warning("绘制区域框失败: %s", e)
        return ""


def render_attention_overlay(img, cam_np: "np.ndarray", boxes=None) -> str:
    """把 GradCAM 热力图叠加到原图，可选叠加区域框，返回 data URL。

    只有热力响应高的区域才着色（低于 0.15 视为背景，完全保留原图），
    避免整张照片被冷色污染、看起来像加了一层滤镜。
    """
    if Image is None or cam_np is None:
        return ""
    try:
        w, h = img.size
        cam01 = np.clip(np.asarray(cam_np, dtype=np.float32), 0.0, 1.0)
        # 热力图分辨率等于特征图（如 7x7），先放大到原图尺寸再混合
        cam_big = np.asarray(
            Image.fromarray((cam01 * 255).astype(np.uint8)).resize(
                (w, h), Image.BILINEAR
            ),
            dtype=np.float32,
        ) / 255.0

        base = np.asarray(img.convert("RGB"), dtype=np.float32)
        heat = _jet_colormap(cam_big).astype(np.float32)
        alpha = (np.clip((cam_big - 0.15) / 0.85, 0.0, 1.0) * 0.55)[..., None]
        blended = base * (1.0 - alpha) + heat * alpha
        out = Image.fromarray(np.clip(blended, 0, 255).astype(np.uint8))

        if boxes:
            draw = ImageDraw.Draw(out)
            line_w = max(2, int(min(w, h) * 0.006))
            for b in boxes:
                draw.rectangle(
                    [b["x1"], b["y1"], b["x2"], b["y2"]],
                    outline=_BOX_COLOR,
                    width=line_w,
                )
        return _encode_jpeg_data_url(out)
    except Exception as e:  # pragma: no cover
        logger.warning("渲染注意力热力图失败: %s", e)
        return ""


def confidence_level(score: float) -> str:
    """将 0-1 置信度映射为 高/中/低。"""
    if score >= 0.75:
        return "高"
    if score >= 0.5:
        return "中"
    return "低"
