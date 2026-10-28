import json
import logging
import uuid
from typing import Annotated, List, Optional, AsyncGenerator
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, Query
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel
from sqlalchemy.orm import Session
from app.database import get_db
from app.routers.auth import get_current_active_user, require_phone_verified
from app.config import settings
from app.services.storage_service import StorageService
from app.services.ai.manager import (
    cloud_allowed,
    get_provider,
    get_vision_provider,
    get_voice_provider,
    stream_chat,
)
from app.services.ai.diagnosis import assess_diagnosis, generate_diagnosis, split_diagnosis_sections
from app.services.ai.local_image import check_image_quality, confidence_level
from app.services.rag import (
    retrieve,
    retrieve_with_details,
    build_rag_system_prompt,
    build_diagnosis_prompt,
    should_retrieve,
    extract_entities,
)
from app.services.rag.ingest import KnowledgeImporter
from app.services.rag.references import format_references, ReferenceFilter
from app.services.rag.evidence import evidence_reply, check_dose_answer, DOSE_QUESTION
from app.utils import read_upload_capped, sniff_image, to_iso

router = APIRouter(prefix="/api/chat", tags=["chat"])

logger = logging.getLogger(__name__)


class ChatMessage(BaseModel):
    session_id: str
    content: str


class StreamChatRequest(BaseModel):
    session_id: str
    content: str
    text_provider: str = "local"
    model: str = ""
    temperature: float = 0.7
    max_tokens: Optional[int] = None
    use_rag: bool = True


class VisionRequest(BaseModel):
    session_id: str
    image_base64: str
    prompt: str = "请识别图片中的农作物病虫害，并给出防治建议"
    vision_provider: str = "local"


class SynthesizeRequest(BaseModel):
    text: str
    voice_provider: str = "local"


class DiagnosisRequest(BaseModel):
    session_id: str
    crop: str
    symptoms: str
    conditions: str = ""
    medications: str = ""
    images: List[str] = []


class MultiTurnRequest(BaseModel):
    # 当前诊断记录已经包含 session_id；兼容小程序只提交 user_response。
    session_id: str = ""
    user_response: str = ""
    skip: bool = False


def _rag_retrieve(query: str, crop: str = "", pest_disease: str = "") -> tuple:
    """RAG 检索,返回 (system_prompt, docs, citations)。未启用或无结果时返回 (None, [], [])。"""
    if not settings.RAG_ENABLED:
        return None, [], []

    try:
        if not should_retrieve(query):
            return None, [], []

        # 构建过滤条件
        filter_metadata = {}
        if crop:
            filter_metadata["crop"] = crop
        if pest_disease:
            filter_metadata["pest_disease"] = pest_disease

        docs = retrieve_with_details(
            query,
            top_k=settings.RAG_TOP_K,
            initial_k=settings.RAG_INITIAL_K,
            filter_metadata=filter_metadata if filter_metadata else None,
            rerank=settings.RAG_RERANK,
        )
        # 过滤低相关度噪声
        docs = [d for d in docs if d.get("score", 0) >= settings.RAG_MIN_SCORE]
        if not docs:
            return build_rag_system_prompt([]), [], []

        citations = [
            {
                "index": i + 1,
                "id": d.get("id", ""),
                "title": d.get("title") or d.get("source") or f"知识片段{i + 1}",
                "source": d.get("source", ""),
                "source_url": d.get("source_url", ""),
                "source_urls": d.get("source_urls", []),
                "source_year": d.get("source_year", ""),
                "crop": d.get("crop", ""),
                "pest_disease": d.get("pest_disease", ""),
                "score": d.get("score", 0),
                "text": d.get("text", ""),
            }
            for i, d in enumerate(docs)
        ]
        return build_rag_system_prompt(docs), docs, citations
    except Exception as e:
        logger.exception("RAG retrieve failed")
        return None, [], []


@router.post("/search")
def rag_search(
    request: ChatMessage,
    current_user: Annotated[dict, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)] = None,
):
    """RAG 检索诊断接口:返回与问题最相关的知识片段"""
    if not settings.RAG_ENABLED:
        return {"success": True, "enabled": False, "results": []}

    try:
        # 提取实体用于过滤
        entities = extract_entities(request.content)
        filter_metadata = {}
        if len(entities["crops"]) == 1:
            filter_metadata["crop"] = entities["crops"][0]

        docs = retrieve(request.content, top_k=settings.RAG_TOP_K, filter_metadata=filter_metadata if filter_metadata else None)
        results = [
            {"text": d["text"], "source": d["source"], "type": d["type"], "score": d["score"], "metadata": d.get("metadata", {})}
            for d in docs
        ]
        return {"success": True, "enabled": True, "results": results, "entities": entities}
    except Exception as e:
        return {"success": False, "enabled": True, "error": str(e), "results": []}


