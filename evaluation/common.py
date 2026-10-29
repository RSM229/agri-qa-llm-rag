"""评测公共工具:指标计算 + 报告输出。"""
import json
import os
import time


def overall_accuracy(correct: int, total: int) -> float:
    return round(correct / total * 100, 2) if total else 0.0


def hit_rate(hits: int, total: int) -> float:
    return round(hits / total * 100, 2) if total else 0.0


def cer(reference: str, hypothesis: str) -> float:
    """字符错误率(标准 Levenshtein 编辑距离 / 参考长度)。

    ⚠️ 空参考文本时 CER 在数学上未定义(分母为 0)。旧实现返回 0.0,等于
    "没有标准答案也算全对"——一个坏默认值会静默把缺陷伪装成满分。现改为
    抛 ValueError,迫使调用方显式过滤空参考(asr_eval.iter_corpus 已 `if txt:`
    跳过空转写)。归一化(标点/大小写/小数点)一律不做:CER 是字符级严格比对,
    "2.5%"→"25%" 必须算作错误(红线:小数点不可当标点删)。
    """
    r = (reference or "").strip()
    h = (hypothesis or "").strip()
    if not r:
        raise ValueError("CER 参考文本为空,指标未定义;调用方须先过滤空参考")
    d = _edit_distance(r, h)
    return round(d / len(r), 4)


def wer(reference: str, hypothesis: str) -> float:
    """词错误率(按空格分词;中文按字符,英文按空格)"""
    r_tokens = reference.strip().split()
    if not r_tokens:
        return 0.0
    h_tokens = hypothesis.strip().split()
    d = _edit_distance_tokens(r_tokens, h_tokens)
    return round(d / len(r_tokens), 4)


def _edit_distance(a: str, b: str) -> int:
    m, n = len(a), len(b)
    dp = list(range(n + 1))
    for i in range(1, m + 1):
        prev = dp[0]
        dp[0] = i
        for j in range(1, n + 1):
            cur = dp[j]
            cost = 0 if a[i - 1] == b[j - 1] else 1
            dp[j] = min(dp[j] + 1, dp[j - 1] + 1, prev + cost)
            prev = cur
    return dp[n]


def _edit_distance_tokens(a: list, b: list) -> int:
    m, n = len(a), len(b)
    dp = list(range(n + 1))
    for i in range(1, m + 1):
        prev = dp[0]
        dp[0] = i
        for j in range(1, n + 1):
            cur = dp[j]
            cost = 0 if a[i - 1] == b[j - 1] else 1
            dp[j] = min(dp[j] + 1, dp[j - 1] + 1, prev + cost)
            prev = cur
    return dp[n]


def format_latency(seconds: float) -> str:
    return f"{seconds * 1000:.0f} ms"


def write_report(report: dict, report_dir: str, name: str):
    os.makedirs(report_dir, exist_ok=True)
    json_path = os.path.join(report_dir, f"{name}.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    return json_path


TARGETS = {
    "qa_accuracy": 85.0,
    "image_accuracy": 80.0,
    "asr_accuracy": 75.0,  # 1-CER
    "latency_seconds": 3.0,
}


def pass_fail(module: str, metric: str, value: float) -> bool:
    """对照毕设三层功能指标(准确率/延迟阈值)。"""
    target = TARGETS.get(metric)
    if target is None:
        return None
    if module == "qa" and metric == "qa_accuracy":
        return value >= target
    if module == "image" and metric == "image_accuracy":
        return value >= target
    if module == "asr" and metric == "asr_accuracy":
        return value >= target
    if metric == "latency_seconds":
        return value <= target
    return None


class Timer:
    def __init__(self):
        self.start = time.perf_counter()

    def elapsed(self) -> float:
        return time.perf_counter() - self.start
