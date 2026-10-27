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
import json
import os
import sys
import tarfile
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend")))

from evaluation.common import cer, wer, write_report, format_latency  # noqa: E402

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
    ap.add_argument("--report-dir", default=os.path.join(os.path.dirname(__file__), "reports"))
    args = ap.parse_args()

    tarballs = [
        os.path.join(CORPUS_DIR, "train", "train-000000.tar"),
        os.path.join(CORPUS_DIR, "test", "test-000000.tar"),
    ]
    pipe = load_pipeline()
    if pipe is None:
        return 1

    print("[asr] 读取语料 ...")
    utts = []
    for name, wav, txt in iter_corpus(tarballs):
        # 检查时长粗略: wav header 可读取采样率/帧数
        utts.append((name, wav, txt))
        if len(utts) >= args.sample:
            break
    print(f"[asr] 评测 {len(utts)} 条客家话音频")

    results = []
    total_cer = []
    total_n = 0
    lat_sum = 0.0
    pass_exact = 0
    for name, wav, ref in utts:
        try:
            t0 = time.perf_counter()
            out = pipe(wav, generate_kwargs={"language": "zh", "task": "transcribe"})
            lat = time.perf_counter() - t0
            lat_sum += lat
        except Exception as e:
            print(f"  error {name}: {e}")
            continue
        hyp = (out.get("text") or "").strip()
        c = cer(ref, hyp)
        total_cer.append(c)
        total_n += 1
        if c <= 0.25:
            pass_exact += 1
        results.append({
            "utt": os.path.basename(name),
            "reference": ref,
            "hypothesis": hyp,
            "cer": c,
        })
        if len(results) <= 3:
            print(f"  ref: {ref[:40]}")
            print(f"  hyp: {hyp[:40]}  cer={c}")

    if total_n == 0:
        print("[asr] 无有效评测样本")
        return 1

    avg_cer = sum(total_cer) / total_n
    accuracy = (1 - avg_cer) * 100
    avg_lat = lat_sum / total_n
    report = {
        "module": "asr",
        "backend": "Taiwan-Tongues-ASR-CE (hak)",
        "samples": total_n,
        "avg_cer": round(avg_cer, 4),
        "asr_accuracy_1_cer": round(accuracy, 2),
        "pass_target_75": accuracy >= 75.0,
        "pass_rate_cer_le25": round(pass_exact / total_n * 100, 2),
        "avg_inference_latency_s": round(avg_lat, 2),
        "avg_inference_latency": format_latency(avg_lat),
        "utterance_results": results,
    }
    out = write_report(report, args.report_dir, "asr_report")
    print(f"\n=== ASR 识别结果 ===")
    print(f"  平均 CER: {avg_cer:.4f} | 可取率(1-CER): {accuracy:.2f}% (目标>=75%) -> "
          f"{'PASS(达标)' if accuracy >= 75 else 'FAIL(未达标)'}")
    print(f"  CER<=0.25 占比: {report['pass_rate_cer_le25']}%")
    print(f"  平均推理延迟: {format_latency(avg_lat)}")
    print(f"[asr] 报告已写入: {out}")


if __name__ == "__main__":
    main()