@router.get("/diagnosis")
def list_my_diagnoses(
    current_user: Annotated[dict, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
    status: Optional[str] = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
):
    """返回当前用户的诊断历史。"""
    storage = StorageService(db)
    diagnoses = storage.get_diagnoses(
        status=status, user_id=current_user["id"], skip=skip, limit=limit
    )
    return [
        {
            "id": d.id, "session_id": d.session_id, "crop": d.crop,
            "symptoms": d.symptoms or [], "images": d.images or [],
            "image_analysis": d.image_analysis or {},
            "candidate_diseases": d.candidate_diseases or [],
            "final_diagnosis": d.final_diagnosis, "confidence": d.confidence,
            "treatment_advice": d.treatment_advice,
            "prevention_advice": d.prevention_advice, "status": d.status,
            "expert_reviewed": d.expert_reviewed, "expert_notes": d.expert_notes,
            "created_at": to_iso(d.created_at), "updated_at": to_iso(d.updated_at),
        }
        for d in diagnoses
    ]


def _history_for_current_turn(messages, current_message):
    # MySQL timestamps may tie within a second; explicitly put this turn last.
    previous = [m for m in messages if m.id != current_message.id]
    ordered = (previous + [current_message])[-settings.CHAT_HISTORY_LIMIT:] if settings.CHAT_HISTORY_LIMIT > 0 else previous + [current_message]
    return [{"role": m.role, "content": m.content} for m in ordered]


@router.post("", response_model=dict)
def send_message(
    message: ChatMessage,
    current_user: Annotated[dict, Depends(require_phone_verified)],
    db: Annotated[Session, Depends(get_db)]
):
    storage = StorageService(db)

    session = storage.get_session(message.session_id)
    if not session or session.user_id != current_user["id"]:
        raise HTTPException(status_code=404, detail="Session not found")

    current_message = storage.add_message(message.session_id, "user", message.content)

    messages = storage.get_messages(message.session_id, limit=settings.CHAT_HISTORY_LIMIT)
    message_history = _history_for_current_turn(messages, current_message)

    # RAG 检索
    rag_prompt, retrieved_docs, citations = _rag_retrieve(message.content)
    guarded_reply = evidence_reply(message.content, retrieved_docs)
    if guarded_reply:
        storage.add_message(message.session_id, "assistant", guarded_reply)
        return {"success": True, "content": guarded_reply, "sources": [], "citations": []}

    # 调用 AI
    try:
        provider = get_provider()
        ai_response = provider.chat(message_history, system_prompt=rag_prompt)
        ai_response = check_dose_answer(message.content, ai_response, retrieved_docs)
        ai_response = format_references(ai_response, citations)
        metadata = {}
        if retrieved_docs:
            metadata["retrieved_sources"] = [d["source"] for d in retrieved_docs]
            metadata["citations"] = citations
        storage.add_message(message.session_id, "assistant", ai_response, metadata=metadata)
        return {
            "success": True,
            "content": ai_response,
            "sources": [d["source"] for d in retrieved_docs] if retrieved_docs else [],
            "citations": citations,
        }
    except Exception as e:
        logger.warning("AI provider failed: %s", e)
        fallback_response = "抱歉，AI服务暂时不可用，请稍后重试。"
        metadata = {}
        if retrieved_docs:
            metadata["retrieved_sources"] = [d["source"] for d in retrieved_docs]
            metadata["citations"] = citations
        storage.add_message(message.session_id, "assistant", fallback_response, metadata=metadata)
        return {
            "success": True,
            "content": fallback_response,
            "sources": [d["source"] for d in retrieved_docs] if retrieved_docs else [],
            "citations": citations,
        }


@router.post("/stream")
async def stream_message(
    request: StreamChatRequest,
    current_user: Annotated[dict, Depends(require_phone_verified)],
    db: Annotated[Session, Depends(get_db)]
):
    storage = StorageService(db)

    session = storage.get_session(request.session_id)
    if not session or session.user_id != current_user["id"]:
        raise HTTPException(status_code=404, detail="Session not found")

    current_message = storage.add_message(request.session_id, "user", request.content)

    messages = storage.get_messages(request.session_id, limit=settings.CHAT_HISTORY_LIMIT)
    message_history = _history_for_current_turn(messages, current_message)

    # RAG 检索
    rag_prompt, retrieved_docs, citations = None, [], []
    if request.use_rag:
        rag_prompt, retrieved_docs, citations = _rag_retrieve(request.content)
    guarded_reply = evidence_reply(request.content, retrieved_docs)
    hold_dose_answer = bool(DOSE_QUESTION.search(request.content))

    message_id = str(uuid.uuid4())
    full_content = ""
    full_reasoning = ""

    async def event_generator():
        nonlocal full_content, full_reasoning
        if guarded_reply:
            storage.add_message(request.session_id, "assistant", guarded_reply)
            yield f"data: {json.dumps({'type': 'message', 'content': guarded_reply, 'reasoning_content': ''}, ensure_ascii=False)}\n\n"
            yield f"data: {json.dumps({'type': 'done', 'message_id': message_id})}\n\n"
            return
        reference_filter = ReferenceFilter() if citations else None
        try:
            # 发送检索到的来源信息(含可追溯引用)
            if retrieved_docs:
                yield f"data: {json.dumps({'type': 'sources', 'sources': [d['source'] for d in retrieved_docs], 'citations': citations}, ensure_ascii=False)}\n\n"

            async for chunk in stream_chat(
                message_history,
                text_provider=request.text_provider,
                model=request.model or None,
                system_prompt=rag_prompt,
                temperature=request.temperature,
                max_tokens=request.max_tokens,
            ):
                if chunk.get("type") == "done":
                    if reference_filter:
                        # 来源由前端「查看知识依据」结构化展示，正文不再追加脚注，避免两处重复
                        tail = reference_filter.finish()
                        full_content += tail
                        if not hold_dose_answer:
                            yield f"data: {json.dumps({'type': 'message', 'content': tail, 'reasoning_content': ''}, ensure_ascii=False)}\n\n"
                    if hold_dose_answer:
                        full_content = check_dose_answer(request.content, full_content, retrieved_docs)
                        yield f"data: {json.dumps({'type': 'message', 'content': full_content, 'reasoning_content': ''}, ensure_ascii=False)}\n\n"
                    meta = {}
                    if retrieved_docs:
                        meta["retrieved_sources"] = [d["source"] for d in retrieved_docs]
                        meta["citations"] = citations
                    storage.add_message(
                        request.session_id,
                        "assistant",
                        full_content,
                        reasoning_content=full_reasoning,
                        metadata=meta
                    )
                    yield f"data: {json.dumps({'type': 'done', 'message_id': message_id}, ensure_ascii=False)}\n\n"
                    break

                content = chunk.get("content", "")
                if reference_filter:
                    content = reference_filter.feed(content)
                reasoning = chunk.get("reasoning_content", "")
                full_content += content
                full_reasoning += reasoning

                if not hold_dose_answer:
                    yield f"data: {json.dumps({'type': 'message', 'content': content, 'reasoning_content': reasoning})}\n\n"

        except Exception as e:
            error_content = f"对话错误: {str(e)}"
            storage.add_message(request.session_id, "assistant", error_content)
            yield f"data: {json.dumps({'type': 'message', 'content': error_content, 'reasoning_content': ''})}\n\n"
            yield f"data: {json.dumps({'type': 'done', 'message_id': message_id})}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/vision")
