"""Verify container ASR mounts; optionally transcribe a dialect-specific sample."""
import argparse
import json
from pathlib import Path
from app.config import settings


def check_paths():
    project = Path(__file__).resolve().parents[2]
    yue = Path(settings.LOCAL_ASR_ROOT) if settings.LOCAL_ASR_ROOT else project / "WSYue-ASR"
    hakka = Path(settings.LOCAL_HAKKA_MODEL_ROOT) if settings.LOCAL_HAKKA_MODEL_ROOT else project / "datasets/speech/models/hakka_ttasr"
    ct2 = Path(settings.LOCAL_HAKKA_CT2_ROOT)
    return {
        "yue": any((yue / model / config).is_file() and (yue / model / weights).is_file()
                   for model, config, weights in (("sensevoice_small_yue", "config.yaml", "model.pt"),
                                                  ("u2pp_conformer_yue", "train.yaml", "u2pp_conformer_yue.pt"))),
        "hakka_original": (hakka / "config.json").is_file() and any((hakka / name).is_file()
                           for name in ("model.safetensors", "pytorch_model.bin")),
        "hakka_int8": (ct2 / "model.bin").is_file() and (ct2 / "config.json").is_file(),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dialect", choices=("yue", "hakka", "mandarin"), default="yue")
    parser.add_argument("--audio", type=Path)
    args = parser.parse_args()
    paths = check_paths()
    print(json.dumps(paths))
    if args.audio:
        from app.services.ai.local_asr import _load_engine, _infer
        engine = _load_engine(args.dialect)
        if engine is None:
            raise SystemExit("ASR engine unavailable for " + args.dialect)
        transcript = _infer(engine, str(args.audio.resolve()), args.dialect)
        if not transcript:
            raise SystemExit("Empty transcription")
        print(transcript)
    elif not paths["yue"] or not (paths["hakka_original"] or paths["hakka_int8"]):
        raise SystemExit("Required ASR model files missing")
