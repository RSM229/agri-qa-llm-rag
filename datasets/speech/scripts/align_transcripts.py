#!/usr/bin/env python3
"""方言录音 → 转写 → 文本对齐 流水线。

输入:
  --audio-dir   存放录音的目录(文件名须含记录 id,如 yue_0001.wav)
  --transcripts  datasets/speech/seed_transcripts.jsonl
  --out          对齐结果 datasets/speech/aligned_transcripts.jsonl

流程:
  1) 按 --asr 选择转写后端:
     - sensevoice : 本地 WSYue-ASR 的 SenseVoice-s-Yue(funasr),粤语专用;
     - hakka      : 开源客家话模型(Taiwan-Tongues-ASR-CE-pretrained-v1.0,
                    transformers pipeline,下载见 download_dialect_corpus.py);
     - none       : 未安装依赖时降级为"仅登记音频"。
  2) 用字符级编辑相似度(difflib)对齐 ASR 文本与参考文本,计算 CER。
  3) 输出 aligned 清单,供质检(方言老师复核方言转写)。

说明:客家话转写建议由母语者校准;语音物理采集见 speech/README.md。
"""
import argparse
import json
import os
import sys
from difflib import SequenceMatcher

MODELS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__),
                                          "..", "..", "speech", "models"))
HAKKA_MODEL_PATH = os.path.join(MODELS_DIR, "hakka_ttasr")


def infer_id(path: str) -> str:
    base = os.path.basename(path)
    stem = base.rsplit(".", 1)[0]
    return stem


def load_transcripts(path: str):
    with open(path, encoding="utf-8") as f:
        return {r["id"]: r for r in (json.loads(l) for l in f if l.strip())}


def load_audio(audio_dir: str):
    out = {}
    if not audio_dir or not os.path.isdir(audio_dir):
        return out
    for name in sorted(os.listdir(audio_dir)):
        if name.lower().endswith((".wav", ".mp3", ".flac", ".m4a")):
            out[infer_id(name)] = os.path.join(audio_dir, name)
    return out


def cer(ref: str, hyp: str) -> float:
    ratio = SequenceMatcher(None, ref, hyp).ratio()
    return round(1 - ratio, 4)


def load_sensevoice():
    from funasr import AutoModel  # noqa: PLC0415
    return AutoModel(model=os.path.join(
        os.path.dirname(__file__), "..", "..", "..", "WSYue-ASR",
        "sensevoice_small_yue"), device="cpu")


def load_hakka_pipeline():
    import torch  # noqa: F401, PLC0415
    from transformers import pipeline  # noqa: PLC0415
    if not os.path.isdir(HAKKA_MODEL_PATH):
        print("[警告] 未找到客家话模型,请先运行:", file=sys.stderr)
        print("  python datasets/speech/scripts/download_dialect_corpus.py"
              " --hakka-model", file=sys.stderr)
        return None
    print(f"[hakka] 加载模型 {HAKKA_MODEL_PATH} ...")
    # attn_implementation="eager" 避免 SDPA 内核在 CPU-only torch 下触发
    # Windows SEH 崩溃(0xC0000005),torch>=2.9+Python3.13 上已验证安全。
    return pipeline(
        "automatic-speech-recognition",
        model=HAKKA_MODEL_PATH,
        device=0 if torch.cuda.is_available() else -1,
        model_kwargs={"attn_implementation": "eager"},
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--audio-dir", default=os.path.abspath(os.path.join(
        os.path.dirname(__file__), "..", "recordings")))
    ap.add_argument("--transcripts", default=os.path.abspath(os.path.join(
        os.path.dirname(__file__), "..", "seed_transcripts.jsonl")))
    ap.add_argument("--out", default=os.path.abspath(os.path.join(
        os.path.dirname(__file__), "..", "aligned_transcripts.jsonl")))
    ap.add_argument("--asr", default="none",
                    choices=["sensevoice", "hakka", "none"])
    args = ap.parse_args()

    refs = load_transcripts(args.transcripts)
    audio = load_audio(args.audio_dir)
    print(f"参考文本: {len(refs)} 条; 录音: {len(audio)} 个")

    asr_model = None
    asr_lang_tag = None
    if args.asr == "sensevoice":
        try:
            asr_model = load_sensevoice()
            asr_lang_tag = "yue"
        except Exception as e:  # noqa: BLE001
            print(f"[警告] 加载 SenseVoice 失败: {e};以降级模式运行", file=sys.stderr)
    elif args.asr == "hakka":
        try:
            from transformers import pipeline as _p  # noqa: PLC0415
            asr_model = load_hakka_pipeline()
            asr_lang_tag = "hak"
        except Exception as e:  # noqa: BLE001
            print(f"[警告] 加载客家话模型失败: {e};以降级模式运行", file=sys.stderr)

    done = 0
    out_rows = []
    for rid in sorted(refs):
        rec = dict(refs[rid])
        wav = audio.get(rid)
        if not wav:
            rec["status"] = "pending"
            out_rows.append(rec)
            continue
        hyp = ""
        if asr_model is None:
            pass
        elif args.asr == "sensevoice":
            res = asr_model.generate(wav, language=asr_lang_tag, use_itn=True)
            hyp = (res[0].get("text") or "").strip() if res else ""
        else:  # hakka(transformers pipeline)
            out = asr_model(wav, generate_kwargs={"language": asr_lang_tag or "zh",
                                                  "task": "transcribe"})
            hyp = (out.get("text") or "").strip()
        rec["audio_path"] = wav
        rec["asr_text"] = hyp
        rec["asr_backend"] = args.asr
        rec["cer"] = cer(rec["zh_text"], hyp) if hyp else None
        rec["duration_s"] = None
        rec["status"] = "aligned" if hyp else "pending"
        done += 1
        out_rows.append(rec)

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        for r in out_rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"对齐完成: {done} 条录音已处理 -> {args.out}")
    print("提示: 客家话转写建议由母语者校准;语音物理采集见 speech/README.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())