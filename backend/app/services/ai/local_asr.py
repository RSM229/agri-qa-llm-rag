"""本地方言语音识别 (粤语/客家话) 封装。

优先使用 FunASR (ModelScope) 加载 WSYue-ASR 目录下的本地模型。
模型根目录可由 settings.LOCAL_ASR_ROOT 指定（容器内挂载点），
默认取项目根下的 WSYue-ASR。
运行环境未安装 funasr/modelscope 时返回空字符串或 False，由上层给出提示——
纯本地模式（LOCAL_ONLY）下不会再回退到云端 ASR。
"""
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from typing import List, Optional

from app.config import settings

_logger = logging.getLogger(__name__)


class ASRServiceError(RuntimeError):
    """本地 ASR 服务级故障（模型不可用/推理异常/超时）。

    与「没有识别出内容」（静音、低置信）区分开，便于上层返回 503 而非 422（B6-10）。
    """

_PROJECT_ROOT = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "..", "..")
)


def _asr_root() -> str:
    """ASR 模型根目录：显式配置优先，否则用项目根下的 WSYue-ASR。"""
    configured = (getattr(settings, "LOCAL_ASR_ROOT", "") or "").strip()
    if configured:
        return configured
    return os.path.join(_PROJECT_ROOT, "WSYue-ASR")


_ASR_ROOT = _asr_root()

# 方言 -> 本地模型目录 (可按需调整)
_MODEL_DIRS = {
    "yue": [
        os.path.join(_ASR_ROOT, "sensevoice_small_yue"),
        os.path.join(_ASR_ROOT, "u2pp_conformer_yue"),
    ],
}

# 农业领域热词（context biasing）
# 来源: datasets/speech/seed_transcripts.jsonl 抽取的高频专名/术语 + 知识库常见防治对象。
# ASR 对专名/生僻化学农药最多同音替换(如"草地贪夜蛾"->"草地贪夜鹅")，热词提示可显著压 CER。
_AGRICULTURE_HOTWORDS = [
    "草地贪夜蛾", "稻纵卷叶螟", "稻飞虱", "白背飞虱", "褐飞虱",
    "稻瘟病", "小麦条锈病", "白叶枯病", "纹枯病", "赤霉病",
    "玉米螟", "二化螟", "棉铃虫", "菜青虫", "小菜蛾", "蚜虫", "红蜘蛛",
    "氟啶虫胺腈", "呋虫胺", "氯虫苯甲酰胺", "吡虫啉", "阿维菌素",
    "杀虫剂", "杀菌剂", "除草剂", "绿色防控", "统防统治",
    "虫口夺粮", "植物检疫", "有害生物", "抗药性", "测土配方", "轮作",
]


def _hotword_text(dialect: str) -> str:
    """生成热词提示串：whisper 系走 initial_prompt，SenseVoice 走 hotword 参数。"""
    words = "、".join(_AGRICULTURE_HOTWORDS)
    if dialect == "hakka":
        return "客家话农业问答。关注词：%s" % words
    return "农业病虫害防治问答。关注词：%s" % words


# ASR 转写后纠错：{识别错误写法: 正确写法}（整词替换，按长词优先）。
# 说明: 当前为种子级样例映射，等真实录音对齐后应依据
# datasets/speech/aligned_transcripts.jsonl 中 cer>0.15 的 (asr_text vs 参考文本)
# 逐条扩充，切勿凭空堆词表。
_ASR_CORRECTIONS = {
    "草地贪夜鹅": "草地贪夜蛾",
    "稻飞尸": "稻飞虱",
    "稻温病": "稻瘟病",
}


def _apply_corrections(text: str) -> str:
    """按长词优先对转写文本做术语纠错。"""
    if not text:
        return text
    for wrong, right in sorted(_ASR_CORRECTIONS.items(), key=lambda kv: -len(kv[0])):
        if wrong != right:
            text = text.replace(wrong, right)
    return text


# 转写置信度: SenseVoice 返回的 dict 含 confidence 字段(0~1)。
# 低于该值视为低置信, 由调用方提示用户重说, 避免错误文本污染问答。
_ASR_MIN_CONFIDENCE = 0.5