def vision_analysis(
    request: VisionRequest,
    current_user: Annotated[dict, Depends(require_phone_verified)],
    db: Annotated[Session, Depends(get_db)],
    image_url: str | None = None,
):
    storage = StorageService(db)

    session = storage.get_session(request.session_id)
    if not session or session.user_id != current_user["id"]:
        raise HTTPException(status_code=404, detail="Session not found")

    # 保存用户消息（包含图片）。/vision/upload 会附带 image_url（持久化文件路径），
    # 历史回看时前端优先用 URL 展示；纯 base64 调用则回退到内嵌 images 字段。
    meta = {}
    if image_url:
        meta["image_url"] = image_url
    storage.add_message(
        request.session_id,
        "user",
        request.prompt,
        message_type="image",
        images=[request.image_base64],
        metadata=meta,
    )

    # 1) 图片质量检测
    quality = check_image_quality(request.image_base64)

    result = ""
    image_analysis = {}
    crop = ""
    disease = ""
    confidence = 0.0

    # 2) 云端视觉模型（仅当显式允许云端 API 时才走；纯本地模式下跳过）
    if cloud_allowed() and settings.DASHSCOPE_API_KEY:
        try:
            provider = get_vision_provider(request.vision_provider)
            result = provider.vision(request.image_base64, request.prompt)
            image_analysis = {"provider": request.vision_provider, "result": result}
        except Exception as e:
            logger.warning("云端视觉模型调用失败，回退本地模型: %s", e)

    # 3) 回退到本地深度集成模型 (YOLO 检测 + MobileNetV3 分类)
    if not result:
        try:
            from app.services.ai.image_diagnosis import (
                diagnose_image_integrated,
                summarize_integrated,
            )
            diagnosis = diagnose_image_integrated(request.image_base64)
            if diagnosis.get("success"):
                crop = diagnosis.get("crop", "")
                disease = diagnosis.get("disease", "")
                confidence = float(diagnosis.get("confidence", 0) or 0)
                image_analysis = {
                    "provider": "local_yolo_mobilenetv3",
                    "diagnosis_type": diagnosis.get("diagnosis_type", "global"),
                    "region_source": diagnosis.get("region_source"),
                    "crop": crop,
                    "disease": disease,
                    "confidence": confidence,
                    "confidence_level": confidence_level(confidence),
                    "top_k": diagnosis.get("top_k", []),
                    "yolo": diagnosis.get("yolo", {}),
                    # attention 只透传前端要展示的字段，热力图 base64 单独走 overlay_image，避免重复传输
                    "attention": {
                        "available": diagnosis.get("attention", {}).get("available", False),
                        "count": diagnosis.get("attention", {}).get("count", 0),
                        "heatmap_peak": diagnosis.get("attention", {}).get("heatmap_peak", 0.0),
                    },
                    "overlay_image": diagnosis.get("overlay_image", ""),
                    "regions": diagnosis.get("regions", []),
                }
                prompt_text = (
                    f"用户上传了一张作物图片。本地深度集成视觉模型(YOLO检测+MobileNetV3分类)识别结果："
                    f"{summarize_integrated(diagnosis)}。"
                    "请结合农业知识库，给出初步判断、主要依据、防治建议与预防措施，"
                    "并说明该结果仅为辅助参考。控制在 300 字以内。"
                )
                # 说明文本同样由本地模型生成（此前硬编码走 DeepSeek，本地模式下必须换掉）
                try:
                    result = get_provider().chat([{"role": "user", "content": prompt_text}])
                except Exception as e:
                    logger.warning("本地视觉说明文本生成失败，回退通用话术: %s", e)
                    result = ""
        except Exception as e:
            logger.warning("本地图像分类（YOLO+MobileNetV3）失败，回退通用话术: %s", e)

    # 4) 图像 + RAG 知识库融合
    citations = []
    if disease or crop:
        _, _, citations = _rag_retrieve(f"{crop} {disease} 症状 防治", crop=crop)

    # 5) 兜底
    if not result:
        try:
            ds = get_provider()
            context_hint = ""
            if citations:
                context_hint = "\n可参考知识：\n" + "\n".join(
                    f"[{c['index']}] {c['text'][:200]}" for c in citations
                )
            fallback_messages = [
                {"role": "user", "content": f"用户上传了一张图片并询问：{request.prompt}。请作为 AI赋农（农业病虫害问答与辅助诊断助手），给出专业的回复，告诉用户你目前无法直接查看图片，请详细描述图片中的作物、叶片、果实等情况，以便给出更准确的辅助判断和建议。{context_hint}"}
            ]
            result = ds.chat(fallback_messages)
        except Exception as e:
            logger.warning("图像问答兜底回复生成失败: %s", e)
            if image_analysis.get("disease"):
                result = (
                    f"初步判断：{image_analysis.get('crop','')}{image_analysis.get('disease','')}\n"
                    f"可信度：{confidence_level(confidence)}（{confidence:.0%}）\n\n"
                    "该结果仅作为农业生产辅助参考，建议结合实际田间症状进一步确认。"
                )
            else:
                result = (
                    "我已收到您发送的图片。由于图片识别服务暂未配置，无法直接分析图片内容。"
                    "请您描述一下图片中的作物、叶片或果实情况，我会为您提供病虫害诊断和防治建议。"
                )

    metadata = {
        "image_analysis": image_analysis,
        "quality": quality,
        "citations": citations,
        "confidence": confidence,
        "confidence_level": confidence_level(confidence) if confidence else "",
    }
    if citations:
        metadata["retrieved_sources"] = [c["source"] for c in citations]

    if not quality.get("passed"):
        result = f"⚠️ 图片质量提示：{quality.get('message')}\n\n{result}"

    storage.add_message(
        request.session_id,
        "assistant",
        result,
        metadata=metadata,
    )

    return {
        "success": True,
        "content": result,
        "image_analysis": image_analysis,
        "quality": quality,
        "citations": citations,
        "confidence": confidence,
        "confidence_level": confidence_level(confidence) if confidence else "",
    }


