# -*- coding: utf-8 -*-
"""图像诊断链路批量复测脚本（检测 + 分类 + GradCAM 回退）。

用途：对一批真实图片跑完整图像链路，输出可核对的表格与 JSON。
不改动任何线上代码/权重，仅通过 --weights 指定本次使用的检测权重。

用法（容器内）：
    python /workspace/backend/scripts/test_image_pipeline.py \
        --images /workspace/datasets/images/yolo/ip102_det/JPEGImages \
        --limit 10 --weights /app/data/image_model/cropdisease_yolo_v3.pt \
        --out /workspace/outputs/image_pipeline_test

输出：
    <out>/result.json   每条记录的完整字段
    <out>/table.md      人工核对用表格
"""
import argparse
import base64
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, "/app")

from app.services.ai import local_yolo  # noqa: E402
from app.services.ai.image_diagnosis import diagnose_image_integrated  # noqa: E402

EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


def collect(images_arg, limit):
    p = Path(images_arg)
    if p.is_file() and p.suffix.lower() == ".txt":
        files = [Path(l.strip()) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
    elif p.is_dir():
        files = sorted([f for f in p.iterdir() if f.suffix.lower() in EXTS])
    elif p.is_file():
        files = [p]
    else:
        raise SystemExit(f"路径不存在: {images_arg}")
    return files[:limit] if limit else files


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--images", required=True, help="图片目录 / 单张图片 / 路径清单 txt")
    ap.add_argument("--limit", type=int, default=20)
    ap.add_argument("--weights", default=None, help="检测权重路径，默认用 local_yolo 内置路径")
    ap.add_argument("--out", default="/workspace/outputs/image_pipeline_test")
    args = ap.parse_args()

    if args.weights:
        local_yolo.YOLO_WEIGHTS = args.weights
        local_yolo._yolo = None  # 强制重新加载

    available = local_yolo.yolo_available()
    print(f"检测权重: {local_yolo.YOLO_WEIGHTS}")
    print(f"yolo_available = {available}")
    print(f"阈值 _MIN_CONF = {local_yolo._MIN_CONF}")
    print("-" * 96)

    files = collect(args.images, args.limit)
    rows = []
    for f in files:
        rec = {"file": f.name}
        try:
            b64 = base64.b64encode(f.read_bytes()).decode()
            t0 = time.perf_counter()
            r = diagnose_image_integrated(b64, top_k=3)
            rec["ms"] = round((time.perf_counter() - t0) * 1000, 1)

            yolo = r.get("yolo") or {}
            att = r.get("attention") or {}
            boxes = yolo.get("boxes") or []
            confs = [round(float(b.get("confidence", 0)), 3) for b in boxes]
            top1 = (r.get("top_k") or [{}])[0]

            rec.update({
                "yolo_count": yolo.get("count", 0),
                "yolo_max_conf": max(confs) if confs else 0.0,
                "attention_count": att.get("count", 0),
                "diagnosis_type": r.get("diagnosis_type"),
                "crop": r.get("crop"),
                "disease": r.get("disease"),
                "confidence": round(float(r.get("confidence") or 0), 4),
                "confidence_level": r.get("confidence_level"),
                "top1": f"{top1.get('crop')}|{top1.get('disease')}" if top1 else "",
                "quality_ok": (r.get("quality") or {}).get("passed"),
                "success": r.get("success"),
                "error": r.get("error"),
            })
        except Exception as exc:  # 单张失败不影响整批
            rec["error"] = f"{type(exc).__name__}: {exc}"
        rows.append(rec)
        print(
            f"{rec['file'][:26]:<28} 框={rec.get('yolo_count', '-'):<2} "
            f"最高conf={rec.get('yolo_max_conf', '-'):<6} "
            f"类型={str(rec.get('diagnosis_type')):<12} "
            f"{rec.get('crop')}|{rec.get('disease')} ({rec.get('confidence')}) "
            f"{rec.get('ms')}ms {('ERR:' + str(rec.get('error'))) if rec.get('error') else ''}"
        )

    yolo_hit = sum(1 for r in rows if (r.get("yolo_count") or 0) > 0)
    summary = {
        "weights": local_yolo.YOLO_WEIGHTS,
        "min_conf": local_yolo._MIN_CONF,
        "total": len(rows),
        "yolo_hit": yolo_hit,
        "yolo_hit_rate": round(yolo_hit * 100 / len(rows), 2) if rows else 0.0,
        "avg_ms": round(sum(r.get("ms") or 0 for r in rows) / len(rows), 1) if rows else 0,
        "records": rows,
    }

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "result.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [
        "| 图片 | YOLO框数 | 最高置信度 | GradCAM框 | 诊断类型 | 类别 | 置信度 | 耗时ms |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append(
            f"| {r['file']} | {r.get('yolo_count', '-')} | {r.get('yolo_max_conf', '-')} | "
            f"{r.get('attention_count', '-')} | {r.get('diagnosis_type', '-')} | "
            f"{r.get('crop')}|{r.get('disease')} | {r.get('confidence', '-')} | {r.get('ms', '-')} |"
        )
    (out / "table.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    print("-" * 96)
    print(f"合计 {summary['total']} 张 / YOLO 出框 {yolo_hit} 张 "
          f"({summary['yolo_hit_rate']}%) / 平均 {summary['avg_ms']} ms")
    print(f"结果已写入 {out}/result.json 与 {out}/table.md")


if __name__ == "__main__":
    main()