def _hakka_root() -> str:
    return settings.LOCAL_HAKKA_MODEL_ROOT or os.path.join(
        _PROJECT_ROOT, "datasets", "speech", "models", "hakka_ttasr"
    )

_engine_lock = threading.Lock()
_engines = {}


class _HakkaCPUModel:
    """仅从本地转换权重加载，避免自动下载或换成其它语言模型。"""
    def __init__(self, model_dir: str):
        from faster_whisper import WhisperModel
        self.model = WhisperModel(
            model_dir, device="cpu", compute_type="int8", local_files_only=True,
            cpu_threads=settings.LOCAL_ASR_CPU_THREADS, num_workers=1,
        )
        self.lock = threading.Lock()

    def __call__(self, path: str, generate_kwargs=None):
        kwargs = generate_kwargs or {}
        # 热词提示: faster-whisper 的 initial_prompt 会引导解码偏向农业专名,
        # 对"草地贪夜蛾/稻飞虱"等低频词显著降低同音替换。
        prompt = _hotword_text("hakka")
        with self.lock:
            segments, _ = self.model.transcribe(
                path, language="zh", beam_size=settings.LOCAL_HAKKA_BEAM_SIZE,
                temperature=0.0, condition_on_previous_text=False, vad_filter=True,
                max_new_tokens=kwargs.get("max_new_tokens", 128),
                initial_prompt=prompt,
            )
            return {"text": "".join(segment.text for segment in segments).strip()}


def _make_ascii_link(src_dir: str) -> str:
    """将含中文的模型目录通过 Junction 链接到 ASCII 路径,返回可加载路径。

    Windows 下 sentencepiece 无法读取含中文/非 ASCII 字符的绝对路径,
    因此把 WSYue-ASR 下的模型目录软链到系统临时目录(纯 ASCII 路径)。
    若磁盘不支持 junction 则回退返回原路径。
    """
    if os.name != "nt" or not src_dir or not os.path.isdir(src_dir):
        return src_dir

    try:
        link_root = os.path.join(tempfile.gettempdir(), "agri_asr_links")
        os.makedirs(link_root, exist_ok=True)
        key = os.path.basename(src_dir.rstrip("/\\"))
        link = os.path.join(link_root, key)
        # 清理失效的旧链接然后重建
        if os.path.isdir(link):
            try:
                if os.path.realpath(link) == os.path.realpath(src_dir):
                    return link
                os.rmdir(link)
            except OSError:
                parent = os.path.realpath(src_dir)
                if os.path.realpath(link) == parent:
                    return link
                shutil.rmtree(link, ignore_errors=True)

        proc = subprocess.run(
            ["cmd", "/c", "mklink", "/J", link, src_dir],
            capture_output=True, text=True, encoding="utf-8", errors="ignore",
            timeout=30,
        )
        if proc.returncode == 0 or os.path.isdir(link):
            return link
    except Exception:
        pass
    return src_dir


def _load_engine(dialect: str):
    if dialect in ("", "mandarin"):
        dialect = "yue"  # 同一 SenseVoice 引擎，推理时明确指定普通话。
    if dialect in _engines:
        return _engines[dialect]

    with _engine_lock:
        if dialect in _engines:
            return _engines[dialect]

        if dialect == "hakka":
            try:
                ct2_root = settings.LOCAL_HAKKA_CT2_ROOT
                if os.path.isfile(os.path.join(ct2_root, "model.bin")):
                    try:
                        _engines[dialect] = _HakkaCPUModel(ct2_root)
                        return _engines[dialect]
                    except ImportError:
                        _logger.warning("未安装 faster-whisper，使用原本地客家话模型")
                model_dir = _hakka_root()
                if not os.path.isfile(os.path.join(model_dir, "config.json")):
                    return None
                from transformers import pipeline
                _engines[dialect] = pipeline(
                    "automatic-speech-recognition", model=_make_ascii_link(model_dir),
                    device=-1, model_kwargs={"attn_implementation": "eager", "local_files_only": True},
                )
                return _engines[dialect]
            except Exception as exc:
                _logger.warning("客家话专用模型加载失败: %s", exc)
                return None

        try:
            from funasr import AutoModel
        except ImportError:
            _engines[dialect] = None
            return None

        model_dir = None
        for candidate in _MODEL_DIRS.get(dialect, []):
            if os.path.isdir(candidate):
                model_dir = candidate
                break
        if model_dir is None:
            _engines[dialect] = None
            return None

        load_path = _make_ascii_link(model_dir)
        try:
            _engines[dialect] = AutoModel(model=load_path, disable_update=True)
        except Exception:
            _engines[dialect] = None
        return _engines[dialect]


