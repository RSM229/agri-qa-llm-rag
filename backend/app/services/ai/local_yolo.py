"""YOLO 病虫害检测服务 (基于 Ultralytics YOLO11)。

用于与 MobileNetV3 深度集成:
  - 先由 YOLO 检测图像中的疑似病害区域 (边界框)
  - 再由 MobileNetV3 对每个区域 / 全局进行分类

权重要求(重要):
  本服务仅使用「真正训练过的病害检测权重」backend/data/image_model/cropdisease_yolo.pt。
  该文件由 scripts/train_yolo.py 训练产出。当它缺失时 yolo_available() 返回 False,
  集成链路(image_diagnosis.py)会自动跳过 YOLO, 退回 GradCAM 注意力定位 + 全局分类
  (MobileNetV3) 路径, 绝不会加载 COCO 通用预训练权重(yolo11n.pt), 以免把作物/背景误框。

依赖(可选): ultralytics, torch, pillow。未安装时优雅降级。
"""
from app.services.ai.image_worker import bounded_image_inference

import base64
import io
import logging
import os
import threading
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

try:
    from PIL import Image
except ImportError:  # pragma: no cover
    Image = None

_MODEL_DIR = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "..", "data", "image_model")
)
# 仅使用真正训练过的病害检测权重; 普通 COCO 预训练权重(yolo11n.pt)不用于病害定位。
# 缺失时 yolo_available() 返回 False, 集成链路退回 GradCAM + 全局分类路径。
YOLO_WEIGHTS = os.path.join(_MODEL_DIR, "cropdisease_yolo.pt")

# 检测阈值
_MIN_CONF = 0.30        # 低于该置信度的检测框忽略
_MAX_DET = 5            # 单图最多保留的检测框数量

_yolo_lock = threading.Lock()
_cached_model = None


def _decode_image(image_base64: str) -> Optional["Image.Image"]:
    if Image is None:
        return None
    data = image_base64
    if "," in data and data.strip().startswith("data:"):
        data = data.split(",", 1)[1]
    try:
        raw = base64.b64decode(data)
        return Image.open(io.BytesIO(raw)).convert("RGB")
    except Exception as e:
        logger.warning("图片 base64 解码失败: %s", e)
        return None


def _load_yolo():
    """加载(或下载) YOLO 模型并缓存。"""
    global _cached_model
    if _cached_model is not None:
        return _cached_model

    with _yolo_lock:
        if _cached_model is not None:
            return _cached_model

        from ultralytics import YOLO

        # 加载本地已训练的病害检测权重(缺失时应先由 yolo_available() 拦截)
        model = YOLO(YOLO_WEIGHTS)
        _cached_model = model
        return _cached_model


def yolo_available() -> bool:
    """YOLO 病害检测是否可用: 需 ultralytics 已安装且 cropdisease_yolo.pt 存在。

    权重缺失(未训练 / 未落位)时返回 False, 避免误加载 COCO 通用预训练权重。
    """
    if not os.path.exists(YOLO_WEIGHTS):
        return False
    try:
        from ultralytics import YOLO  # noqa: F401
        return True
    except ImportError:
        return False


@bounded_image_inference
def detect_disease_regions(image_base64: str) -> Dict[str, Any]:
    """YOLO 检测图像中的疑似病害区域。

    返回: {
      success, available, error,
      boxes: [{x1,y1,x2,y2,w,h,confidence,label,class_id}],
      count
    }
    """
    result: Dict[str, Any] = {
        "success": False,
        "available": yolo_available(),
        "error": None,
        "boxes": [],
        "count": 0,
    }

    if not result["available"]:
        if not os.path.exists(YOLO_WEIGHTS):
            result["error"] = "未找到训练好的病害检测权重(cropdisease_yolo.pt)，已退回 GradCAM 定位"
        else:
            result["error"] = "未安装 ultralytics，无法使用 YOLO 检测"
        return result

    try:
        img = _decode_image(image_base64)
        if img is None:
            result["error"] = "图片无法解析"
            return result

        model = _load_yolo()
        preds = model.predict(
            img,
            conf=_MIN_CONF,
            max_det=_MAX_DET,
            verbose=False,
        )
        if not preds:
            result["success"] = True
            return result

        boxes_data = preds[0].boxes
        if boxes_data is None or len(boxes_data) == 0:
            result["success"] = True
            return result

        xyxy = boxes_data.xyxy.cpu().tolist()
        confs = boxes_data.conf.cpu().tolist()
        cls_ids = boxes_data.cls.cpu().tolist()
        # Ultralytics 新版本将类别名称挂在 Results/模型对象上，不再挂在 Boxes 上。
        names = getattr(preds[0], "names", None) or getattr(model, "names", {})

        boxes: List[Dict[str, Any]] = []
        for xy, c, cid in zip(xyxy, confs, cls_ids):
            x1, y1, x2, y2 = [round(v, 1) for v in xy]
            label = names.get(int(cid), str(int(cid)))
            boxes.append({
                "x1": x1,
                "y1": y1,
                "x2": x2,
                "y2": y2,
                "w": round(x2 - x1, 1),
                "h": round(y2 - y1, 1),
                "confidence": round(float(c), 4),
                "label": label,
                "class_id": int(cid),
            })

        result["boxes"] = boxes
        result["count"] = len(boxes)
        result["success"] = True
    except Exception as e:  # pragma: no cover
        logger.exception("YOLO 检测失败")
        result["error"] = f"YOLO 检测失败: {e}"

    return result
