"""本地语音合成（TTS），完全离线，不调用任何云端服务。

引擎选择（LOCAL_TTS_ENGINE=auto 时自动判断）：
  * Windows：pyttsx3（SAPI5）→ 落盘 WAV；若 pyttsx3 不可用，退回 PowerShell System.Speech
  * Linux/容器：espeak-ng 命令行（apt 安装），直接写 WAV 文件

返回值为 WAV 字节；失败时抛 RuntimeError，由上层给出可读提示。
"""
from __future__ import annotations

import logging
import os
import platform
import shutil
import subprocess
import tempfile
import threading

from app.config import settings

logger = logging.getLogger(__name__)

_tts_lock = threading.Lock()


def _is_windows() -> bool:
    return os.name == "nt"


def _which_espeak() -> str:
    for name in ("espeak-ng", "espeak"):
        path = shutil.which(name)
        if path:
            return path
    return ""


def available_engines() -> dict:
    engines = {"espeak": bool(_which_espeak()), "pyttsx3": False, "sapi": _is_windows()}
    try:
        import pyttsx3  # noqa: F401

        engines["pyttsx3"] = True
    except Exception:
        pass
    return engines


def _synthesize_espeak(text: str, out_path: str) -> None:
    exe = _which_espeak()
    if not exe:
        raise RuntimeError("容器内未安装 espeak-ng，请在 Dockerfile 中 apt-get install espeak-ng")
    voice = settings.LOCAL_TTS_VOICE or "cmn"  # cmn = 普通话
    cmd = [exe, "-v", voice, "-s", str(settings.LOCAL_TTS_RATE), "-w", out_path]
    proc = subprocess.run(
        cmd,
        input=text.encode("utf-8"),
        capture_output=True,
        timeout=120,
    )
    if proc.returncode != 0 or not os.path.exists(out_path):
        raise RuntimeError(
            "espeak-ng 合成失败: " + proc.stderr.decode("utf-8", "ignore")[:200]
        )


def _synthesize_pyttsx3(text: str, out_path: str) -> None:
    import pyttsx3  # 仅 Windows 环境预期可用
    import threading

    def _run():
        # SAPI 通过 COM 调用，需在当前线程初始化公寓；失败则交由上层报错。
        try:
            import pythoncom

            pythoncom.CoInitialize()
        except Exception:
            pass
        engine = pyttsx3.init()
        if settings.LOCAL_TTS_VOICE:
            engine.setProperty("voice", settings.LOCAL_TTS_VOICE)
        engine.setProperty("rate", settings.LOCAL_TTS_RATE)
        engine.save_to_file(text, out_path)
        engine.runAndWait()

    # runAndWait 无内置超时，放到守护线程并设期限，避免卡死占用合成锁（B6-4）。
    t = threading.Thread(target=_run, name="pyttsx3-tts", daemon=True)
    t.start()
    t.join(float(getattr(settings, "LOCAL_TTS_MAX_INFERENCE_SEC", 120.0)))
    if t.is_alive():
        raise RuntimeError("pyttsx3 合成超过期限，已终止等待")
    if not os.path.exists(out_path):
        raise RuntimeError("pyttsx3 合成未产出音频文件")


def _synthesize_sapi(text: str, out_path: str) -> None:
    """Windows 兜底：直接调用 .NET System.Speech，无需 Python 依赖。"""
    escaped = out_path.replace("\\", "\\\\").replace("'", "''")
    script = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        f"$s.SetOutputToWaveFile('{escaped}'); "
        "$s.Speak([Console]::In.ReadToEnd()); "
        "$s.Dispose()"
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        input=text.encode("utf-8"),
        capture_output=True,
        timeout=120,
    )
    if proc.returncode != 0 or not os.path.exists(out_path):
        raise RuntimeError("SAPI 合成失败: " + proc.stderr.decode("utf-8", "ignore")[:200])


def synthesize(text: str) -> bytes:
    """把文本合成为 WAV 字节。"""
    text = (text or "").strip()
    if not text:
        raise RuntimeError("待合成文本为空")

    engine = (settings.LOCAL_TTS_ENGINE or "auto").lower()
    if engine == "auto":
        if _is_windows():
            engines = available_engines()
            engine = "pyttsx3" if engines["pyttsx3"] else "sapi"
        else:
            engine = "espeak"

    tmp_fd, tmp_path = tempfile.mkstemp(suffix=".wav")
    os.close(tmp_fd)
    try:
        with _tts_lock:
            if engine == "espeak":
                _synthesize_espeak(text, tmp_path)
            elif engine == "pyttsx3":
                _synthesize_pyttsx3(text, tmp_path)
            elif engine == "sapi":
                _synthesize_sapi(text, tmp_path)
            else:
                raise RuntimeError(f"未知的本地 TTS 引擎: {engine}")

        with open(tmp_path, "rb") as f:
            data = f.read()
        if not data:
            raise RuntimeError("本地 TTS 未产出音频数据")
        return data
    finally:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except OSError:
            pass


def engine_status() -> dict:
    return {
        "platform": platform.platform(),
        "configured": settings.LOCAL_TTS_ENGINE,
        "engines": available_engines(),
    }
