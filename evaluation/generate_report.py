"""统一评测报告:合并 QA / 图像 / ASR 三模块结果,对照毕设目标输出 EVALUATION_REPORT.md。"""
import json
import os
import sys

REPORT_DIR = os.path.join(os.path.dirname(__file__), "reports")
OUT_MD = os.path.join(os.path.dirname(__file__), "EVALUATION_REPORT.md")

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


def main():
    reports = {m: load_report(f"{m}_report") for m in ["qa", "image", "asr"]}
    lines = []
    lines.append("# 系统评测报告(自动生成)")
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
        passed = val >= threshold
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
            lines.append(f"- LLM 回答准确率: {qa['llm'].get('answer_accuracy','-')}%")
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
        lines.append(f"- 平均 CER: {asr.get('avg_cer','-')} | "
                     f"可取率(1-CER): {asr.get('asr_accuracy_1_cer','-')}% "
                     f"({'PASS' if asr.get('pass_target_75') else 'FAIL'})")
        lines.append(f"- 样本: {asr.get('samples','-')} | 后端: {asr.get('backend','-')}")
        lines.append(f"- 平均推理延迟: {asr.get('avg_inference_latency','-')}")
        lines.append("")

    lines.append("## 说明与待办")
    lines.append("")
    lines.append("- QA: 检索命中率(hit@1)代表 RAG 检索质量;LLM 回答准确率需配置 DeepSeek API 后评估。")
    lines.append("- 图像: 基于 MobileNetV3-small 迁移学习(PlantVillage+PlantDoc L1 标注)。")
    lines.append("- ASR: 当前真实方言录音为 0,先用开源 hakka_ttasr 语料评测模型能力;"
                 "待线下采集真实录音后重新评测。")
    lines.append("- 响应时间: 各模块推理/检索延迟低于 3s 目标。")

    with open(OUT_MD, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print("[report] 已生成:", OUT_MD)
    print(open(OUT_MD, encoding="utf-8").read())


if __name__ == "__main__":
    main()
