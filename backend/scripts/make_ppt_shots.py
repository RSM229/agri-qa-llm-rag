# -*- coding: utf-8 -*-
"""为 PPT 生成图像诊断链路的真实截图素材（容器内运行）。

流程：
  1) 从 IP102 检测验证集中筛出「真值类别在系统 117 类范围内」的图；
  2) 先用 YOLO 快速预筛，保留置信度较高的候选；
  3) 对候选跑完整 diagnose_image_integrated 链路，落盘原图 / overlay 图 / meta。

产物：<out>/<序号>_orig.jpg、<out>/<序号>_overlay.jpg、<out>/shots.json
不改动任何线上代码与权重。
"""
import argparse
import base64
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, "/app")

IMG_ROOT = Path("/workspace/datasets/images/yolo/ip102_det")
LBL_ROOT = Path("/workspace/datasets/labels/yolo/ip102_det/JPEGImages")


def load_maps():
    cls = json.load(open("/workspace/datasets/images/scripts/ip102_classes_cn.json", encoding="utf-8"))
    crop_map = cls["_meta"]["crop_map"]
    id2label = {}
    for k, v in cls["classes"].items():
        crop = crop_map.get(v.get("crop"), "多种作物")
        id2label[int(k)] = f"{crop}|{v.get('cn', '')}"
    labels = json.load(open("/app/data/image_model/labels.json", encoding="utf-8"))
    return id2label, labels


def disease_of(s):
    return s.split("|", 1)[1] if "|" in s else s


def supported_ids(id2label, labels):
    """真值疾病名能在系统 117 类里找到的 IP102 类别 id。"""
    known = {disease_of(x).replace("(待核实)", "") for x in labels}
    out = []
    for i, full in id2label.items():
        d = disease_of(full).replace("(待核实)", "")
        if d in known:
            out.append(i)
    return out


def gt_of(img_path):
    lbl = LBL_ROOT / (Path(img_path).stem + ".txt")
    if not lbl.exists():
        return None
    line = lbl.read_text(encoding="utf-8").strip().splitlines()
    if not line:
        return None
    return int(float(line[0].split()[0])) + 1  # yolo 0-based -> IP102 1-based


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="/workspace/outputs/ppt_shots")
    ap.add_argument("--want", type=int, default=6, help="需要几张成品")
    ap.add_argument("--scan", type=int, default=600, help="最多扫描多少张候选")
    ap.add_argument("--screen-conf", type=float, default=0.40)
    ap.add_argument("--require-correct", action="store_true", help="只保留分类正确的样本")
    ap.add_argument("--weights", default="/app/data/image_model/cropdisease_yolo_v3.pt")
    args = ap.parse_args()

    from ultralytics import YOLO
    from app.services.ai import local_yolo
    from app.services.ai.image_diagnosis import diagnose_image_integrated

    local_yolo.YOLO_WEIGHTS = args.weights
    local_yolo._cached_model = None

    id2label, labels = load_maps()
    ok_ids = set(supported_ids(id2label, labels))
    print(f"系统支持疾病名覆盖的 IP102 类别数: {len(ok_ids)}")

    val = [l.strip() for l in Path(IMG_ROOT / "val.txt").read_text(encoding="utf-8").splitlines() if l.strip()]
    # val.txt 按类号分组排序, 直接截前 N 张会全是同一类 -> 按类分层抽样
    by_class = {}
    for p in val:
        g = gt_of(p)
        if g in ok_ids:
            by_class.setdefault(g, []).append(p)
    import random
    rnd = random.Random(2026)
    per = max(1, args.scan // max(1, len(by_class)))
    cand = []
    for g in sorted(by_class):
        pool = by_class[g]
        rnd.shuffle(pool)
        for p in pool[:per]:
            cand.append((p, g))
    rnd.shuffle(cand)
    print(f"候选(分层抽样, 覆盖 {len(by_class)} 个类别): {len(cand)}")

    # 阶段一：YOLO 快速预筛
    net = YOLO(args.weights)
    picked = []
    for p, g in cand:
        r = net.predict(p, conf=args.screen_conf, max_det=5, verbose=False)
        conf = 0.0
        if r and r[0].boxes is not None and len(r[0].boxes):
            conf = float(r[0].boxes.conf.max())
        if conf > 0:
            picked.append((conf, p, g))
    picked.sort(reverse=True)
    limit_attempt = min(len(picked), 60)
    print(f"预筛通过(conf>={args.screen_conf}): {len(picked)} -> 最多尝试 {limit_attempt} 张跑完整链路")

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    shots = []
    for conf, p, g in picked[:limit_attempt]:
        try:
            raw = Path(p).read_bytes()
            b64 = base64.b64encode(raw).decode()
            t0 = time.perf_counter()
            r = diagnose_image_integrated(b64, top_k=3)
            ms = round((time.perf_counter() - t0) * 1000, 1)

            yolo = r.get("yolo") or {}
            boxes = yolo.get("boxes") or []
            if not boxes:
                continue
            pred = f"{r.get('crop')}|{r.get('disease')}"
            correct = disease_of(pred).replace("(待核实)", "") == disease_of(id2label.get(g, "")).replace("(待核实)", "")
            if args.require_correct and not correct:
                print(f"  - 跳过 {Path(p).name}: 预测 {pred} != 真值 {id2label.get(g)}")
                continue
            idx = len(shots) + 1
            stem = f"{idx:02d}"
            (out / f"{stem}_orig.jpg").write_bytes(raw)
            ov = (r.get("overlay_image") or "")
            if ov.startswith("data:"):
                ov = ov.split(",", 1)[1]
            (out / f"{stem}_overlay.jpg").write_bytes(base64.b64decode(ov))

            shots.append({
                "idx": idx,
                "file": Path(p).name,
                "gt": id2label.get(g, ""),
                "pred": pred,
                "conf": round(float(r.get("confidence") or 0), 4),
                "conf_level": r.get("confidence_level"),
                "yolo_boxes": len(boxes),
                "yolo_max_conf": round(max(b["confidence"] for b in boxes), 3),
                "region_source": r.get("region_source"),
                "diagnosis_type": r.get("diagnosis_type"),
                "ms": ms,
                "correct": disease_of(pred).replace("(待核实)", "") == disease_of(id2label.get(g, "")).replace("(待核实)", ""),
            })
            print(f"[{stem}] {Path(p).name} 框={len(boxes)} conf={shots[-1]['yolo_max_conf']} "
                  f"真值={id2label.get(g)} 预测={pred} {ms}ms")
            if len(shots) >= args.want:
                break
        except Exception as exc:
            print(f"跳过 {Path(p).name}: {type(exc).__name__}: {exc}")

    (out / "shots.json").write_text(json.dumps(shots, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n完成 {len(shots)} 张 -> {out}")


if __name__ == "__main__":
    main()
