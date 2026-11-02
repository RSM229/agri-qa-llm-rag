"""ASR 方言识别评测:计算 CER/WER。

现状:真实方言录音为 0(待线下采集),先基于开源方言语料评测 ASR 模型能力:
  - 客家话: Taiwan-Tongues-ASR-CE 模型 + hakka_ttasr 语料(.tar 内 wav+txt)
指标:
  - CER(字符错误率) / 1-CER(近似可取率,要求 >= 75%)
  - per-utterance 统计
用法:
  python -m evaluation.asr_eval --sample 20 --max-seconds 15
"""
import argparse
import io
import json
import os
import sys
import tarfile
import time
import wave

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend")))

from evaluation.common import cer, write_report, format_latency  # noqa: E402

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
CORPUS_DIR = os.path.join(PROJECT_ROOT, "datasets", "speech", "corpora", "hakka_ttasr")
MODEL_DIR = os.path.join(PROJECT_ROOT, "datasets", "speech", "models", "hakka_ttasr")


def iter_corpus(tarballs):
    """从 webdataset tar 中产出 (wav_bytes, txt) 元组。"""
    for tb in tarballs:
        if not os.path.exists(tb):
            continue
        with tarfile.open(tb, "r") as t:
            names = t.getnames()
            for name in sorted(names):
                if name.endswith(".wav"):
                    base = name[:-4]
                    txtname = base + ".txt"
                    if txtname in names:
                        try:
                            wav = t.extractfile(name).read()
                            txt = t.extractfile(txtname).read().decode("utf-8").strip()
                            if txt:
                                yield name, wav, txt
                        except Exception:
                            continue


def wav_seconds(wav_bytes):
    """从 wav 头解析时长(秒);失败返回 None。

    用于 --max-seconds 过滤超长音频:该参数此前是死参数(定义了从未使用),
    导致 CPU 上偶发的超长音频把整轮评测拖到不可完成。
    """
    try:
        with wave.open(io.BytesIO(wav_bytes)) as w:
            frames = w.getnframes()
            rate = w.getframerate()
            return frames / float(rate) if rate else None
    except Exception:
        return None


def split_tarballs(split):
    """按分区返回 tarball 路径列表。

    ⚠️ "all" 分区必须 **test 在前**:取样循环攒够 --sample 就 break,而 train
    有 5000 条、test 只有 50 条,若 train 在前则小样本永远取不到 test
    (历史缺陷:--sample 10 恒取 train 前 10 条,59.91% 是在训练集上测得的)。
    """
    t = os.path.join(CORPUS_DIR, "test", "test-000000.tar")
    r = os.path.join(CORPUS_DIR, "train", "train-000000.tar")
    return {"test": [t], "train": [r], "all": [t, r]}[split]


def select_utterances(corpus_iter, sample, max_seconds=None):
    """从语料迭代器取样,返回 (utts, skipped_long)。

    max_seconds 生效点:超长音频跳过且**不占 sample 名额**,否则一条长音频
    会把配额吃掉、导致实际评测条数不足。
    """
    utts, skipped = [], 0
    for name, wav, txt in corpus_iter:
        if max_seconds and max_seconds > 0:
            dur = wav_seconds(wav)
            if dur is not None and dur > max_seconds:
                skipped += 1
                continue
        utts.append((name, wav, txt))
        if len(utts) >= sample:
            break
    return utts, skipped