@router.post("/vision/upload")
async def vision_upload(
    session_id: str = Form(...),
    prompt: str = Form("请识别图片中的农作物病虫害，并给出防治建议"),
    vision_provider: str = Form("tongyi"),
    file: UploadFile = File(...),
    current_user: Annotated[dict, Depends(require_phone_verified)] = None,
    db: Annotated[Session, Depends(get_db)] = None
):
    """上传图片文件进行分析"""
    import base64

    storage = StorageService(db)
    session = storage.get_session(session_id)
    if not session or session.user_id != current_user["id"]:
        raise HTTPException(status_code=404, detail="Session not found")

    # 分块读取并校验大小（先限流再校验，避免超大文件先把内存占满）
    image_bytes = await read_upload_capped(file, settings.MAX_FILE_SIZE, "图片")
    allowed_types = {"image/jpeg", "image/png", "image/webp", "image/gif"}
    if file.content_type and file.content_type not in allowed_types:
        raise HTTPException(status_code=415, detail="仅支持 JPG、PNG、WEBP 或 GIF 图片")
    if not image_bytes:
        raise HTTPException(status_code=400, detail="图片内容为空")
    # 声明类型可伪造，按文件头复核；扩展名以服务端判定为准
    hit = sniff_image(image_bytes)
    if hit is None:
        raise HTTPException(status_code=415, detail="图片内容不是有效的 JPG/PNG/WEBP/GIF")
    image_base64 = base64.b64encode(image_bytes).decode('utf-8')

    # 保存原始图片，保证诊断历史和案例中的图片链接可复用
    import os
    file_ext = hit[0]
    filename = f"{uuid.uuid4()}{file_ext}"
    os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
    saved_path = os.path.join(settings.UPLOAD_DIR, filename)
    with open(saved_path, "wb") as output:
        output.write(image_bytes)

    storage.create_file_meta(
        user_id=current_user["id"],
        session_id=session_id,
        filename=filename,
        original_name=file.filename,
        file_type=file.content_type,
        file_size=str(len(image_bytes)),
        file_path=saved_path
    )

    # 调用视觉分析（由 vision_analysis 统一写入用户图片消息，避免重复）
    file_url = f"/api/files/{filename}"
    request = VisionRequest(
        session_id=session_id,
        image_base64=image_base64,
        prompt=prompt,
        vision_provider=vision_provider
    )
    result = vision_analysis(request, current_user, db, image_url=file_url)
    result["file_url"] = file_url
    return result


