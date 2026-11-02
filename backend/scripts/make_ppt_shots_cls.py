# -*- coding: utf-8 -*-
"""从「分类测试集」生成图像诊断链路截图素材（容器内运行）。

分类测试集是系统 117 类的受验证口径(88.4%)，真值取目录名 -> labels.json 索引，
比 IP102 检测集(102 细粒度类、系统未覆盖)更适合作为产品演示样本。

产物：<out>/<序号>_orig.jpg、<out>/<序号>_overlay.jpg、<out>/shots.json
"""
import argparse
import base64
import json
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, "/app")

CLS_ROOT = Path("/workspace/datasets/images/sources/ip102/classification")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="test")
    ap.add_argument("--out", default="/workspace/outputs/ppt_shots")
    ap.add_argument("--want", type=int, default=4)
    ap.add_argument("--scan", type=int, default=40, help="每类最多尝试几张")
    ap.add_argument("--screen-conf", type=float, default=0.35)
    ap.add_argument("--require-correct", action="store_true")
    ap.add_argument("--weights", default="/app/data/image_model/cropdisease_yolo_v3.pt")
    args = ap.parse_args()

    from ultralytics import YOLO
    from app.services.ai import local_yolo
    from app.services.ai.image_diagnosis import diagnose_image_integrated

    local_yolo.YOLO_WEIGHTS = args.weights
    local_yolo._cached_model = None

    labels = json.load(open("/app/data/image_model/labels.json", encoding="utf-8"))
    root = CLS_ROOT / args.split
    dirs = [d for d in sorted(root.iterdir()) if d.is_dir()]
    print(f"测试集类别目录 {len(dirs)} 个")

    rnd = random.Random(7)
    cand = []
    for d in dirs:
        try:
            gi = int(d.name)
        except ValueError:
            continue
        if not (0 <= gi < len(labels)):
            continue
        imgs = sorted([p for p in d.iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png")])
        rnd.shuffle(imgs)
        for p in imgs[: args.scan]:
            cand.append((p, labels[gi]))
    rnd.shuffle(cand)
    print(f"候选 {len(cand)} 张")

    net = YOLO(args.weights)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    shots = []
    tried = 0
    for p, gt in cand:
        if len(shots) >= args.want:
            break
        tried += 1
        try:
            r0 = net.predict(str(p), conf=args.screen_conf, max_det=5, verbose=False)
            if not r0 or r0[0].boxes is None or len(r0[0].boxes) == 0:
                continue
            b64 = base64.b64encode(p.read_bytes()).decode()
            t0 = time.perf_counter()
            r = diagnose_image_integrated(b64, top_k=3)
            ms = round((time.perf_counter() - t0) * 1000, 1)

            boxes = (r.get("yolo") or {}).get("boxes") or []
            if not boxes:
                continue
            pred = f"{r.get('crop')}|{r.get('disease')}"
            correct = pred.split("|", 1)[-1].replace("(待核实)", "") == gt.split("|", 1)[-1].replace("(待核实)", "")
            if args.require_correct and not correct:
                print(f"  - 跳过 {p.name}: 预测 {pred} != 真值 {gt}")
                continue

            idx = len(shots) + 1
            stem = f"{idx:02d}"
            (out / f"{stem}_orig.jpg").write_bytes(p.read_bytes())
            ov = r.get("overlay_image") or ""
            if ov.startswith("data:"):
                ov = ov.split(",", 1)[1]
            (out / f"{stem}_overlay.jpg").write_bytes(base64.b64decode(ov))
            shots.append({
                "idx": idx, "file": p.name, "gt": gt, "pred": pred,
                "conf": round(float(r.get("confidence") or 0), 4),
                "conf_level": r.get("confidence_level"),
                "yolo_boxes": len(boxes),
                "yolo_max_conf": round(max(b["confidence"] for b in boxes), 3),
                "region_source": r.get("region_source"),
                "diagnosis_type": r.get("diagnosis_type"),
                "ms": ms, "correct": correct,
            })
            print(f"[{stem}] {p.name} 真值={gt} 预测={pred} conf={shots[-1]['yolo_max_conf']} "
                  f"{'✓' if correct else '✗'} {ms}ms")
        except Exception as exc:
            print(f"跳过 {p.name}: {type(exc).__name__}: {exc}")

    (out / "shots.json").write_text(json.dumps(shots, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n尝试 {tried} 张, 完成 {len(shots)} 张 -> {out}")


if __name__ == "__main__":
    main()