def _guess_suffix(audio_bytes: bytes) -> str:
    """按魔数推断音频容器格式。

    小程序录音默认输出 mp3（不是 wav）。FunASR 会依据文件后缀选择解码器，
    把 mp3 数据写进 .wav 文件会导致解码失败并静默返回空串，故必须按真实格式命名。
    """
    if len(audio_bytes) >= 12 and audio_bytes[:4] == b"RIFF":
        return ".wav"
    if audio_bytes[:3] == b"ID3" or (len(audio_bytes) > 1 and audio_bytes[0] == 0xFF and (audio_bytes[1] & 0xE0) == 0xE0):
        return ".mp3"
    if audio_bytes[:4] == b"fLaC":
        return ".flac"
    if audio_bytes[:4] == b"OggS":
        return ".ogg"
    if audio_bytes[:4] == b"\x1a\x45\xdf\xa3":
        return ".webm"
    if len(audio_bytes) >= 12 and audio_bytes[4:8] == b"ftyp":
        return ".m4a"
    return ".wav"


def _clean_text(text: str) -> str:
    """清理 SenseVoice 输出中的控制标记。

    模型输出形如 `<|yue|><|NEUTRAL|><|Speech|><|woitn|>实际文本`，
    这些标记是给后处理用的控制符，必须去掉才能直接展示给用户。
    """
    if not text:
        return ""
    import re

    cleaned = re.sub(r"<\|[^|]*\|>", "", text)
    cleaned = cleaned.replace("<|", "").replace("|>", "")
    return cleaned.strip()


class LocalASRProvider:
    """本地方言语音识别提供者。"""

    def recognize(self, audio_bytes: bytes, dialect: str = "yue") -> str:
        if not audio_bytes:
            return ""

        suffix = _guess_suffix(audio_bytes)
        if suffix == ".wav" and audio_bytes[:4] != b"RIFF":
            _logger.warning("音频格式无效，未加载识别模型")
            return ""

        # 时长边界：拒掉过长音频，避免「压缩字节达标、解码后体量巨大」拖垮资源（B6-3）。
        max_dur = float(getattr(settings, "LOCAL_ASR_MAX_DURATION_SEC", 120.0))
        dur = _probe_duration(audio_bytes, suffix)
        if dur is not None and dur > max_dur:
            _logger.warning("音频时长 %.1fs 超过上限 %.1fs，已拒绝识别", dur, max_dur)
            return ""

        engine = _load_engine(dialect)
        if engine is None:
            # 模型/依赖缺失属于服务级故障，抛异常由上层区分（B6-10）。
            raise ASRServiceError("本地 ASR 模型不可用（缺 funasr 或模型目录）")

        import tempfile

        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
                tmp.write(audio_bytes)
                tmp_path = tmp.name

            deadline = float(getattr(settings, "LOCAL_ASR_MAX_INFERENCE_SEC", 120.0))
            return _infer_with_deadline(engine, tmp_path, dialect, deadline)
        except ASRServiceError:
            raise
        except Exception as exc:  # 推理/解码异常属于服务级故障（B6-10）
            _logger.warning("本地 ASR 识别失败(%s): %s", suffix, exc)
            raise ASRServiceError(f"本地 ASR 识别失败: {exc}") from exc
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

    def is_available(self, dialect: str = "yue") -> bool:
        return _load_engine(dialect) is not None


def _probe_duration(audio_bytes: bytes, suffix: str) -> Optional[float]:
    """尽力探测音频时长（秒）。探测失败返回 None，交由上传大小上限兜底。

    先用标准库 wave 处理 WAV；再尝试 soundfile（若已安装）覆盖 mp3/webm/ogg/m4a/flac 等。
    """
    try:
        if suffix == ".wav":
            import io
            import wave

            with wave.open(io.BytesIO(audio_bytes), "rb") as w:
                frames = w.getnframes()
                sr = w.getframerate()
                if sr and frames:
                    return frames / float(sr)
        try:
            import io

            import soundfile as sf

            info = sf.info(io.BytesIO(audio_bytes))
            return float(info.duration)
        except Exception:
            pass
    except Exception:
        pass
    return None