@router.post("/audio/transcribe")
async def transcribe_audio(
    session_id: str = Form(""),
    voice_provider: str = Form("local"),
    dialect: str = Form(""),
    file: UploadFile = File(...),
    current_user: Annotated[dict, Depends(require_phone_verified)] = None,
    db: Annotated[Session, Depends(get_db)] = None
):
    storage = StorageService(db)

    if session_id:
        session = storage.get_session(session_id)
        if not session or session.user_id != current_user["id"]:
            raise HTTPException(status_code=404, detail="Session not found")

    # 分块读取并限流：一次性 read() 后再判大小，等于先把整段录音读进内存
    try:
        audio_bytes = await read_upload_capped(file, settings.MAX_FILE_SIZE, "音频")
    except HTTPException as exc:
        if exc.status_code == 413:
            raise HTTPException(status_code=413, detail="音频文件过大，请缩短录音。") from exc
        raise
    if not audio_bytes:
        raise HTTPException(status_code=400, detail="音频内容为空，请重新录音。")
    if dialect not in ("", "mandarin", "yue", "hakka"):
        raise HTTPException(status_code=400, detail="不支持该语音语言。")
    text = ""

    # 方言识别
    if dialect in ("yue", "hakka") and audio_bytes:
        try:
            from app.services.ai.local_asr import LocalASRProvider
            local_asr = LocalASRProvider()
            text = await run_in_threadpool(local_asr.recognize, audio_bytes, dialect=dialect)
        except Exception as e:
            logger.warning("本地方言 ASR(%s) 识别失败: %s", dialect, e, exc_info=True)

    # 通用语音识别：纯本地模式下不调用云端，只用本地模型（非方言音频也走同一套）
    if not text and cloud_allowed() and settings.DASHSCOPE_API_KEY:
        try:
            provider = get_voice_provider(voice_provider)
            text = await provider.speech_to_text(audio_bytes)
        except Exception as e:
            logger.warning("云端语音识别失败: %s", e, exc_info=True)

    if not text and audio_bytes and dialect not in ("yue", "hakka"):
        # 允许非方言场景也走本地 ASR（默认按粤语模型，本地方言模型亦可识别普通话）
        try:
            from app.services.ai.local_asr import LocalASRProvider
            text = await run_in_threadpool(LocalASRProvider().recognize, audio_bytes, dialect="mandarin")
        except Exception as e:
            logger.warning("本地通用 ASR 识别失败: %s", e, exc_info=True)

    if not text:
        raise HTTPException(status_code=422, detail="本地语音识别未能识别出内容，请使用文字输入或换一段更清晰的录音。")

    if session_id:
        storage.add_message(session_id, "user", text, message_type="audio")

    return {"success": True, "text": text}


