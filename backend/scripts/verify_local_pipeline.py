"""全本地链路自检脚本（在容器内 /app 下运行）。

    docker exec agri-rag-backend python scripts/verify_local_pipeline.py

逐项验证：本地文本模型（Ollama + RAG）、本地图像诊断（YOLO+MobileNetV3）、
本地语音合成（espeak-ng）与本地语音识别（FunASR），并确认云端 provider 未注册。
"""
import asyncio
import base64
import io
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

RESULTS = []


def record(name: str, ok: bool, detail: str = ""):
    RESULTS.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")


def check_config():
    from app.config import settings
    from app.services.ai import manager as mgr

    async_mgr = mgr.get_async_manager()
    providers = sorted(async_mgr.providers.keys())
    record(
        "配置：纯本地模式",
        settings.LOCAL_ONLY and providers == ["local", "ollama"],
        f"LOCAL_ONLY={settings.LOCAL_ONLY} providers={providers}",
    )
    record(
        "配置：云端 API 关闭",
        not mgr.cloud_allowed(),
        f"cloud_allowed={mgr.cloud_allowed()}",
    )


def check_local_llm():
    from app.services.ai.ollama import OllamaProvider

    provider = OllamaProvider()
    models = provider.list_models()
    record("本地模型：Ollama 可达", bool(models), f"models={models}")
    if not models:
        return

    question = "水稻稻飞虱怎么防治？"

    async def run():
        from app.services.ai.manager import stream_chat
        from app.services.rag.prompt import build_rag_system_prompt
        from app.services.rag.retriever import retrieve_with_details

        t0 = time.time()
        docs = retrieve_with_details(question, top_k=5)
        t_retr = time.time() - t0
        prompt = build_rag_system_prompt(docs)

        t1 = time.time()
        buf = []
        async for chunk in stream_chat(
            [{"role": "user", "content": question}],
            text_provider="local",
            model="7b",
            system_prompt=prompt,
            temperature=0.3,
        ):
            if chunk.get("type") == "done":
                break
            buf.append(chunk.get("content", ""))
        answer = "".join(buf)
        return docs, answer, t_retr, time.time() - t1

    docs, answer, t_retr, t_gen = asyncio.run(run())
    record(
        "RAG 检索",
        bool(docs),
        f"{len(docs)} 条来源，耗时 {t_retr:.2f}s，首条={docs[0]['source'] if docs else '-'}",
    )
    record(
        "本地生成（7B，RAG 提示词）",
        len(answer) > 40,
        f"{len(answer)} 字，耗时 {t_gen:.1f}s（{len(answer)/max(t_gen,0.01):.1f} 字/秒）",
    )
    print("---- 回答预览 ----")
    print(answer[:300])
    print("------------------")


def check_image():
    sample = "/app/testdata/diag_sample.jpg"
    if not os.path.exists(sample):
        record("本地图像诊断", False, f"缺少测试图片 {sample}")
        return
    from app.services.ai.image_diagnosis import diagnose_image_integrated

    b64 = base64.b64encode(open(sample, "rb").read()).decode()
    t0 = time.time()
    res = diagnose_image_integrated(b64)
    dt = time.time() - t0
    record(
        "本地图像诊断（YOLO + MobileNetV3）",
        bool(res.get("success")),
        f"作物={res.get('crop')} 病虫害={res.get('disease')} "
        f"置信度={res.get('confidence')} 方式={res.get('diagnosis_type')} 耗时={dt:.2f}s "
        f"（期望类别 辣椒|细菌性斑点病）",
    )


def check_tts():
    try:
        from app.services.ai.local_tts import engine_status, synthesize

        data = synthesize("水稻稻飞虱可用吡虫啉防治，注意轮换用药。")
        record("本地语音合成（espeak-ng/SAPI）", data[:4] == b"RIFF", f"{len(data)} 字节 WAV")
        print("  TTS 引擎状态:", json.dumps(engine_status(), ensure_ascii=False))
    except Exception as exc:
        record("本地语音合成（espeak-ng/SAPI）", False, f"{exc}")


def check_asr():
    sample = "/app/testdata/asr_sample.wav"
    if not os.path.exists(sample):
        record("本地语音识别（FunASR）", False, f"缺少测试音频 {sample}")
        return
    try:
        from app.services.ai.local_asr import LocalASRProvider, asr_status

        print("  ASR 状态:", json.dumps(asr_status(), ensure_ascii=False))
        t0 = time.time()
        text = LocalASRProvider().recognize(open(sample, "rb").read(), dialect="hakka")
        dt = time.time() - t0
        record("本地语音识别（FunASR）", bool(text), f"识别结果={text!r} 耗时={dt:.1f}s")
    except Exception as exc:
        record("本地语音识别（FunASR）", False, f"{exc}")


def check_http():
    try:
        import httpx

        r = httpx.get("http://127.0.0.1:8000/api/health", timeout=20)
        data = r.json()
        local = data.get("local", {})
        record(
            "HTTP /api/health",
            r.status_code == 200 and data.get("local_only") is True,
            f"local_only={data.get('local_only')} cloud={data.get('cloud_api_allowed')} "
            f"ollama={local.get('ollama_available')} models={local.get('models')}",
        )
    except Exception as exc:
        record("HTTP /api/health", False, f"{exc}")


if __name__ == "__main__":
    print("=" * 72)
    print("全本地链路自检")
    print("=" * 72)
    check_config()
    check_local_llm()
    check_image()
    check_tts()
    check_asr()
    check_http()

    print("=" * 72)
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print(f"结果：{passed}/{len(RESULTS)} 通过")
    for name, ok, detail in RESULTS:
        if not ok:
            print(f"  ! {name}: {detail}")
