"""离线转换现有客家话权重，原始权重保留；不下载或覆盖已有模型。"""
import argparse
import json
import os
from pathlib import Path
import sys
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    from app.config import settings
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", default=settings.LOCAL_HAKKA_MODEL_ROOT)
    parser.add_argument("--output", default=settings.LOCAL_HAKKA_CT2_ROOT)
    args = parser.parse_args()
    source = Path(args.source).resolve() if args.source else Path(__file__).resolve().parents[2] / "datasets/speech/models/hakka_ttasr"
    target = Path(args.output).resolve()
    required = ("model.bin", "config.json", "tokenizer.json", "vocabulary.json")
    if target.exists():
        if all((target / name).is_file() for name in required):
            print("已存在完整模型，未覆盖：", target)
            return
        raise ValueError("目标目录存在但模型不完整，请使用新的输出目录。")
    if not (source / "config.json").is_file():
        raise ValueError("未找到本地客家话模型。")
    os.environ["HF_HUB_OFFLINE"] = "1"
    import torch  # noqa: F401：Windows 下需先于 Transformers/scipy 加载。
    from ctranslate2.converters import TransformersConverter
    stage = target.with_name(target.name + ".staging-" + uuid.uuid4().hex[:8])
    target.parent.mkdir(parents=True, exist_ok=True)
    copies = [name for name in ("tokenizer.json", "preprocessor_config.json", "LICENSE", "README.md") if (source / name).is_file()]
    TransformersConverter(str(source), copy_files=copies).convert(str(stage), quantization="int8")
    if not all((stage / name).is_file() for name in required):
        raise ValueError("转换产物不完整，未发布。")
    (stage / "conversion.json").write_text(json.dumps({"source": str(source), "quantization": "int8", "offline": True}, ensure_ascii=False, indent=2), encoding="utf-8")
    stage.rename(target)
    print("转换完成：", target)


if __name__ == "__main__":
    main()