@router.post("/audio/synthesize")
def synthesize_audio(
    request: SynthesizeRequest,
    current_user: Annotated[dict, Depends(require_phone_verified)],
    db: Annotated[Session, Depends(get_db)]
):
    audio_bytes = None

    # 纯本地模式：本地 TTS 引擎（容器 espeak-ng / Windows SAPI）
    if not cloud_allowed():
        try:
            from app.services.ai.local_tts import synthesize

            audio_bytes = synthesize(request.text)
        except Exception as exc:
            logger.warning("Local TTS failed: %s", exc)
            return {"success": False, "error": f"本地语音合成失败：{exc}"}
    else:
        # 显式开启云端时才使用云端 TTS
        try:
            provider = get_voice_provider(request.voice_provider)
            audio_bytes = provider.text_to_speech(request.text)
        except Exception as exc:
            logger.warning("TTS provider unavailable: %s", exc)

        if not audio_bytes:
            try:
                from app.services.ai.local_tts import synthesize

                audio_bytes = synthesize(request.text)
            except Exception as exc:
                logger.warning("Local TTS fallback failed: %s", exc)

    if not audio_bytes:
        return {"success": False, "error": "语音合成不可用：请检查本地 TTS 引擎（espeak-ng / SAPI）"}

    import os
    os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
    filename = f"tts_{uuid.uuid4()}.wav"
    filepath = os.path.join(settings.UPLOAD_DIR, filename)

    with open(filepath, "wb") as f:
        f.write(audio_bytes)

    return {"success": True, "url": f"/api/files/{filename}"}


