"""YOLO + MobileNetV3 深度集成诊断服务。

流程:
  1. YOLO 检测疑似病害区域
  2. 检测到区域: 对每个区域裁切后用 MobileNetV3 分类, 取最高置信度作为主诊断
  3. 未检测到区域: 用 MobileNetV3 对全局图分类
  4. 返回统一诊断结果 (含检测框坐标, 供前端展示)
"""
from app.services.ai.image_worker import bounded_image_inference

import base64
import io
import logging
from typing import Any, Dict, List

from app.services.ai.local_image import (
    check_image_quality,
    classify_pil_image,
    confidence_level,
    draw_region_boxes,
    localize_disease_regions,
)
from app.services.ai.local_yolo import detect_disease_regions, yolo_available

logger = logging.getLogger(__name__)

try:
    from PIL import Image
except ImportError:  # pragma: no cover
    Image = None

# 区域裁切时向外扩展的比例 (保留上下文, 避免只裁到病斑局部)
_REGION_PADDING = 0.1

# 主诊断的置信度下限: 低于它即使有 YOLO 框也退回全局分类
_MIN_REGION_CONF = 0.30


def image_confirmation(result: Dict[str, Any], quality: Dict[str, Any]) -> Dict[str, str]:
    """Closed-set scores cannot establish that an arbitrary photo is in scope."""
    if not quality.get('passed'):
        status = 'needs_better_image'
        message = '图片质量不足，暂无法可靠识别。请在自然光下拍摄清晰的植物全株和受损部位近照。'
    elif float(result.get('confidence', 0) or 0) < 0.5:
        status = 'needs_confirmation'
        message = '当前图片的候选识别分数较低，暂无法可靠确认植物种类和病虫害。'
    else:
        status = 'needs_confirmation'
        message = '已完成图片分析，但暂无法仅凭图片可靠确认植物种类和病虫害。'
    message += ('本地模型只覆盖部分作物病虫害，高分也不能证明陌生植物在支持范围内。'
                '请补充植物或作物名称（不知道可说明）、受损部位、症状及发生时间；'
                '若只是想识别植物，请说明“识别植物种类”。确认前请勿仅凭图像候选结果用药。')
    return {'recognition_status': status, 'scope_status': 'unverified', 'message': message}


def _decode_image(image_base64: str):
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


def _crop_region(img, box: Dict[str, Any]) -> "Image.Image":
    """按检测框裁切区域, 带 10% 上下文扩展并夹取到图片边界。"""
    w, h = img.size
    x1, y1 = box["x1"], box["y1"]
    x2, y2 = box["x2"], box["y2"]
    pad_x = round((x2 - x1) * _REGION_PADDING)
    pad_y = round((y2 - y1) * _REGION_PADDING)
    return img.crop((
        max(0, round(x1) - pad_x),
        max(0, round(y1) - pad_y),
        min(w, round(x2) + pad_x),
        min(h, round(y2) + pad_y),
    ))


