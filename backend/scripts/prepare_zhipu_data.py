#!/usr/bin/env python3
"""将 QA 对转换为智谱AI微调格式 (JSONL)。

转换后的格式:
{"messages": [{"role": "system", "content": "..."}, {"role": "user", "content": "..."}, {"role": "assistant", "content": "..."}]}

用法:
    python prepare_zhipu_data.py
"""
import json
import random
import os

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
INPUT_PATH = os.path.join(PROJECT_ROOT, "datasets", "text", "qa", "qa_pairs_full.jsonl")
OUTPUT_DIR = os.path.join(PROJECT_ROOT, "datasets", "text", "qa", "zhipu_finetune")

SYSTEM_PROMPT = """你是一个专业的农业病虫害诊断助手，名叫"AI赋农"。你的职责是：
1. 根据用户描述的症状，准确判断可能的病虫害类型
2. 提供科学、实用的防治方案和用药建议
3. 优先推荐绿色防控和生物防治方法
4. 如需使用农药，会推荐安全、高效的药剂并说明使用方法
5. 用简洁易懂的语言回答，让农户能够理解和操作"""

def convert():
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    samples = []
    with open(INPUT_PATH, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue

            q = item.get("question", "").strip()
            a = item.get("answer", "").strip()
            if not q or not a:
                continue

            samples.append({
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": q},
                    {"role": "assistant", "content": a},
                ]
            })

    print(f"共 {len(samples)} 条有效样本")

    random.seed(42)
    random.shuffle(samples)

    n = len(samples)
    train_n = int(n * 0.9)
    val_n = int(n * 0.05)

    train_data = samples[:train_n]
    val_data = samples[train_n:train_n + val_n]
    test_data = samples[train_n + val_n:]

    for name, data in [("train", train_data), ("val", val_data), ("test", test_data)]:
        path = os.path.join(OUTPUT_DIR, f"{name}.jsonl")
        with open(path, "w", encoding="utf-8") as f:
            for item in data:
                f.write(json.dumps(item, ensure_ascii=False) + "\n")
        print(f"{name}: {len(data)} 条 -> {path}")

    print(f"\n数据已保存到 {OUTPUT_DIR}/")
    print(f"请将 train.jsonl 上传到智谱AI平台进行微调")


if __name__ == "__main__":
    convert()