@router.post("/diagnosis")
def start_diagnosis(
    request: DiagnosisRequest,
    current_user: Annotated[dict, Depends(require_phone_verified)],
    db: Annotated[Session, Depends(get_db)]
):
    """开始病虫害诊断流程"""
    storage = StorageService(db)

    session = storage.get_session(request.session_id)
    if not session or session.user_id != current_user["id"]:
        raise HTTPException(status_code=404, detail="Session not found")

    # 创建诊断记录
    diagnosis = storage.create_diagnosis(
        session_id=request.session_id,
        user_id=current_user["id"],
        crop=request.crop,
        symptoms=[request.symptoms],
        images=request.images,
        status="in_progress"
    )

    # 初始 RAG 检索(带重排序与引用)
    query = f"{request.crop} {request.symptoms}"
    rag_prompt, retrieved_docs, citations = _rag_retrieve(query, crop=request.crop)

    # 获取候选病虫害
    candidates = []
    for d in retrieved_docs:
        meta = d.get("metadata", {}) or {}
        name = meta.get("pest_disease") or meta.get("title")
        if name:
            candidates.append({
                "name": name,
                "confidence": round(float(d.get("score", 0)), 4),
                "source": d.get("source", ""),
            })
    # 去重
    seen = set()
    deduped = []
    for c in candidates:
        if c["name"] not in seen:
            seen.add(c["name"])
            deduped.append(c)
    candidates = deduped[:5]

    # 视觉分析结果文本
    image_analysis_text = ""
    if request.images:
        try:
            from app.services.ai.local_image import classify_image, confidence_level
            cls = classify_image(request.images[0])
            if cls.get("success"):
                image_analysis_text = (
                    f"本地视觉模型识别为 {cls.get('crop','')}/{cls.get('disease','')}，"
                    f"置信度 {float(cls.get('confidence', 0)):.0%}({confidence_level(float(cls.get('confidence', 0)))})"
                )
        except Exception as e:
            logger.warning("问诊本地图像分析失败: %s", e, exc_info=True)

    storage.update_diagnosis(
        diagnosis.id,
        candidate_diseases=candidates,
        image_analysis={"summary": image_analysis_text} if image_analysis_text else {},
    )

    # AI 判断信息是否充分
    assessment = assess_diagnosis(
        crop=request.crop,
        symptoms=[request.symptoms],
        conditions=request.conditions,
        medications=request.medications,
        retrieved_docs=retrieved_docs,
        image_analysis=image_analysis_text,
    )

    if not assessment.get("sufficient"):
        questions = assessment.get("questions") or [
            "病害主要出现在植株的哪个部位？（叶片、茎秆、果实、根系）",
            "病斑的颜色、形状、大小是怎样的？"
        ]
        return {
            "success": True,
            "id": diagnosis.id,
            "diagnosis_id": diagnosis.id,
            "status": "need_more_info",
            "candidates": candidates,
            "questions": questions[:2],
            # 供前端画信息充分度进度条：round=已提供的信息条数，max_rounds=追问上限(0=不设限)
            "round": 1,
            "max_rounds": settings.DIAGNOSIS_MAX_ROUNDS,
            "message": "需要更多信息才能准确诊断，请回答以下问题："
        }

    # 生成综合诊断
    diagnosis_result = generate_diagnosis(
        crop=request.crop,
        symptoms=[request.symptoms],
        conditions=request.conditions,
        medications=request.medications,
        retrieved_docs=retrieved_docs,
        image_analysis=image_analysis_text,
        candidate_diseases=candidates,
    )

    confidence = float(assessment.get("confidence") or (candidates[0]["confidence"] if candidates else 0.3))
    if not diagnosis_result:
        if candidates:
            diagnosis_result = (
                f"初步判断：{candidates[0]['name']}\n可信度：{confidence:.0%}\n\n"
                "建议结合田间实际情况进一步确认。"
            )
        else:
            diagnosis_result = "暂时无法确定具体病虫害，请提供更多症状描述或上传图片。"

    # 拆分「诊断结论 / 治疗方案 / 预防建议」，供结果页分段展示（拆不出则整段回退）
    sections = split_diagnosis_sections(diagnosis_result)
    storage.update_diagnosis(
        diagnosis.id,
        final_diagnosis=sections["final_diagnosis"],
        treatment_advice=sections["treatment_advice"],
        prevention_advice=sections["prevention_advice"],
        confidence=confidence,
        status="completed"
    )

    storage.add_message(
        request.session_id,
        "assistant",
        diagnosis_result,
        message_type="diagnosis",
        metadata={
            "diagnosis_id": diagnosis.id,
            "candidates": candidates,
            "citations": citations,
            "retrieved_sources": [d["source"] for d in retrieved_docs],
            "confidence": confidence,
        }
    )

    return {
        "success": True,
        "id": diagnosis.id,
        "diagnosis_id": diagnosis.id,
        "status": "completed",
        "diagnosis": diagnosis_result,
        "final_diagnosis": sections["final_diagnosis"],
        "treatment_advice": sections["treatment_advice"],
        "prevention_advice": sections["prevention_advice"],
        "candidates": candidates,
        "citations": citations,
        "confidence": confidence
    }