def _infer_with_deadline(engine, tmp_path: str, dialect: str, deadline_sec: float) -> str:
    """在独立线程跑一次推理，超时即判失败并返回空串（B6-4）。

    原生推理（FunASR/SenseVoice）无法从 Python 侧强制中止，这里用守护线程 +
    期限等待来避免请求无限挂起；超时的原生线程会继续在后台跑完，但不再阻塞本次请求。
    """
    holder: dict = {}
    err: dict = {}

    def _run():
        try:
            holder["r"] = _infer(engine, tmp_path, dialect)
        except Exception as exc:  # 异常透传给主线程记录
            err["e"] = exc

    t = threading.Thread(target=_run, name="asr-infer", daemon=True)
    t.start()
    t.join(deadline_sec)
    if t.is_alive():
        _logger.warning("ASR 推理超过 %.0fs 期限，判定超时（原生计算无法强制中止）", deadline_sec)
        raise ASRServiceError("本地 ASR 推理超时")
    if "e" in err:
        raise err["e"]
    return holder.get("r", "")


def _infer(engine, tmp_path: str, dialect: str) -> str:
    """对已落盘的音频文件跑一次推理，返回清洗后的文本。

    recognize（线上）与 _warmup_worker（启动预热）共用本函数：预热必须走和线上
    **完全同一套**参数（hotword / language / use_itn / TypeError 降级），否则
    "预热成功"只能证明权重加载了，证明不了真实请求能跑通——热词分支一旦在
    老版 funasr 上抛 TypeError，问题会留到用户按下语音按钮才暴露。
    """
    if dialect == "hakka":
        result = engine(tmp_path, generate_kwargs={
            "language": "zh", "task": "transcribe", "max_new_tokens": 128,
        })
    else:
        # SenseVoice 热词提示: 新版 funasr 的 generate 支持 hotword 参数
        # (引导解码偏向农业专名)。老版本不支持时捕获 TypeError 后降级重试,
        # 避免热词增强阻断整个识别链路。
        try:
            result = engine.generate(input=tmp_path, batch_size_s=300,
                                     language="yue" if dialect == "yue" else "zh",
                                     use_itn=True, hotword=_hotword_text(dialect), output_dir=None)
        except TypeError:
            result = engine.generate(input=tmp_path, batch_size_s=300,
                                     language="yue" if dialect == "yue" else "zh",
                                     use_itn=True, output_dir=None)
    if not result:
        return ""
    # 归一化返回协议：dict 视为单结果；list 视为多段连续片段，按序拼接（B6-12）。
    # 不再只取第一项，避免长音频被截断丢后续文本。
    if isinstance(result, list):
        items = [item for item in result if isinstance(item, dict)]
    elif isinstance(result, dict):
        items = [result]
    else:
        return ""
    if not items:
        return ""
    text = "".join(_clean_text(item.get("text") or "") for item in items).strip()
    # 低置信度拦截: 任一片段置信度过低即视为不可靠，由上层提示用户重说。
    confs = [item.get("confidence") for item in items
             if isinstance(item.get("confidence"), (int, float))]
    if confs and min(confs) < _ASR_MIN_CONFIDENCE:
        _logger.warning("ASR 最低置信度 %.2f 低于阈值 %.2f, 判定为低置信识别",
                        min(confs), _ASR_MIN_CONFIDENCE)
        return ""
    # 转写后纠错: 农业术语"同音字漂移"修回标准写法（仅本地规则，不引入额外推理）
    return _apply_corrections(text)


# ---------------- 启动预热 ----------------
# _load_engine 是懒加载：粤语 SenseVoice 权重 2.7GB，容器内冷启动实测 141.9s
# （4 线程 CPU）。不预热的话这段耗时全压到用户第一次语音请求上，前端普遍
# 60s 就超时，表现和"语音功能坏掉"完全一样。这里在守护线程里提前把权重读进来，
# 不阻塞服务就绪，也不拖慢 /api/health。
_warmup = {"state": "idle", "dialect": "", "seconds": None, "error": None}
_warmup_lock = threading.Lock()
_warmup_started = False


