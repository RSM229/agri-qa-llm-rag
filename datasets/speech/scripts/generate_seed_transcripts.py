#!/usr/bin/env python3
"""从文本问答库挑选 500+ 条农业问答句,生成粤语/客家话语音采集的"文本种子"。

说明:语音样本的音频必须真实采集(与农技站/方言点合作或众包录制)。
本脚本负责: 生成待录音/待转写的对齐文本(rar, 标准中文 + 方言转写两列),
并生成双方言 id 记录,使"方言对齐语料"框架可被 505+ 条 × 2 方言 覆盖。

输出: datasets/speech/seed_transcripts.jsonl
"""
import json
import os
import re

BASE = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
QA = os.path.join(BASE, "datasets", "text", "qa", "qa_pairs_full.jsonl")
OUT = os.path.join(BASE, "datasets", "speech", "seed_transcripts.jsonl")
N_PER_DIALECT = 560  # 目标: 每条 1 个标准句,双方言 560×2

DIRTY = re.compile(r"(来源[:：]|关联|concepts/|entities/|sources/|raw/)")


def pick_sentences():
    rows = []
    with open(QA, encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            a = r["answer"].strip()
            if not (10 <= len(a) <= 60):
                continue
            if DIRTY.search(a):
                continue
            q = r["question"].strip()
            rows.append({"question": q, "answer": a, "type": r.get("type", "")})
            if len(rows) >= N_PER_DIALECT:
                break
    return rows


def main():
    rows = pick_sentences()
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    recs = []
    for i, r in enumerate(rows, 1):
        for dialect, code in (("yue", "粤语"), ("hakka", "客家话")):
            recs.append({
                "id": f"{code}_{i:04d}",
                "dialect": dialect,
                "zh_text": r["answer"],
                "source_question": r["question"],
                "dialect_text": "",
                "dialect_expert": "",
                "audio_path": "",
                "duration_s": None,
                "status": "pending",   # pending -> recorded -> aligned -> reviewed
                "cer": None,
            })
    with open(OUT, "w", encoding="utf-8") as f:
        for r in recs:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"生成语音文本种子: {len(recs)} 条(粤语 {N_PER_DIALECT} + 客家话 {N_PER_DIALECT})")
    for r in recs[:3]:
        print(" -", r["id"], r["zh_text"])
    print("输出:", OUT)


if __name__ == "__main__":
    main()