@router.post("/diagnosis/{diagnosis_id}/continue")
def continue_diagnosis(
    diagnosis_id: str,
    request: MultiTurnRequest,
    current_user: Annotated[dict, Depends(require_phone_verified)],
    db: Annotated[Session, Depends(get_db)]
):
    """继续多轮问诊"""
    storage = StorageService(db)

    diagnosis = storage.get_diagnosis(diagnosis_id)
    if not diagnosis or diagnosis.user_id != current_user["id"]:
        raise HTTPException(status_code=404, detail="Diagnosis not found")

    # 添加用户补充信息
    symptoms = list(diagnosis.symptoms or [])
    if request.user_response.strip() and not request.skip:
        symptoms.append(request.user_response.strip())
        storage.update_diagnosis(diagnosis_id, symptoms=symptoms)

    # 重新检索
    query = f"{diagnosis.crop} {' '.join(symptoms)}"
    rag_prompt, retrieved_docs, citations = _rag_retrieve(query, crop=diagnosis.crop)

    # 更新候选
    candidates = list(diagnosis.candidate_diseases or [])
    for d in retrieved_docs:
        meta = d.get("metadata", {}) or {}
        name = meta.get("pest_disease") or meta.get("title")
        if name and all(c.get("name") != name for c in candidates):
            candidates.append({
                "name": name,
                "confidence": round(float(d.get("score", 0)), 4),
                "source": d.get("source", ""),
            })

    # 用户选择直接出结果时，无需再调用模型判断是否继续追问。
    assessment = {"confidence": diagnosis.confidence} if request.skip else assess_diagnosis(
        crop=diagnosis.crop,
        symptoms=symptoms,
        retrieved_docs=retrieved_docs,
    )

    max_rounds = settings.DIAGNOSIS_MAX_ROUNDS
    if not request.skip and not assessment.get("sufficient") and (max_rounds == 0 or len(symptoms) < max_rounds):
        storage.update_diagnosis(diagnosis_id, candidate_diseases=candidates)
        return {
            "success": True,
            "id": diagnosis_id,
            "diagnosis_id": diagnosis_id,
            "status": "need_more_info",
            "questions": (assessment.get("questions") or ["请补充更多症状细节。"])[:2],
            "candidates": candidates,
            "round": len(symptoms),
            "max_rounds": settings.DIAGNOSIS_MAX_ROUNDS,
        }

    # 生成最终诊断
    result = generate_diagnosis(
        crop=diagnosis.crop,
        symptoms=symptoms,
        retrieved_docs=retrieved_docs,
        candidate_diseases=candidates,
    )
    confidence = float(assessment.get("confidence") or (candidates[0]["confidence"] if candidates else 0.3))
    if not result:
        if candidates:
            result = f"综合诊断：{candidates[0]['name']}\n可信度：{confidence:.0%}\n\n建议结合田间实际进一步确认。"
        else:
            result = "根据您提供的信息，暂时无法确定具体病虫害。建议咨询当地农技人员。"

    # 拆分「诊断结论 / 治疗方案 / 预防建议」（拆不出则整段回退）
    sections = split_diagnosis_sections(result)
    storage.update_diagnosis(
        diagnosis_id,
        final_diagnosis=sections["final_diagnosis"],
        treatment_advice=sections["treatment_advice"],
        prevention_advice=sections["prevention_advice"],
        confidence=confidence,
        candidate_diseases=candidates,
        status="completed",
    )
    storage.add_message(
        diagnosis.session_id,
        "assistant",
        result,
        message_type="diagnosis",
        metadata={
            "diagnosis_id": diagnosis_id,
            "candidates": candidates,
            "citations": citations,
            "retrieved_sources": [d["source"] for d in retrieved_docs],
            "confidence": confidence,
        },
    )

    return {
        "success": True,
        "id": diagnosis_id,
        "diagnosis_id": diagnosis_id,
        "status": "completed",
        "diagnosis": result,
        "final_diagnosis": sections["final_diagnosis"],
        "treatment_advice": sections["treatment_advice"],
        "prevention_advice": sections["prevention_advice"],
        "candidates": candidates,
        "citations": citations,
        "confidence": confidence,
    }


@router.get("/diagnosis/{diagnosis_id}")
def get_diagnosis(
    diagnosis_id: str,
    current_user: Annotated[dict, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)]
):
    storage = StorageService(db)
    diagnosis = storage.get_diagnosis(diagnosis_id)
    if not diagnosis or diagnosis.user_id != current_user["id"]:
        raise HTTPException(status_code=404, detail="Diagnosis not found")

    return {
        "id": diagnosis.id,
        "session_id": diagnosis.session_id,
        "crop": diagnosis.crop,
        "symptoms": diagnosis.symptoms,
        "images": diagnosis.images,
        "image_analysis": diagnosis.image_analysis,
        "candidate_diseases": diagnosis.candidate_diseases,
        "final_diagnosis": diagnosis.final_diagnosis,
        "confidence": diagnosis.confidence,
        "treatment_advice": diagnosis.treatment_advice,
        "prevention_advice": diagnosis.prevention_advice,
        "status": diagnosis.status,
        "expert_reviewed": diagnosis.expert_reviewed,
        "created_at": to_iso(diagnosis.created_at)
    }
