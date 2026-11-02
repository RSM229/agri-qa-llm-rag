"""统一评测报告:合并 QA / 图像 / ASR 三模块 JSON,输出**自动摘要**。

⚠️ 本脚本默认写 `reports/AUTO_SUMMARY.md`(已 gitignore 的跑动产物),
**不再覆盖 `EVALUATION_REPORT.md`**。后者是人工维护的权威文档,含红线口径清单、
全量三方对比数据、作废数字存档说明与逐节口径注释,由自动生成会全部丢失
(历史事故:旧版直接 open(EVALUATION_REPORT.md,"w") 覆盖,任何一次 run_all
都会把 187 行人工文档压成基于陈旧 JSON 的 30 行简报)。

确需把自动摘要写回主文档时,必须显式加 `--write-main`,并先人工核对
`reports/*.json` 的新鲜度(本脚本会打印每个 JSON 的 mtime 与陈旧天数)。
"""
import argparse
import json
import math
import os
import sys
import time

REPORT_DIR = os.path.join(os.path.dirname(__file__), "reports")
MAIN_MD = os.path.join(os.path.dirname(__file__), "EVALUATION_REPORT.md")
AUTO_MD = os.path.join(REPORT_DIR, "AUTO_SUMMARY.md")
# 超过该天数的 JSON 视为陈旧: 索引/口径可能已变,数字不得直接对外引用
STALE_DAYS = 3

TARGETS = {
    "qa": {"metric": "hit@1 检索命中率", "target": ">= 85%", "key_fn": lambda r: r.get("hit_rates", {}).get("hit@1", 0)},
    "image": {"metric": "图像识别准确率", "target": ">= 80%", "key_fn": lambda r: r.get("overall_accuracy", 0)},
    "asr": {"metric": "方言识别可取率(1-CER)", "target": ">= 75%", "key_fn": lambda r: r.get("asr_accuracy_1_cer", 0)},
    "latency": {"metric": "响应时间", "target": "<= 3s"},
}