def warmup_status() -> dict:
    """预热状态：idle / running / ready / unavailable / failed。"""
    return dict(_warmup)


def _probe_audio_bytes(seconds: float = 1.0, sr: int = 16000) -> bytes:
    """生成一段静音 wav，只用于预热时跑通特征提取与解码全链路。"""
    import io
    import wave

    buf = io.BytesIO()
    with wave.open(buf, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(sr)
        f.writeframes(b"\x00\x00" * int(sr * seconds))
    return buf.getvalue()


def _warmup_worker(dialect: str) -> None:
    t0 = time.time()
    try:
        engine = _load_engine(dialect)
        if engine is None:
            _warmup.update({
                "state": "unavailable",
                "seconds": round(time.time() - t0, 1),
                "error": "模型未加载（缺 funasr 或模型目录不存在）",
            })
            _logger.warning("ASR 预热跳过：%s 模型不可用", dialect)
            return

        # 只加载权重不够：fbank 后端(kaldi-native-fbank)或解码器缺失时，加载能过、
        # 推理才炸。这里真跑一次，且复用线上同一条 _infer（含 hotword 与 TypeError
        # 降级分支），让问题在启动日志里暴露，而不是等用户按下语音按钮。
        # 输入是静音 wav，返回空文本属正常，只看是否抛异常。
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
                tmp.write(_probe_audio_bytes())
                tmp_path = tmp.name
            _infer(engine, tmp_path, dialect)
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

        elapsed = time.time() - t0
        _warmup.update({"state": "ready", "seconds": round(elapsed, 1), "error": None})
        _logger.info("ASR 预热完成（%s），耗时 %.1fs", dialect, elapsed)
    except Exception as exc:
        _warmup.update({
            "state": "failed",
            "seconds": round(time.time() - t0, 1),
            "error": str(exc),
        })
        _logger.warning("ASR 预热失败（%s）：%s", dialect, exc)


def warmup_async(dialect: str = "yue") -> bool:
    """后台预热指定方言的 ASR 引擎；重复调用只生效一次。返回是否真正启动。"""
    global _warmup_started
    with _warmup_lock:
        if _warmup_started:
            return False
        _warmup_started = True
        _warmup.update({"state": "running", "dialect": dialect, "seconds": None, "error": None})
    threading.Thread(
        target=_warmup_worker, args=(dialect,), name="asr-warmup", daemon=True
    ).start()
    return True


def asr_status() -> dict:
    """暴露本地 ASR 的真实可用性（供 /api/health 与自检脚本使用）。"""
    try:
        import funasr  # noqa: F401

        funasr_ok = True
    except Exception:
        funasr_ok = False

    try:
        import torchaudio  # noqa: F401

        torchaudio_ok = True
    except Exception:
        torchaudio_ok = False

    root = _asr_root()
    model_dirs = {name: any(os.path.isdir(path) for path in paths) for name, paths in _MODEL_DIRS.items()}
    # 客家话有两条加载路径：transformers(config.json) 或 faster-whisper(ct2 model.bin)。
    # 任一存在即可用，否则健康检查会误报「不可用」而实际走 ct2 引擎能识别。
    model_dirs["hakka"] = (
        os.path.isfile(os.path.join(_hakka_root(), "config.json"))
        or os.path.isfile(os.path.join(settings.LOCAL_HAKKA_CT2_ROOT, "model.bin"))
    )
    return {
        "funasr": funasr_ok,
        "torchaudio": torchaudio_ok,
        "model_root": root,
        "model_root_exists": os.path.isdir(root),
        "models": model_dirs,
        "hakka_model_root": _hakka_root(),
        "hakka_engine": "faster-whisper-int8" if os.path.isfile(os.path.join(settings.LOCAL_HAKKA_CT2_ROOT, "model.bin")) else "transformers",
        "hakka_ct2_root": settings.LOCAL_HAKKA_CT2_ROOT,
        "cpu_threads": settings.LOCAL_ASR_CPU_THREADS,
        "warmup": warmup_status(),
    }