def load_pipeline():
    """加载客家话 ASR pipeline(复用 align_transcripts 的 eager 修复)。"""
    import torch  # noqa: F401
    from transformers import pipeline  # noqa: F401
    if not os.path.isdir(MODEL_DIR):
        print("[asr] 未找到客家话模型,请先运行:")
        print("  python datasets/speech/scripts/download_dialect_corpus.py --hakka-model")
        return None
    print("[asr] 加载客家话模型:", MODEL_DIR)
    return pipeline(
        "automatic-speech-recognition",
        model=MODEL_DIR,
        device=-1,
        model_kwargs={"attn_implementation": "eager"},
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", type=int, default=8, help="评测条数(每条约10s音频,CPU较慢)")
    ap.add_argument("--max-seconds", type=float, default=20.0)
    ap.add_argument("--split", choices=["test", "train", "all"], default="test",
                    help="评测语料分区,默认 test。**评测必须用测试集**:历史版本 tarballs "
                         "以 train 在前且 sample 远小于 train 条数(5000),导致实际恒取 "
                         "train 前 N 条、test 集(50 条)从未被用到 —— 报告里的 59.91% "
                         "即是在训练集上测得,口径错误,已废弃。")
    ap.add_argument("--report-dir", default=os.path.join(os.path.dirname(__file__), "reports"))
    args = ap.parse_args()

    tarballs = split_tarballs(args.split)
    pipe = load_pipeline()
    if pipe is None:
        return 1

    print(f"[asr] 语料分区 = {args.split} | tarballs = {[os.path.basename(t) for t in tarballs]}")
    print("[asr] 读取语料 ...")
    utts, skipped_long = select_utterances(
        iter_corpus(tarballs), args.sample, args.max_seconds)
    print(f"[asr] 评测 {len(utts)} 条客家话音频(取自 {args.split} 分区"
          + (f";跳过 {skipped_long} 条超 {args.max_seconds}s)" if skipped_long else ")"))

    results = []
    total_cer = []
    total_n = len(utts)
    failures = 0
    lat_sum = 0.0
    pass_exact = 0
    # 预热:首条推理含模型冷启动(transformers 图构建/内存分配),CPU 上可达数分钟。
    # 不预热则首条延迟被摊进平均值 —— 历史报告 726744ms(=726秒/条)对 10s 音频
    # 意味 RTF≈72,而同项目粤语 SenseVoice 实测 RTF 仅 0.567,差 130 倍,
    # 即该数字是冷启动污染的产物,不能当作推理延迟对外引用。
    if utts:
        try:
            t0 = time.perf_counter()
            pipe(utts[0][1], generate_kwargs={"language": "zh", "task": "transcribe"})
            warmup_s = time.perf_counter() - t0
            print(f"[asr] 预热完成(首条含冷启动): {warmup_s:.1f}s")
        except Exception as e:
            warmup_s = None
            print(f"[asr] 预热失败,延迟数据将含冷启动: {e}")
    else:
        warmup_s = None

    lats = []
    for name, wav, ref in utts:
        try:
            t0 = time.perf_counter()
            out = pipe(wav, generate_kwargs={"language": "zh", "task": "transcribe"})
            lat = time.perf_counter() - t0
            lats.append(lat)
            lat_sum += lat
            hyp = (out.get("text") or "").strip()
            c = cer(ref, hyp)
        except Exception as e:
            failures += 1
            results.append({"utt": os.path.basename(name), "reference": ref, "error": str(e), "passed": False})
            print(f"  error {name}: {e}")
            continue
        total_cer.append(c)
        if c <= 0.25:
            pass_exact += 1
        results.append({
            "utt": os.path.basename(name),
            "reference": ref,
            "hypothesis": hyp,
            "cer": c,
            "latency_s": round(lat, 2),
        })
        if len(results) <= 3:
            print(f"  ref: {ref[:40]}")
            print(f"  hyp: {hyp[:40]}  cer={c}")

    if total_n == 0:
        print("[asr] 无有效评测样本")
        return 1

    successful = total_n - failures
    avg_cer = sum(total_cer) / successful if successful else None
    accuracy = (1 - avg_cer) * 100 if avg_cer is not None else None
    avg_lat = lat_sum / len(lats) if lats else None
    report = {
        "module": "asr",
        "backend": "Taiwan-Tongues-ASR-CE (hak)",
        "corpus_split": args.split,
        "max_seconds": args.max_seconds,
        "skipped_too_long": skipped_long,
        "samples": total_n,
        "successful_samples": successful,
        "failed_samples": failures,
        "failure_rate": round(failures / total_n * 100, 2),
        "cer_scope": "successful_samples_only",
        "avg_cer": round(avg_cer, 4) if avg_cer is not None else None,
        "asr_accuracy_1_cer": round(accuracy, 2) if accuracy is not None else None,
        "pass_target_75": failures == 0 and accuracy is not None and accuracy >= 75.0,
        "pass_rate_cer_le25": round(pass_exact / total_n * 100, 2),
        "warmup_seconds": round(warmup_s, 2) if warmup_s is not None else None,
        "warmup_note": ("首条含模型冷启动,已单列并计入预热、不计入下方延迟统计"
                        if warmup_s is not None else "预热未执行,延迟可能含冷启动"),
        "avg_inference_latency_s": round(avg_lat, 2) if avg_lat is not None else None,
        "avg_inference_latency": format_latency(avg_lat) if avg_lat is not None else "-",
        # 只给平均值看不出分布,冷启动污染时会呈现"均值≈最大值"的病态特征
        "latency_min_s": round(min(lats), 2) if lats else None,
        "latency_max_s": round(max(lats), 2) if lats else None,
        "latency_median_s": round(sorted(lats)[len(lats) // 2], 2) if lats else None,
        "utterance_results": results,
    }
    out = write_report(report, args.report_dir, "asr_report")
    print(f"\n=== ASR 识别结果 ===")
    print(f"  条件CER: {avg_cer} | 条件可取率(1-CER): {accuracy}；失败 {failures}/{total_n}")
    print(f"  整体CER<=0.25占比: {report['pass_rate_cer_le25']}%；达标: {report['pass_target_75']}")
    print(f"[asr] 报告已写入: {out}")
    return 0 if report["pass_target_75"] else 1


if __name__ == "__main__":
    sys.exit(main())