def load_report(name):
    p = os.path.join(REPORT_DIR, f"{name}.json")
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def _freshness(name):
    """返回 (mtime 日期串, 陈旧天数);文件不存在返回 (None, None)。"""
    p = os.path.join(REPORT_DIR, f"{name}.json")
    if not os.path.exists(p):
        return None, None
    age = (time.time() - os.path.getmtime(p)) / 86400
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(os.path.getmtime(p))), int(age)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--write-main", action="store_true",
                    help="把自动摘要写入 EVALUATION_REPORT.md(危险:会覆盖人工维护的权威文档;"
                         "默认只写 reports/AUTO_SUMMARY.md)")
    args = ap.parse_args()
    # Console encoding must not prevent writing the UTF-8 report on GBK hosts.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")

    reports = {m: load_report(f"{m}_report") for m in ["qa", "image", "asr"]}

    # 新鲜度告警:陈旧 JSON 的数字可能来自已废弃索引/旧口径,不得直接对外引用
    print("[report] 输入 JSON 新鲜度:")
    stale = []
    for m in ["qa", "image", "asr"]:
        mtime, age = _freshness(f"{m}_report")
        if mtime is None:
            print(f"  {m}_report.json: 缺失(该模块未运行)")
            continue
        flag = "  ⚠️ 陈旧" if age > STALE_DAYS else ""
        print(f"  {m}_report.json: {mtime} ({age} 天前){flag}")
        if age > STALE_DAYS:
            stale.append(f"{m}_report.json({age}天前)")
    if stale:
        print(f"[report] ⚠️ 以下输入超过 {STALE_DAYS} 天,数字可能已失效: {', '.join(stale)}")
        print("[report] ⚠️ 权威数字请以 EVALUATION_REPORT.md 人工核对后的口径为准。")

    lines = []
    lines.append("# 系统评测报告(自动生成)")
    lines.append("")
    lines.append("> ⚠️ 本文件由 `evaluation/generate_report.py` 自动生成,数字直接取自 "
                 "`reports/*.json`,**未经口径核对**。权威数据与红线清单见同目录 "
                 "`EVALUATION_REPORT.md`。生成时间:"
                 + time.strftime("%Y-%m-%d %H:%M")
                 + ("｜陈旧输入:" + ", ".join(stale) if stale else "") + "。")
    lines.append("")
    lines.append("对照《AI赋农-农业病虫害智能问答系统》三层功能评价指标。")
    lines.append("")
    lines.append("| 模块 | 指标 | 目标 | 实测 | 达标 |")
    lines.append("|------|------|------|------|------|")

    for module, meta in TARGETS.items():
        if module == "latency":
            continue
        r = reports[module]
        if not r:
            lines.append(f"| {module} | {meta['metric']} | {meta['target']} | 未运行 | - |")
            continue
        val = meta["key_fn"](r)
        val_str = f"{val}%" if isinstance(val, (int, float)) else str(val)
        # 解析目标数值(如 ">= 85%" -> 85)
        threshold = float("".join(ch for ch in meta["target"] if ch.isdigit() or ch == "."))
        passed = isinstance(val, (int, float)) and math.isfinite(val) and val >= threshold
        if module == "asr":
            passed = passed and r.get("failed_samples", 0) == 0
        lines.append(f"| {module} | {meta['metric']} | {meta['target']} | {val_str} | "
                     f"{'PASS' if passed else 'FAIL'} |")

    # 延迟
    # QA 检索延迟
    qa = reports["qa"]
    image = reports["image"]
    asr = reports["asr"]
    lines.append("")
    lines.append("## 各模块详情")
    lines.append("")

    if qa:
        lines.append("### QA(检索增强问答)")
        lines.append(f"- 样本: {qa.get('samples_used','-')} / 总 {qa.get('samples_total','-')}")
        lines.append(f"- hit@1: {qa.get('hit_rates',{}).get('hit@1','-')}% | "
                     f"hit@3: {qa.get('hit_rates',{}).get('hit@3','-')}% | "
                     f"hit@5: {qa.get('hit_rates',{}).get('hit@5','-')}%")
        lines.append(f"- 平均检索延迟: {qa.get('avg_retrieval_latency','-')}")
        if qa.get("llm"):
            llm = qa['llm']
            if llm.get("metric") == "keyword_coverage":
                lines.append(f"- LLM 关键词覆盖率（非准确率）: {llm.get('keyword_coverage', '-')}%；失败 {llm.get('errors', '-')} 条")
            else:
                lines.append("- 旧版 LLM 长度指标不能作为准确率，请重新评测。")
        lines.append("")

    if image:
        lines.append("### 图像识别")
        lines.append(f"- 总体准确率: {image.get('overall_accuracy','-')}% "
                     f"({'PASS' if image.get('pass_target_80') else 'FAIL'})")
        lines.append(f"- 类别数: {image.get('classes','-')} | 训练样本: {image.get('train_samples','-')} "
                     f"| 测试样本: {image.get('test_samples','-')}")
        lines.append(f"- 平均推理延迟: {image.get('avg_inference_latency','-')}")
        lines.append("")

    if asr:
        lines.append("### 方言识别(ASR)")
        lines.append(f"- 成功样本条件 CER: {asr.get('avg_cer','-')} | "
                     f"可取率(1-CER): {asr.get('asr_accuracy_1_cer','-')}% "
                     f"({'PASS' if asr.get('pass_target_75') else 'FAIL'})")
        lines.append(f"- 全部样本: {asr.get('samples','-')} | 失败: {asr.get('failed_samples', '未记录')} | 后端: {asr.get('backend','-')}")
        lines.append(f"- 整体 CER<=0.25 占比（包含失败分母）: {asr.get('pass_rate_cer_le25', '未记录')}%")
        lines.append(f"- 平均推理延迟: {asr.get('avg_inference_latency','-')}")
        lines.append("")

    lines.append("## 说明与待办")
    lines.append("")
    lines.append("- QA: 检索命中率与关键词覆盖率不代表语义准确率；语义质量须独立评估。")
    lines.append("- 图像: 基于 MobileNetV3-small 迁移学习(PlantVillage+PlantDoc L1 标注)。")
    lines.append("- ASR: 当前真实方言录音为 0,先用开源 hakka_ttasr 语料评测模型能力;"
                 "待线下采集真实录音后重新评测。")
    for module, key in (("qa", "avg_retrieval_latency_s"),
                        ("image", "avg_inference_latency_s"), ("asr", "avg_inference_latency_s")):
        value = (reports[module] or {}).get(key)
        valid = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0
        state = "PASS" if valid and value <= 3 else "FAIL" if valid else "未验证"
        lines.append(f"- {module} 平均延迟（目标 <= 3s）: {value if valid else '缺少有效测量'}；{state}。")
    if stale:
        lines.append("")
        lines.append(f"- ⚠️ **本报告含陈旧输入({', '.join(stale)})**,数字未经口径核对,"
                     "不得用于论文/答辩/申报材料。")

    body = "\n".join(lines)
    if args.write_main:
        # 显式要求才覆盖人工文档;先备份,避免误操作丢失红线清单与三方对比数据
        if os.path.exists(MAIN_MD):
            bak = MAIN_MD + time.strftime(".bak-%Y%m%d-%H%M%S")
            with open(MAIN_MD, encoding="utf-8") as src, open(bak, "w", encoding="utf-8") as dst:
                dst.write(src.read())
            print(f"[report] ⚠️ --write-main: 已备份原文档到 {bak}")
        with open(MAIN_MD, "w", encoding="utf-8") as f:
            f.write(body)
        print("[report] 已覆盖主文档:", MAIN_MD)
        print("[report] ⚠️ 覆盖后请人工核对红线清单与三方对比数据是否仍需保留。")
    else:
        os.makedirs(REPORT_DIR, exist_ok=True)
        with open(AUTO_MD, "w", encoding="utf-8") as f:
            f.write(body)
        print("[report] 已生成自动摘要:", AUTO_MD)
        print("[report] (未触碰人工维护的 EVALUATION_REPORT.md;如需覆盖请加 --write-main)")


if __name__ == "__main__":
    main()
