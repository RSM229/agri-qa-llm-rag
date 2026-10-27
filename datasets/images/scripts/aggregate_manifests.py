#!/usr/bin/env python3
"""汇总全部图像清单,统计病虫害种类覆盖与标注等级分布(用于验收跟踪)。

输出:
  datasets/images/manifests/all_manifest.jsonl   (合并去重)
  datasets/images/manifests/SUMMARY.md           (覆盖统计报表)
"""
import argparse
import json
import os
import sys


def load(manifest_path: str) -> list:
    rows = []
    with open(manifest_path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifests", nargs="*", default=[
        os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "manifests",
                                     "plantvillage_manifest.jsonl")),
        os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "manifests",
                                     "plantdoc_manifest.jsonl")),
        os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "manifests",
                                     "gd_collection_manifest.jsonl")),
        os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "manifests",
                                     "ip102_manifest.jsonl")),
    ])
    ap.add_argument("--out", default=os.path.abspath(os.path.join(
        os.path.dirname(__file__), "..", "manifests", "all_manifest.jsonl")))
    ap.add_argument("--summary", default=os.path.abspath(os.path.join(
        os.path.dirname(__file__), "..", "manifests", "SUMMARY.md")))
    args = ap.parse_args()

    rows = []
    for m in args.manifests:
        if os.path.exists(m):
            rows.extend(load(m))
            print(f"载入 {m}: {len(load(m))} 条")
        else:
            print(f"[跳过] 清单不存在: {m}", file=sys.stderr)

    # 去重(按 image_id, path)
    seen = set()
    uniq = []
    for r in rows:
        k = (r["image_path"], r.get("crop"), r.get("disease"))
        if k in seen:
            continue
        seen.add(k)
        uniq.append(r)

    with open(args.out, "w", encoding="utf-8") as f:
        for r in uniq:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    # 统计
    from collections import Counter
    by_disease = Counter((r.get("crop"), r.get("disease")) for r in uniq)
    ver = Counter(r.get("verification") for r in uniq)
    src = Counter(r.get("source_dataset") for r in uniq)
    n_disease = len([k for k in by_disease if k[1] and k[1] != "健康"])
    n_crop = len(set(k[0] for k in by_disease if k[0]))

    lines = [
        "# 图像数据集覆盖统计(自动生成)",
        "",
        f"生成时间: {os.environ.get('DATE', '')}".replace("", ""),
        "",
        f"- 图片总数(去重): **{len(uniq)}**",
        f"- 作物数: **{n_crop}**",
        f"- 病虫害种类数(不含健康): **{n_disease}**  (目标 ≥20)",
        "",
        "## 数据来源分布",
        "| 来源 | 张数 |",
        "|------|------|",
    ]
    for k, v in sorted(src.items()):
        lines.append(f"| {k} | {v} |")
    lines += ["", "## 验证程度分布(目标:含 L1/L2)", "| 等级 | 张数 |", "|------|------|"]
    for k in sorted(ver):
        lines.append(f"| L{k} | {ver[k]} |")
    lines += ["", "## 作物×病虫害 分布", "| 作物 | 病虫害 | 张数 | 验证 |", "|------|--------|------|------|"]
    for (crop, disease), cnt in sorted(by_disease.items(), key=lambda x: -x[1]):
        v = uniq[:1] and "L1" if False else "-"
        lines.append(f"| {crop} | {disease} | {cnt} | - |")
    lines.append("")
    with open(args.summary, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

    print(f"合计(去重后): {len(uniq)} 张;病虫害种类 {n_disease};作物 {n_crop}")
    print(f"报表输出: {args.summary}")
    return 0


if __name__ == "__main__":
    sys.exit(main())