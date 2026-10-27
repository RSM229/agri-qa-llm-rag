#!/usr/bin/env python3
"""将 QA 微调数据转换为 ms-swift 可训练的 standard chatml jsonl。

相比智谱格式,有两处调整:
  1. system 角色附加 metadata.loss=false,避免系统提示计入 loss;
  2. 输出每条样本的 token 长度统计,供 swift --max_length 参数使用。

token 统计优先加载真实 tokenizer(Qwen2),不可用时退化为启发式估算。

用法:
    python backend/scripts/convert_to_swift.py
    python backend/scripts/convert_to_swift.py --model Qwen/Qwen2.5-3B-Instruct
"""
import argparse
import json
import os
import re

os.environ.setdefault("HF_HUB_OFFLINE", "1")

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DEFAULT_INPUT_DIR = os.path.join(PROJECT_ROOT, "datasets", "text", "qa", "zhipu_finetune")
DEFAULT_OUTPUT_DIR = os.path.join(PROJECT_ROOT, "datasets", "text", "qa", "swift_finetune")
DEFAULT_MODEL = "Qwen/Qwen2.5-7B-Instruct"

SPLITS = ("train", "val", "test")


def _approx_len(text: str) -> int:
    """启发式 token 估算:中文约 1 token/字,非中文字符约 0.5 token/个。"""
    han = len(re.findall(r"[\u4e00-\u9fff]", text))
    other = len(re.findall(r"[^\u4e00-\u9fff\s]", text))
    return int(han + other * 0.5 + text.count(" ") * 0.2) + 2


class TokenCounter:
    """优先使用真实 tokenizer 统计,加载失败则退化为启发式估算。"""

    def __init__(self, model: str):
        self._estimating = False
        self._tokenizer = None
        try:
            from transformers import AutoTokenizer
            self._tokenizer = AutoTokenizer.from_pretrained(model, trust_remote_code=True)
            print(f"[swift] 使用真实 tokenizer: {model}")
        except Exception as e:
            self._estimating = True
            print(f"[swift] tokenizer 加载失败({type(e).__name__}: {e}),改用启发式估算")

    def count(self, text: str) -> int:
        if self._tokenizer is None:
            return _approx_len(text)
        return len(self._tokenizer.encode(text))

    @property
    def estimating(self) -> bool:
        return self._estimating


def process_split(name: str, input_dir: str, output_dir: str,
                  counter: TokenCounter, max_length: int) -> tuple[int, int, int]:
    src = os.path.join(input_dir, f"{name}.jsonl")
    dst = os.path.join(output_dir, f"{name}.jsonl")
    if not os.path.isfile(src):
        print(f"[swift] 跳过 {name}: 未找到 {src}")
        return 0, 0, 0

    n = 0
    over = 0
    max_tok = 0
    with open(src, encoding="utf-8") as f, open(dst, "w", encoding="utf-8") as fo:
        for line in f:
            line = line.strip()
            if not line:
                continue
            item = json.loads(line)
            msgs = item.get("messages", [])
            for m in msgs:
                if m.get("role") == "system":
                    m["metadata"] = {"loss": False}
            tokens = sum(counter.count(m.get("content", "")) for m in msgs)
            n += 1
            max_tok = max(max_tok, tokens)
            if max_length and tokens > max_length:
                over += 1
            fo.write(json.dumps(item, ensure_ascii=False) + "\n")

    flag = "估算" if counter.estimating else "实测"
    print(f"[swift] {name}: {n} 条,最大 {flag} token: {max_tok}"
          + (f",超过 max_length={max_length}: {over} 条" if max_length else ""))
    return n, max_tok, over


def main():
    ap = argparse.ArgumentParser(description="转换 QA 微调数据为 ms-swift 格式")
    ap.add_argument("--input-dir", default=DEFAULT_INPUT_DIR)
    ap.add_argument("--output-dir", default=DEFAULT_OUTPUT_DIR)
    ap.add_argument("--model", default=DEFAULT_MODEL, help="用于 token 统计的 tokenizer 名称")
    ap.add_argument("--no-offline", action="store_true", help="允许在线下载 tokenizer(默认离线查本地缓存)")
    ap.add_argument("--max-length", type=int, default=2048, help="参考 max_length,仅统计不截断")
    args = ap.parse_args()

    if args.no_offline:
        os.environ.pop("HF_HUB_OFFLINE", None)

    counter = TokenCounter(args.model)
    os.makedirs(args.output_dir, exist_ok=True)

    total = 0
    all_max = 0
    for name in SPLITS:
        n, mx, _ = process_split(name, args.input_dir, args.output_dir, counter, args.max_length)
        total += n
        all_max = max(all_max, mx)

    suggested = 4096 if all_max >= 4096 else all_max
    if suggested < args.max_length:
        suggested = args.max_length
    print(f"\n[swift] 完成: {total} 条 -> {args.output_dir}")
    print(f"[swift] 训练建议参数: swift sft --max_length {suggested}")

    if not total:
        raise SystemExit(1)


if __name__ == "__main__":
    main()