@bounded_image_inference
def diagnose_image_integrated(image_base64: str, top_k: int = 3) -> Dict[str, Any]:
    """深度集成诊断入口。

    返回: {
      success, quality,
      diagnosis_type: "local_region" | "global",
      crop, disease, confidence, confidence_level, top_k,
      yolo: {available, count, boxes},
      attention: {available, count, boxes, heatmap_peak, heatmap_image},
      overlay_image: 关注区域可视化图 (data URL, YOLO 框或 GradCAM 热力图),
      regions: [{box, crop, disease, confidence, top_k}],
      error
    }
    """
    quality = check_image_quality(image_base64)
    result: Dict[str, Any] = {
        "success": False,
        "quality": quality,
        "diagnosis_type": "global",
        "top_k": [],
        "yolo": {"available": yolo_available(), "count": 0, "boxes": []},
        "attention": {"available": False, "count": 0, "boxes": []},
        "regions": [],
    }

    img = _decode_image(image_base64)
    if img is None:
        result["error"] = "图片无法解析"
        return result

    # 1) YOLO 检测
    yolo_result = detect_disease_regions(image_base64)
    result["yolo"] = {
        "available": yolo_result.get("available", False),
        "count": yolo_result.get("count", 0),
        "boxes": yolo_result.get("boxes", []),
        "error": yolo_result.get("error"),
    }

    # 2) YOLO 无命中时, 用 GradCAM 注意力定位疾病区域 (深度集成第二通道)
    candidate_boxes: List[Dict[str, Any]] = list(result["yolo"]["boxes"])
    if not candidate_boxes:
        # 仅当实际执行了 GradCAM 时, attention 通道才标记为"已启用/已使用"。
        # 原实现无条件 available=True, 在 YOLO 命中时也会误导前端以为已做注意力定位。
        result["attention"]["available"] = True
        attention_result = localize_disease_regions(img)
        attention_boxes = attention_result.get("boxes", [])
        result["attention"]["count"] = attention_result.get("count", 0)
        result["attention"]["boxes"] = attention_boxes
        result["attention"]["heatmap_peak"] = attention_result.get("heatmap_peak", 0.0)
        result["attention"]["error"] = attention_result.get("error")
        result["attention"]["heatmap_image"] = attention_result.get("heatmap_image", "")
        candidate_boxes = list(attention_boxes)

    # 3) 区域 / 全局分类
    regions_detail: List[Dict[str, Any]] = []
    best: Dict[str, Any] = {"confidence": 0.0}

    for box in candidate_boxes:
        region_img = _crop_region(img, box)
        cls = classify_pil_image(region_img, top_k=top_k)
        if not cls.get("success"):
            continue
        detail = {
            "box": box,
            "crop": cls.get("crop", ""),
            "disease": cls.get("disease", ""),
            "confidence": cls.get("confidence", 0.0),
            "top_k": cls.get("top_k", []),
        }
        regions_detail.append(detail)
        if cls.get("confidence", 0.0) > best["confidence"]:
            best = {
                "confidence": cls.get("confidence", 0.0),
                "crop": cls.get("crop", ""),
                "disease": cls.get("disease", ""),
                "top_k": cls.get("top_k", []),
            }

    rely_on_region = (
        best.get("confidence", 0.0) >= _MIN_REGION_CONF
        and bool(candidate_boxes)
    )

    if rely_on_region:
        result["diagnosis_type"] = "local_region"
        result["region_source"] = "yolo" if result["yolo"]["count"] else "attention"
        result["crop"] = best["crop"]
        result["disease"] = best["disease"]
        result["confidence"] = best["confidence"]
        result["top_k"] = best.get("top_k", [])
    else:
        result["diagnosis_type"] = "global"
        result["region_source"] = None
        cls = classify_pil_image(img, top_k=top_k)
        if cls.get("success"):
            result["crop"] = cls.get("crop", "")
            result["disease"] = cls.get("disease", "")
            result["confidence"] = cls.get("confidence", 0.0)
            result["top_k"] = cls.get("top_k", [])
        else:
            result["error"] = cls.get("error", "本地图像分类失败")
            return result

    # 关注区域可视化：与最终诊断类型保持一致，避免展示被放弃的低置信框误导用户。
    #   - 区域诊断(YOLO 源): 画 YOLO 框
    #   - 区域诊断(注意力源): 用 GradCAM 热力图叠加
    #   - 全局诊断: 不展示被放弃的低置信 YOLO 框（那些框未参与最终结论），前端展示原图
    try:
        if result["diagnosis_type"] == "local_region":
            if result.get("region_source") == "yolo":
                result["overlay_image"] = draw_region_boxes(img, result["yolo"]["boxes"])
            else:
                result["overlay_image"] = result["attention"].get("heatmap_image", "")
        else:
            result["overlay_image"] = ""
    except Exception as e:
        logger.warning("生成关注区域可视化失败: %s", e)

    result["regions"] = regions_detail
    result["confidence_level"] = confidence_level(result.get("confidence", 0.0))
    # 低置信度兜底: 图像侧也与文本侧严格护栏对齐——最终置信度低于"中"阈值时
    # 标记 low_confidence, 供前端提示与 summarize_integrated 附加免责说明, 避免把
    # 低置信识别当作确定诊断误导用户。
    result["low_confidence"] = result.get("confidence", 0.0) < 0.5
    result["success"] = True
    return result


def summarize_integrated(result: Dict[str, Any]) -> str:
    """将集成诊断结果生成可读摘要文本 (供提示词使用)。"""
    parts = []
    diag_type = result.get("diagnosis_type", "global")
    crop = result.get("crop", "")
    disease = result.get("disease", "")
    conf = result.get("confidence", 0.0)
    level = result.get("confidence_level", "")

    if diag_type == "local_region":
        source = result.get("region_source", "yolo")
        if source == "yolo":
            src_text = "YOLO检测到疑似病害区域"
            boxes = result.get("yolo", {}).get("boxes", [])
        else:
            src_text = "注意力定位(GradCAM)到疑似病害区域"
            boxes = result.get("attention", {}).get("boxes", [])
        parts.append(
            f"{src_text}，"
            f"对置信度最高的区域裁切后，MobileNetV3识别为作物={crop}，病虫害={disease}，"
            f"置信度={conf*100:.1f}%({level})"
        )
        if boxes:
            parts.append(
                "检测框坐标: "
                + "；".join(
                    f"[{i+1}] (x:{b['x1']:.0f},y:{b['y1']:.0f})-"
                    f"(x:{b['x2']:.0f},y:{b['y2']:.0f}) 置信度{b['confidence']:.2f}"
                    for i, b in enumerate(boxes)
                )
            )
    else:
        parts.append(
            f"未检测到明显病害区域，图片全局识别为作物={crop}，病虫害={disease}，"
            f"置信度={conf*100:.1f}%({level})"
        )
    if result.get("low_confidence"):
        parts.append(
            "注意：图像识别置信度较低，以上结论仅供参考，建议结合田间实际症状"
            "并咨询农技人员确认，不要据此单独用药"
        )
    return "；".join(parts)
