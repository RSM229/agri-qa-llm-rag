#!/usr/bin/env python3
"""下载开源方言 ASR 模型与语料,作为中粤/客家话“预训练底座”。

路线 3(开源底座 + 少量自采对齐):用开源语料/模型做 ASR 底座,
再叠加本项目自采的农业问答句录音(seed_transcripts.jsonl)做领域对齐。

默认下载清单:
  A. 客家话 ASR 模型  adi-gov-tw/Taiwan-Tongues-ASR-CE-pretrained-v1.0
     (Whisper-large-v2 系,支持 hak;约 3.2GB,Transformers 格式)
     -> datasets/speech/models/hakka_ttasr/
  B. 客家话语料      adi-gov-tw/Taiwan-Tongues-ASR-CE-dataset-hakka
     (WebDataset .tar,约 1.6GB,train+test)
     -> datasets/speech/corpora/hakka_ttasr/
  C. 粤语语料元数据  ASLP-lab/WenetSpeech-Yue
     (wenetspeech_yue_meta.jsonl,约 11.3GB;含音频路径/时长/SNR 等)
     -> datasets/speech/corpora/wenetspeech_yue/

用法:
  python download_dialect_corpus.py --list           # 仅打印下载清单
  python download_dialect_corpus.py --hakka-model    # 只下客家话 ASR 模型
  python download_dialect_corpus.py --hakka-corpus   # 只下客家话语料
  python download_dialect_corpus.py --yue-metadata   # 只下粤语语料元数据
  python download_dialect_corpus.py --all            # 全部下载(默认)

网络:支持 HuggingFace 镜像 HF_ENDPOINT=https://hf-mirror.com;
系统代理自动生效(HTTP_PROXY/HTTPS_PROXY 或 ~/.kaggle/kaggle.json 的 proxy)。
"""
import argparse
import json
import os
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
MODEL_DIR = os.path.join(ROOT, "speech", "models")
CORPUS_DIR = os.path.join(ROOT, "speech", "corpora")

# (目标, 仓库ID, 目标目录, 说明)
ITEMS = [
    {
        "key": "hakka-model",
        "repo": "adi-gov-tw/Taiwan-Tongues-ASR-CE-pretrained-v1.0",
        "local": os.path.join(MODEL_DIR, "hakka_ttasr"),
        "desc": "客家话 ASR 模型(Whisper-large-v2 系,支持 hak)",
    },
    {
        "key": "hakka-corpus",
        "repo": "adi-gov-tw/Taiwan-Tongues-ASR-CE-dataset-hakka",
        "local": os.path.join(CORPUS_DIR, "hakka_ttasr"),
        "desc": "客家话开源语料(WebDataset .tar,train+test)",
    },
    {
        "key": "yue-metadata",
        "repo": "ASLP-lab/WenetSpeech-Yue",
        "local": os.path.join(CORPUS_DIR, "wenetspeech_yue"),
        "desc": "粤语大语料元数据(含音频路径/时长/SNR,约 11.3GB)",
    },
]


def which_proxy() -> str:
    """优先读取 kaggle.json 里的代理,其次走系统代理(供下载用)。"""
    kaggle_json = os.path.join(os.path.expanduser("~"), ".kaggle", "kaggle.json")
    if os.path.exists(kaggle_json):
        try:
            with open(kaggle_json, encoding="utf-8") as f:
                proxy = json.load(f).get("proxy")
            if proxy:
                return proxy
        except Exception:  # noqa: BLE001
            pass
    return os.environ.get("HTTPS_PROXY") or os.environ.get("HTTP_PROXY") or ""


def ensure_hf_hub() -> None:
    try:
        import huggingface_hub  # noqa: F401
    except ImportError:
        print("[安装] 未检测到 huggingface_hub,尝试 pip 安装 ...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-U",
                               "huggingface_hub"])


def download(item: dict, hf_endpoint: str) -> None:
    print(f"\n[{item['key']}] 下载 {item['repo']} -> {item['local']}")
    print(f"  说明: {item['desc']}")
    from huggingface_hub import snapshot_download
    snapshot_download(
        repo_id=item["repo"],
        repo_type="model" if item["key"] == "hakka-model" else "dataset",
        local_dir=item["local"],
        local_dir_use_symlinks=False,
    )
    print(f"  [完成] {item['key']}")


def main() -> int:
    ap = argparse.ArgumentParser(description="下载开源方言 ASR 模型与语料")
    ap.add_argument("--list", action="store_true", help="仅打印下载清单")
    ap.add_argument("--hakka-model", action="store_true", help="只下载客家话 ASR 模型")
    ap.add_argument("--hakka-corpus", action="store_true", help="只下载客家话语料")
    ap.add_argument("--yue-metadata", action="store_true", help="只下载粤语语料元数据")
    ap.add_argument("--all", action="store_true", help="下载全部(默认)")
    ap.add_argument("--endpoint", default=os.environ.get("HF_ENDPOINT", ""),
                    help=r"HuggingFace 镜像,如 https://hf-mirror.com")
    args = ap.parse_args()

    if args.endpoint:
        os.environ["HF_ENDPOINT"] = args.endpoint.rstrip("/")

    if args.list:
        for it in ITEMS:
            print(f"- {it['key']}: {it['repo']} -> {it['local']}  ({it['desc']})")
        return 0

    proxy = which_proxy()
    if proxy:
        os.environ.setdefault("HTTP_PROXY", proxy)
        os.environ.setdefault("HTTPS_PROXY", proxy)
        print(f"[代理] 使用 {proxy}")

    selected = []
    if args.hakka_model:
        selected = [i for i in ITEMS if i["key"] == "hakka-model"]
    elif args.hakka_corpus:
        selected = [i for i in ITEMS if i["key"] == "hakka-corpus"]
    elif args.yue_metadata:
        selected = [i for i in ITEMS if i["key"] == "yue-metadata"]
    else:
        selected = ITEMS  # --all 或默认

    ensure_hf_hub()
    import huggingface_hub
    print(f"[hub] huggingface_hub {huggingface_hub.__version__} "
          f"endpoint={os.environ.get('HF_ENDPOINT', 'https://huggingface.co')}")
    for it in selected:
        download(it, args.endpoint)
    print("\n全部完成。下一步:")
    print("  python datasets/speech/scripts/align_transcripts.py --asr hakka"
          "  # 用客家话模型对齐录音")
    return 0


if __name__ == "__main__":
    sys.exit(main())