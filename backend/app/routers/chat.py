import asyncio
import anyio
from contextlib import aclosing, suppress
from app.services import chat_turns
import json
import logging
import re
import uuid
from typing import Annotated, List, Optional, AsyncGenerator
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, Query
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator
from sqlalchemy.orm import Session
from sqlalchemy.exc import SQLAlchemyError
from app.database import get_db, SessionLocal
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
from app.services.rag.references import format_references
from app.services.rag.evidence import evidence_reply, check_dose_answer
from app.services.rag.prompt import visible_documents, build_rag_context
from app.utils import read_upload_capped, sniff_image, to_iso, validate_image_base64, owned_image_base64

router = APIRouter(prefix="/api/chat", tags=["chat"])

logger = logging.getLogger(__name__)
class ChatMessage(BaseModel):
    request_id: Optional[str] = Field(None, pattern=r"^[0-9a-fA-F-]{36}$")
    session_id: str = Field(max_length=128)
    content: str = Field(min_length=1, max_length=6000)


class StreamChatRequest(BaseModel):
    request_id: Optional[str] = Field(None, pattern=r"^[0-9a-fA-F-]{36}$")
    session_id: str = Field(max_length=128)
    content: str = Field(min_length=1, max_length=6000)
    text_provider: str = Field("local", max_length=64)
    model: str = Field("", max_length=128)
    temperature: float = Field(0.7, ge=0, le=2, allow_inf_nan=False)
    max_tokens: Optional[int] = Field(None, ge=1, le=8192)
    use_rag: bool = True


class VisionRequest(BaseModel):
    session_id: str = Field(max_length=128)
    image_base64: str = Field(max_length=14 * 1024 * 1024)
    prompt: str = Field("请识别图片中的农作物病虫害，并给出防治建议", max_length=2000)
    vision_provider: str = Field("local", max_length=64)

    _validate_image = field_validator("image_base64")(validate_image_base64)


class SynthesizeRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    voice_provider: str = Field("local", max_length=64)


class DiagnosisRequest(BaseModel):
    session_id: str = Field(max_length=128)
    crop: str = Field(max_length=100)
    symptoms: str = Field(max_length=6000)
    conditions: str = Field("", max_length=2000)
    medications: str = Field("", max_length=2000)
    images: List[str] = Field(default_factory=list, max_length=5)

    @field_validator("images")
    @classmethod
    def validate_images(cls, values):
        for value in values:
            # 小程序已有上传流程传本站文件链接，不能将其误判为非法base64。
            if not re.fullmatch(r"/api/files/[0-9a-fA-F-]{36}\.(?:jpg|jpeg|png|webp|gif)", value):
                validate_image_base64(value)
        return values

    @model_validator(mode="after")
    def require_symptoms_or_image(self):
        if not self.symptoms.strip() and not self.images:
            raise ValueError("请填写症状或上传图片")
        return self


class MultiTurnRequest(BaseModel):
    # 当前诊断记录已经包含 session_id；兼容小程序只提交 user_response。
    session_id: str = Field("", max_length=128)
    user_response: str = Field("", max_length=6000)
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
        docs = visible_documents([d for d in docs if d.get("score", 0) >= settings.RAG_MIN_SCORE])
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
        raise HTTPException(status_code=503, detail='知识检索暂时不可用，请稍后重试') from e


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
        # Entity extraction is a hint, not an explicit metadata filter from the user.
        # Legacy raw documents can discuss this crop without a structured crop label.
        # Keep explicit filters in the retriever strict, while searching the actual question here.
        docs = retrieve(request.content, top_k=settings.RAG_TOP_K)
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
    sequence = getattr(current_message, 'sequence', None)
    previous = [m for m in messages if m.id != current_message.id
                and (sequence is None or getattr(m, 'sequence', None) is None or m.sequence < sequence)
                and not (m.role == 'assistant' and (getattr(m, 'meta', None) or {}).get('interrupted'))]
    ordered = (previous + [current_message])[-settings.CHAT_HISTORY_LIMIT:] if settings.CHAT_HISTORY_LIMIT > 0 else previous + [current_message]
    return [{"role": m.role, "content": m.content} for m in ordered if m.role in ("user", "assistant")]


def _save_stream_message(*args, **kwargs):
    with SessionLocal() as db:
        try:
            return StorageService(db).add_message(*args, **kwargs).id
        except Exception:
            db.rollback()
            raise


def _allowed_chat_models():
    return {m.strip() for m in settings.CHAT_ALLOWED_MODELS.split(",") if m.strip()} or {
        settings.OLLAMA_DEFAULT_MODEL, settings.OLLAMA_LARGE_MODEL}


@router.post("", response_model=dict)
def send_message(message: ChatMessage,
                 current_user: Annotated[dict, Depends(require_phone_verified)],
                 db: Annotated[Session, Depends(get_db)]):
    if settings.OLLAMA_DEFAULT_MODEL not in _allowed_chat_models():
        raise HTTPException(403, "模型不在允许列表中")
    token, cached = chat_turns.claim(message, current_user)
    if cached:
        return cached
    result = None
    try:
        result = _send_message(message, current_user, db, token)
        return result
    finally:
        chat_turns.finish(message.session_id, token, result)


@router.post("/stream")
async def stream_message(request: StreamChatRequest,
                         current_user: Annotated[dict, Depends(require_phone_verified)],
                         db: Annotated[Session, Depends(get_db)]):
    from app.services.ai.ollama import resolve_model
    from app.services.ai.manager import normalize_text_provider
    request.text_provider = normalize_text_provider(request.text_provider)
    allowed = _allowed_chat_models()
    if request.text_provider in ("local", "ollama"):
        request.model = resolve_model(request.model)
    if request.model and request.model not in allowed:
        raise HTTPException(403, "模型不在允许列表中")
    budget = 8192 if current_user.get("role") == "admin" else settings.CHAT_USER_MAX_TOKENS
    request.max_tokens = min(request.max_tokens or settings.OLLAMA_MAX_TOKENS, budget)
    token, cached = await run_in_threadpool(chat_turns.claim, request, current_user)
    if cached:
        async def replay():
            for event in ({"type": "sources", "sources": cached.get("sources", []), "citations": cached.get("citations", [])},
                          {"type": "message", "content": cached["content"], "reasoning_content": cached.get("reasoning_content", "")},
                          {"type": "done", "message_id": cached["message_id"]}):
                yield "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"
        return StreamingResponse(replay(), media_type="text/event-stream")
    async def events():
        response = await _stream_message(request, current_user, db, token)
        async with aclosing(response.body_iterator):
            async for event in response.body_iterator:
                yield {"type": "event", "event": event}
        yield {"type": "done"}

    async def coordinated():
        result = None
        try:
            async with aclosing(_timed_chunks(events())) as chunks:
                async for chunk in chunks:
                    if chunk["type"] == "heartbeat":
                        yield ": heartbeat\n\n"
                        continue
                    if chunk["type"] == "done":
                        break
                    event = chunk["event"]
                    if event.startswith("data: "):
                        data = json.loads(event[6:])
                        if data.get("type") == "done":
                            result = await run_in_threadpool(chat_turns.saved_result, data["message_id"])
                            await run_in_threadpool(chat_turns.finish, request.session_id, token, result)
                    yield event
        except Exception:
            logger.exception("Chat request failed: %s", token)
            yield "data: " + json.dumps({"type": "error", "content": "回答生成超时或失败，请刷新查看已保存结果", "request_id": request.request_id}, ensure_ascii=False) + "\n\n"
        finally:
            with anyio.CancelScope(shield=True):
                await run_in_threadpool(chat_turns.finish, request.session_id, token, result)
    return StreamingResponse(coordinated(), media_type="text/event-stream", headers={
        "Cache-Control": "no-cache", "X-Accel-Buffering": "no"})



def _send_message(
    message: ChatMessage,
    current_user: Annotated[dict, Depends(require_phone_verified)],
    db: Annotated[Session, Depends(get_db)],
    generation_token: Optional[str] = None,
):
    storage = StorageService(db)

    session = storage.get_session(message.session_id)
    if not session or session.user_id != current_user["id"]:
        raise HTTPException(status_code=404, detail="Session not found")

    current_message = storage.add_message(message.session_id, "user", message.content, generation_token=generation_token)

    messages = storage.get_messages(message.session_id, limit=settings.CHAT_HISTORY_LIMIT,
                                    through_sequence=current_message.sequence)
    message_history = _history_for_current_turn(messages, current_message)
    from app.services.continuous_learning import personal_context
    memory = personal_context(db, current_user['id'])
    if memory:
        message_history.insert(max(0, len(message_history) - 1), {'role': 'user', 'content': memory})
    db.close()  # History is now plain data; release the connection before inference.

    # RAG 检索
    rag_prompt, retrieved_docs, citations = _rag_retrieve(message.content)
    if retrieved_docs:
        message_history.insert(max(0, len(message_history) - 1),
                               {'role': 'user', 'content': build_rag_context(retrieved_docs)})
    guarded_reply = evidence_reply(message.content, retrieved_docs)
    if not guarded_reply and rag_prompt and not retrieved_docs:
        guarded_reply = '知识库中暂无充分依据回答该问题，请补充作物、症状或相关资料。'
    if guarded_reply:
        saved = storage.add_message(message.session_id, "assistant", guarded_reply, generation_token=generation_token)
        return {"success": True, "content": guarded_reply, "sources": [], "citations": [], "message_id": saved.id}

    # Only inference failures become model errors. Persistence has its own boundary.
    failed = False
    try:
        provider = get_provider()
        ai_response = provider.chat(message_history, system_prompt=rag_prompt, max_tokens=min(settings.OLLAMA_MAX_TOKENS, 8192 if current_user.get("role") == "admin" else settings.CHAT_USER_MAX_TOKENS))
        if not ai_response or not ai_response.strip():
            raise RuntimeError("Empty model response")
        ai_response = check_dose_answer(message.content, ai_response, retrieved_docs)
        ai_response = format_references(ai_response, citations)
    except Exception:
        logger.exception("AI provider failed")
        failed = True
        ai_response = "抱歉，AI服务暂时不可用，请稍后重试。"
    metadata = {"interrupted": True} if failed else {}
    if retrieved_docs:
        metadata["retrieved_sources"] = [d["source"] for d in retrieved_docs]
        metadata["citations"] = citations
    try:
        saved = storage.add_message(message.session_id, "assistant", ai_response, metadata=metadata, generation_token=generation_token)
    except SQLAlchemyError:
        db.rollback()
        logger.exception("Saving assistant message failed")
        raise HTTPException(status_code=503, detail="回答保存失败，请稍后重试")
    if failed:
        raise HTTPException(status_code=502, detail=ai_response, headers={"X-Message-ID": saved.id})
    return {
        "success": True, "message_id": saved.id, "content": ai_response,
        "sources": [d["source"] for d in retrieved_docs], "citations": citations,
    }


async def _timed_chunks(source):
    pending = None
    deadline = asyncio.get_running_loop().time() + settings.CHAT_TOTAL_TIMEOUT
    try:
        while True:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                raise TimeoutError("Generation deadline exceeded")
            if pending is None:
                pending = asyncio.create_task(anext(source))
            ready, _ = await asyncio.wait({pending}, timeout=min(10, remaining))
            if not ready:
                yield {"type": "heartbeat"}
                continue
            try:
                chunk = pending.result()
            except StopAsyncIteration:
                raise RuntimeError("Provider ended without completion")
            pending = None
            yield chunk
            if chunk.get("type") == "done":
                return
    finally:
        with anyio.CancelScope(shield=True):
            with anyio.move_on_after(5):
                if pending is not None:
                    pending.cancel()
                    with suppress(asyncio.CancelledError, StopAsyncIteration):
                        await pending
                await source.aclose()


async def _stream_message(
    request: StreamChatRequest,
    current_user: Annotated[dict, Depends(require_phone_verified)],
    db: Annotated[Session, Depends(get_db)],
    generation_token: Optional[str] = None,
):
    storage = StorageService(db)

    def prepare_turn():
        session = storage.get_session(request.session_id)
        if not session or session.user_id != current_user["id"]:
            raise HTTPException(status_code=404, detail="Session not found")
        current_message = storage.add_message(request.session_id, "user", request.content, generation_token=generation_token)
        messages = storage.get_messages(request.session_id, limit=settings.CHAT_HISTORY_LIMIT,
                                        through_sequence=current_message.sequence)
        history = _history_for_current_turn(messages, current_message)
        from app.services.continuous_learning import personal_context
        memory = personal_context(db, current_user['id'])
        if memory:
            history.insert(max(0, len(history) - 1), {'role': 'user', 'content': memory})
        db.close()
        prompt, docs, refs = _rag_retrieve(request.content) if request.use_rag else (None, [], [])
        return history, prompt, docs, refs

    message_history, rag_prompt, retrieved_docs, citations = await run_in_threadpool(prepare_turn)
    if retrieved_docs:
        message_history.insert(max(0, len(message_history) - 1),
                               {'role': 'user', 'content': build_rag_context(retrieved_docs)})
    guarded_reply = evidence_reply(request.content, retrieved_docs)
    if not guarded_reply and rag_prompt and not retrieved_docs:
        guarded_reply = '知识库中暂无充分依据回答该问题，请补充作物、症状或相关资料。'
    # Model output may introduce a dose even when the question did not request one.

    message_id = str(uuid.uuid4())
    full_content = ""
    full_reasoning = ""

    async def event_generator():
        nonlocal full_content, full_reasoning
        completed = False
        try:
            if guarded_reply:
                await run_in_threadpool(_save_stream_message, request.session_id, "assistant", guarded_reply, message_id=message_id, generation_token=generation_token)
                completed = True
                yield f"data: {json.dumps({'type': 'message', 'content': guarded_reply, 'reasoning_content': ''}, ensure_ascii=False)}\n\n"
                yield f"data: {json.dumps({'type': 'done', 'message_id': message_id})}\n\n"
                return
            # 发送检索到的来源信息(含可追溯引用)
            if retrieved_docs:
                yield f"data: {json.dumps({'type': 'sources', 'sources': [d['source'] for d in retrieved_docs], 'citations': citations}, ensure_ascii=False)}\n\n"

            chunks = _timed_chunks(stream_chat(
                message_history,
                text_provider=request.text_provider,
                model=request.model or None,
                system_prompt=rag_prompt,
                temperature=request.temperature,
                max_tokens=request.max_tokens,
            ))
            async with aclosing(chunks):
                async for chunk in chunks:
                    if chunk.get("type") == "heartbeat":
                        yield ": heartbeat\n\n"
                        continue
                    if chunk.get("type") == "error":
                        raise RuntimeError(chunk.get("content") or "模型服务调用失败")
                    if chunk.get("type") == "done":
                        if not full_content.strip():
                            raise RuntimeError("Empty model response")
                        full_content = format_references(
                            check_dose_answer(request.content, full_content, retrieved_docs), citations)
                        full_reasoning = format_references(
                            check_dose_answer(request.content, full_reasoning, retrieved_docs), citations)
                        if not full_content.strip():
                            raise RuntimeError("Empty model response")
                        meta = {}
                        if retrieved_docs:
                            meta["retrieved_sources"] = [d["source"] for d in retrieved_docs]
                            meta["citations"] = citations
                        await run_in_threadpool(
                            _save_stream_message,
                            request.session_id,
                            "assistant",
                            full_content,
                            reasoning_content=full_reasoning,
                            metadata=meta,
                            message_id=message_id,
                            generation_token=generation_token,
                        )
                        completed = True
                        yield f"data: {json.dumps({'type': 'message', 'content': full_content, 'reasoning_content': full_reasoning}, ensure_ascii=False)}\n\n"
                        yield f"data: {json.dumps({'type': 'done', 'message_id': message_id}, ensure_ascii=False)}\n\n"
                        break
                    full_content += chunk.get("content", "")
                    full_reasoning += chunk.get("reasoning_content", "")
        except (asyncio.CancelledError, GeneratorExit):
            if completed:
                raise
            with anyio.CancelScope(shield=True):
                with anyio.move_on_after(5):
                    try:
                        await run_in_threadpool(_save_stream_message, request.session_id, "assistant", format_references(check_dose_answer(request.content, full_content, retrieved_docs), citations) or "回答已中断", metadata={"interrupted": True}, message_id=message_id, generation_token=generation_token)
                    except (SQLAlchemyError, ValueError):
                        logger.exception("Saving cancelled response failed")
            raise
        except SQLAlchemyError:
            logger.exception("Saving streamed response failed")
            yield f"data: {json.dumps({'type': 'error', 'content': '回答保存失败，请稍后重试'}, ensure_ascii=False)}\n\n"
        except Exception as e:
            logger.exception("Chat stream failed: %s", message_id)
            error_content = "回答生成失败，请稍后重试"
            try:
                await run_in_threadpool(_save_stream_message, request.session_id, "assistant", format_references(check_dose_answer(request.content, full_content, retrieved_docs), citations) or error_content, metadata={"interrupted": True}, message_id=message_id, generation_token=generation_token)
            except (SQLAlchemyError, ValueError):
                logger.exception("Saving interrupted stream failed")
            yield f"data: {json.dumps({'type': 'error', 'content': error_content, 'code': 'GENERATION_FAILED', 'message_id': message_id}, ensure_ascii=False)}\n\n"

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

    citations = []
    vision_docs = []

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
                image_confirmation,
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
                confirmation = image_confirmation(diagnosis, quality)
                image_analysis.update(confirmation)
                result = confirmation['message']
                # The closed-set classifier has no validated unknown-plant detector.
                # Keep its candidates for review; do not turn them into a diagnosis
                # or retrieve pesticide guidance before the plant is confirmed.
                crop = disease = ''
                confidence = 0.0
                image_analysis['candidate_crop'] = image_analysis.pop('crop')
                image_analysis['candidate_disease'] = image_analysis.pop('disease')
                image_analysis['candidate_confidence'] = image_analysis.pop('confidence')
                image_analysis['confidence_level'] = ''
                image_analysis['overlay_image'] = ''
                image_analysis['regions'] = []
                image_analysis['top_k'] = []
        except Exception as e:
            logger.warning("本地图像分类（YOLO+MobileNetV3）失败，回退通用话术: %s", e)

    # 4) 图像 + RAG 知识库融合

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

    # 用药数值护栏：图片说明若给出剂量，必须能在检索资料中找到同产品/同数值/同用途依据，
    # 否则统一替换为「依据不足」话术；结构化诊断仍保留在 image_analysis 中，不丢失识别结论。
    result = check_dose_answer(request.prompt, result, vision_docs)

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

    saved = storage.add_message(
        request.session_id,
        "assistant",
        result,
        metadata=metadata,
    )

    return {
        "success": True,
        "content": result,
        "message_id": saved.id,
        "image_analysis": image_analysis,
        "quality": quality,
        "citations": citations,
        "confidence": confidence,
        "confidence_level": confidence_level(confidence) if confidence else "",
    }


@router.post("/vision/upload")
async def vision_upload(
    session_id: str = Form(..., max_length=128),
    prompt: str = Form("请识别图片中的农作物病虫害，并给出防治建议", max_length=2000),
    vision_provider: str = Form("tongyi", max_length=64),
    file: UploadFile = File(...),
    current_user: Annotated[dict, Depends(require_phone_verified)] = None,
    db: Annotated[Session, Depends(get_db)] = None
):
    """上传图片文件进行分析"""
    import base64

    storage = StorageService(db)
    session = await run_in_threadpool(storage.get_session, session_id)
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
    try:
        request = await run_in_threadpool(
            VisionRequest, session_id=session_id, image_base64=image_base64,
            prompt=prompt, vision_provider=vision_provider,
        )
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail="图片无效、像素过多或输入过长") from exc

    file_url = await run_in_threadpool(
        _save_vision_upload, storage, image_bytes, hit[0], file.filename,
        hit[1], session_id, current_user["id"],
    )
    result = await run_in_threadpool(vision_analysis, request, current_user, db, image_url=file_url)
    result["file_url"] = file_url
    return result


def _save_vision_upload(storage, image_bytes, file_ext, original_name, file_type, session_id, user_id):
    # 落盘和元数据写入均在线程池完成，失败时清理文件。
    import os
    filename = f"{uuid.uuid4()}{file_ext}"
    os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
    saved_path = os.path.join(settings.UPLOAD_DIR, filename)
    with open(saved_path, "wb") as output:
        output.write(image_bytes)

    try:
        storage.create_file_meta(
            user_id=user_id, session_id=session_id, filename=filename,
            original_name=original_name, file_type=file_type,
            file_size=str(len(image_bytes)), file_path=saved_path,
        )
    except Exception:
        os.remove(saved_path)
        raise
    return f"/api/files/{filename}"


@router.post("/audio/transcribe")
async def transcribe_audio(
    session_id: str = Form("", max_length=128),
    voice_provider: str = Form("local", max_length=64),
    dialect: str = Form("", max_length=16),
    file: UploadFile = File(...),
    current_user: Annotated[dict, Depends(require_phone_verified)] = None,
    db: Annotated[Session, Depends(get_db)] = None
):
    storage = StorageService(db)

    if session_id:
        session = await run_in_threadpool(storage.get_session, session_id)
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
    from app.services.ai.local_asr import LocalASRProvider, ASRServiceError

    text = ""
    service_error = None

    # 方言识别
    if dialect in ("yue", "hakka") and audio_bytes:
        try:
            local_asr = LocalASRProvider()
            text = await run_in_threadpool(local_asr.recognize, audio_bytes, dialect=dialect)
        except ASRServiceError as e:
            service_error = e
            logger.warning("本地方言 ASR(%s) 服务不可用: %s", dialect, e)
        except Exception as e:
            logger.warning("本地方言 ASR(%s) 识别失败: %s", dialect, e, exc_info=True)

    # 通用语音识别：纯本地模式下不调用云端，只用本地模型（非方言音频也走同一套）
    if not text and cloud_allowed() and settings.DASHSCOPE_API_KEY:
        try:
            provider = get_voice_provider(voice_provider)
            # provider 是同步实例（TongyiSyncProvider 等），await 同步方法会先阻塞
            # 事件循环再抛 TypeError；改为线程池执行，避免阻塞与结果被丢弃。
            text = await run_in_threadpool(provider.speech_to_text, audio_bytes)
        except Exception as e:
            logger.warning("云端语音识别失败: %s", e, exc_info=True)

    if not text and audio_bytes and dialect not in ("yue", "hakka"):
        # 允许非方言场景也走本地 ASR（默认按粤语模型，本地方言模型亦可识别普通话）
        try:
            text = await run_in_threadpool(LocalASRProvider().recognize, audio_bytes, dialect="mandarin")
        except ASRServiceError as e:
            service_error = e
            logger.warning("本地通用 ASR 服务不可用: %s", e)
        except Exception as e:
            logger.warning("本地通用 ASR 识别失败: %s", e, exc_info=True)

    if not text:
        # 服务级故障（模型不可用/推理超时/解码异常）与「没识别出内容」分别响应（B6-10）。
        if service_error is not None:
            raise HTTPException(status_code=503, detail="语音识别服务暂不可用，请稍后重试或改用文字输入。")
        raise HTTPException(status_code=422, detail="语音识别未能识别出内容，请使用文字输入或换一段更清晰的录音。")

    # 转写结果仅作为草稿返回，由前端「确认发送」时落库一次，
    # 避免后端提前落库 + 小程序确认发送造成重复消息（B6-5）。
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
            # 原始异常只进日志，不返回给客户端；用稳定文案 + 错误码（B6-11）。
            logger.warning("Local TTS failed: %s", exc)
            return {"success": False, "error": "本地语音合成暂不可用，请稍后重试", "code": "tts_unavailable"}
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
        return {"success": False, "error": "语音合成暂不可用，请稍后重试", "code": "tts_unavailable"}

    import os
    os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
    filename = f"tts_{uuid.uuid4()}.wav"
    filepath = os.path.join(settings.UPLOAD_DIR, filename)

    with open(filepath, "wb") as f:
        f.write(audio_bytes)

    # 登记文件元数据：使回放接口能按归属鉴权返回（media_access cookie），
    # 并纳入 FileMeta 清理与统计链路，避免产生无法管理的孤儿音频。
    storage = StorageService(db)
    try:
        storage.create_file_meta(
            user_id=current_user["id"],
            session_id=None,
            filename=filename,
            original_name=filename,
            file_type="audio/wav",
            file_size=str(len(audio_bytes)),
            file_path=filepath,
        )
    except Exception:
        # 元数据写入失败则回收已落盘文件，避免留下无法管理的孤儿文件。
        try:
            os.remove(filepath)
        except OSError:
            pass
        raise

    return {"success": True, "url": f"/api/files/{filename}"}


@router.post("/diagnosis")
def start_diagnosis(request: DiagnosisRequest,
    current_user: Annotated[dict, Depends(require_phone_verified)],
    db: Annotated[Session, Depends(get_db)]):
    from app.models.db_models import Diagnosis
    token = str(uuid.uuid4())
    db.info['diagnosis_task_token'] = token
    try:
        response = _start_diagnosis(request, current_user, db)
        db.commit()
        response.update(get_diagnosis(response['id'], current_user, db))
        return response
    except Exception:
        db.rollback()
        raise
    finally:
        diagnosis_id = db.info.pop('initial_diagnosis_id', None)
        db.info.pop('diagnosis_transaction', None)
        db.info.pop('diagnosis_task_token', None)
        if diagnosis_id:
            db.query(Diagnosis).filter(Diagnosis.id == diagnosis_id, Diagnosis.task_token == token).update(
                {Diagnosis.task_token: None, Diagnosis.task_started_at: None}, synchronize_session=False)
            db.commit()
        db.rollback()


def _start_diagnosis(
    request: DiagnosisRequest,
    current_user: Annotated[dict, Depends(require_phone_verified)],
    db: Annotated[Session, Depends(get_db)]
):
    """开始病虫害诊断流程"""
    storage = StorageService(db)

    session = storage.get_session(request.session_id)
    if not session or session.user_id != current_user["id"]:
        raise HTTPException(status_code=404, detail="Session not found")

    resolved_images = [owned_image_base64(value, db, current_user["id"], request.session_id)
                       for value in request.images]
    # 创建诊断记录
    diagnosis = storage.create_diagnosis(
        session_id=request.session_id,
        user_id=current_user["id"],
        crop=request.crop,
        symptoms=[request.symptoms],
        images=request.images,
        conditions=request.conditions, medications=request.medications,
        task_token=db.info["diagnosis_task_token"],
        task_started_at=__import__("datetime").datetime.utcnow(),
        status="in_progress"
    )

    diagnosis_id = diagnosis.id
    db.info["initial_diagnosis_id"] = diagnosis_id
    db.rollback()

    # 初始 RAG 检索(带重排序与引用)
    query = f"{request.crop} {request.symptoms}"
    rag_prompt, retrieved_docs, citations = _rag_retrieve(query, crop=request.crop)

    # 获取候选病虫害
    candidates = []
    for d in retrieved_docs:
        meta = d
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
            from app.services.ai.local_image import classify_image
            from app.services.ai.image_diagnosis import image_confirmation
            summaries = []
            for index, image in enumerate(resolved_images):
                try:
                    cls = classify_image(image)
                    if cls.get('success'):
                        cls = image_confirmation(cls, cls.get('quality') or {})
                except Exception:
                    logger.exception("问诊图片%s分析失败", index + 1)
                    cls = {"success": False, "error": "图片分析失败，不能据此作出判断"}
                summaries.append(f"图片{index + 1}: {json.dumps(cls, ensure_ascii=False)}")
            image_analysis_text = "\n".join(summaries)
        except Exception as e:
            logger.warning("问诊本地图像分析失败: %s", e, exc_info=True)

    # AI 判断信息是否充分
    assessment = assess_diagnosis(
        crop=request.crop,
        symptoms=[request.symptoms],
        conditions=request.conditions,
        medications=request.medications,
        retrieved_docs=retrieved_docs,
        image_analysis=image_analysis_text,
    )

    if assessment.get("sufficient") is not True:
        questions = assessment.get("questions") or [
            "病害主要出现在植株的哪个部位？（叶片、茎秆、果实、根系）",
            "病斑的颜色、形状、大小是怎样的？"
        ]
        db.info['diagnosis_transaction'] = True
        if not storage.update_unreviewed_diagnosis(diagnosis_id,
                candidate_diseases=candidates, image_analysis={"summary": image_analysis_text},
                status="need_more_info", questions=questions[:2], round=1):
            raise HTTPException(status_code=409, detail="诊断任务已变化，请刷新")
        return {
            "success": True,
            "id": diagnosis_id,
            "diagnosis_id": diagnosis_id,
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

    generated = bool(diagnosis_result and diagnosis_result.strip())
    final_status = "completed" if generated else "failed"
    confidence = float(assessment["confidence"]) if assessment.get("confidence") is not None else 0.0
    if not generated:
        if candidates:
            diagnosis_result = (
                f"初步判断：{candidates[0]['name']}\n可信度：{confidence:.0%}\n\n"
                "建议结合田间实际情况进一步确认。"
            )
        else:
            diagnosis_result = "暂时无法确定具体病虫害，请提供更多症状描述或上传图片。"

    # 拆分「诊断结论 / 治疗方案 / 预防建议」，供结果页分段展示（拆不出则整段回退）
    sections = split_diagnosis_sections(diagnosis_result)
    db.info["diagnosis_transaction"] = True
    saved = storage.update_unreviewed_diagnosis(
        diagnosis_id,
        candidate_diseases=candidates, image_analysis={"summary": image_analysis_text}, questions=[],
        final_diagnosis=sections["final_diagnosis"],
        treatment_advice=sections["treatment_advice"],
        prevention_advice=sections["prevention_advice"],
        confidence=confidence,
        status=final_status
    )

    if not saved:
        raise HTTPException(status_code=409, detail="诊断任务已变化，请刷新")
    storage.add_message(
        request.session_id,
        "assistant",
        diagnosis_result,
        message_type="diagnosis",
        metadata={
            "diagnosis_id": diagnosis_id,
            "candidates": candidates,
            "citations": citations,
            "retrieved_sources": [d["source"] for d in retrieved_docs],
            "confidence": confidence,
        }
    )

    return {
        "success": True,
        "id": diagnosis_id,
        "diagnosis_id": diagnosis_id,
        "status": final_status,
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
    from app.models.db_models import Diagnosis
    from sqlalchemy import or_
    from datetime import datetime, timedelta
    token = str(uuid.uuid4())
    now = datetime.utcnow()
    claimed = db.query(Diagnosis).filter(
        Diagnosis.id == diagnosis_id, Diagnosis.user_id == current_user["id"],
        or_(Diagnosis.task_token.is_(None), Diagnosis.task_started_at < now - timedelta(minutes=30)),
    ).update({Diagnosis.task_token: token, Diagnosis.task_started_at: now}, synchronize_session=False)
    db.commit()
    if not claimed:
        exists = db.query(Diagnosis.id).filter(Diagnosis.id == diagnosis_id,
                                              Diagnosis.user_id == current_user["id"]).first()
        db.rollback()
        raise HTTPException(status_code=409 if exists else 404, detail="诊断正在处理中或不存在，请稍后刷新")
    db.info['diagnosis_task_token'] = token
    try:
        response = _continue_diagnosis(diagnosis_id, request, current_user, db)
        db.commit()
        response.update(get_diagnosis(diagnosis_id, current_user, db))
        return response
    except Exception:
        db.rollback()
        raise
    finally:
        db.info.pop('diagnosis_transaction', None)
        db.info.pop('diagnosis_task_token', None)
        try:
            db.query(Diagnosis).filter(Diagnosis.id == diagnosis_id, Diagnosis.task_token == token).update(
                {Diagnosis.task_token: None, Diagnosis.task_started_at: None}, synchronize_session=False)
            db.commit()
        except SQLAlchemyError:
            logger.exception("Releasing diagnosis task failed; lease will expire")
        finally:
            db.rollback()


def _continue_diagnosis(diagnosis_id, request, current_user, db):
    """继续多轮问诊"""
    storage = StorageService(db)

    diagnosis = storage.get_diagnosis(diagnosis_id)
    if not diagnosis or diagnosis.user_id != current_user["id"]:
        raise HTTPException(status_code=404, detail="Diagnosis not found")

    if diagnosis.expert_reviewed or diagnosis.status == "reviewed":
        raise HTTPException(status_code=409, detail="已复核诊断不可继续改写，请新建诊断")

    if diagnosis.status in ("completed", "inconclusive"):
        previous = next((m for m in reversed(storage.get_messages(diagnosis.session_id, limit=50))
                         if (m.meta or {}).get('diagnosis_id') == diagnosis_id), None)
        return {
            'success': True, 'id': diagnosis_id, 'diagnosis_id': diagnosis_id,
            'status': diagnosis.status,
            'diagnosis': previous.content if previous else '\n\n'.join(filter(None, [
                diagnosis.final_diagnosis, diagnosis.treatment_advice, diagnosis.prevention_advice])),
            'final_diagnosis': diagnosis.final_diagnosis,
            'treatment_advice': diagnosis.treatment_advice,
            'prevention_advice': diagnosis.prevention_advice,
            'candidates': diagnosis.candidate_diseases or [],
            'citations': (previous.meta or {}).get('citations', []) if previous else [],
            'confidence': diagnosis.confidence,
        }

    # Copy every needed value, then end the read transaction before retrieval/inference.
    # 真实对象是 ORM 实体（按列取快照）；测试桩是 SimpleNamespace，没有 __table__，退化为属性拷贝。
    from types import SimpleNamespace
    if hasattr(diagnosis, "__table__"):
        diagnosis = SimpleNamespace(**{column.name: getattr(diagnosis, column.name)
                                      for column in diagnosis.__table__.columns})
    else:
        diagnosis = SimpleNamespace(**dict(vars(diagnosis)))
    db.rollback()

    # 添加用户补充信息
    symptoms = list(diagnosis.symptoms or [])
    if request.user_response.strip() and not request.skip:
        symptoms.append(request.user_response.strip())

    # 重新检索
    query = f"{diagnosis.crop} {' '.join(symptoms)}"
    rag_prompt, retrieved_docs, citations = _rag_retrieve(query, crop=diagnosis.crop)

    # 更新候选
    candidates = list(diagnosis.candidate_diseases or [])
    for d in retrieved_docs:
        meta = d
        name = meta.get("pest_disease") or meta.get("title")
        if name and all(c.get("name") != name for c in candidates):
            candidates.append({
                "name": name,
                "confidence": round(float(d.get("score", 0)), 4),
                "source": d.get("source", ""),
            })

    # 用户选择「跳过，直接生成结果」：不再调用评估模型判断是否继续追问，
    # 但应做"尽力而为"的综合诊断（best-effort），而不是永远返回「信息不足」。
    # sufficient 置 True 以触发 generate_diagnosis；置信度沿用既有值，模型会在结论中自述不确定性。
    if request.skip:
        # 跳过时不调用评估模型，原记录可能还没有置信度（首次诊断只判定了「需追问」），
        # 若直接沿用 0，最终结论的可信度会显示为 0%，与结论正文自述的「可信度：中」矛盾。
        # 这里用候选病害中最高的检索置信度兜底，与模型自评保持同一量级。
        skip_confidence = float(diagnosis.confidence or 0.0)
        if not skip_confidence and candidates:
            skip_confidence = max(float(c.get("confidence") or 0.0) for c in candidates)
        assessment = {
            "confidence": skip_confidence,
            "sufficient": True,
            "questions": [],
        }
    else:
        assessment = assess_diagnosis(
            crop=diagnosis.crop,
            symptoms=symptoms,
            conditions=diagnosis.conditions or "", medications=diagnosis.medications or "",
            image_analysis=(diagnosis.image_analysis or {}).get("summary", ""),
            retrieved_docs=retrieved_docs,
        )

    max_rounds = settings.DIAGNOSIS_MAX_ROUNDS
    if not request.skip and assessment.get("sufficient") is not True and (max_rounds == 0 or len(symptoms) < max_rounds):
        db.info['diagnosis_transaction'] = True
        if not storage.update_unreviewed_diagnosis(diagnosis_id, symptoms=symptoms, candidate_diseases=candidates,
                status="need_more_info", round=len(symptoms),
                questions=(assessment.get("questions") or ["请补充更多症状细节。"])[:2]):
            raise HTTPException(status_code=409, detail="诊断已发生变化，请刷新")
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

    # A round limit (or skipped questions) does not establish sufficient evidence.
    sufficient = assessment.get('sufficient') is True
    result = generate_diagnosis(
        crop=diagnosis.crop,
        symptoms=symptoms,
        conditions=diagnosis.conditions or "", medications=diagnosis.medications or "",
        image_analysis=(diagnosis.image_analysis or {}).get("summary", ""),
        retrieved_docs=retrieved_docs,
        candidate_diseases=candidates,
    ) if sufficient else "现有信息不足，暂时无法确定具体病虫害。建议补充清晰图片和关键症状，或咨询当地农技人员进行人工复核。"
    generated = bool(result and result.strip())
    final_status = "completed" if sufficient and generated else ("failed" if sufficient else "inconclusive")
    confidence = float(assessment["confidence"]) if assessment.get("confidence") is not None else 0.0
    if not generated:
        if candidates:
            result = f"综合诊断：{candidates[0]['name']}\n可信度：{confidence:.0%}\n\n建议结合田间实际进一步确认。"
        else:
            result = "根据您提供的信息，暂时无法确定具体病虫害。建议咨询当地农技人员。"

    # 拆分「诊断结论 / 治疗方案 / 预防建议」（拆不出则整段回退）
    sections = split_diagnosis_sections(result)

    # 用药数值护栏：只校验「治疗方案」段，避免误伤诊断结论；
    # 只有当该段确实含无依据剂量被替换时，才重建整段文本。
    guarded_treatment = check_dose_answer(query, sections["treatment_advice"], retrieved_docs)
    if guarded_treatment != sections["treatment_advice"]:
        sections["treatment_advice"] = guarded_treatment
        result = "\n\n".join(x for x in (
            sections["final_diagnosis"], sections["treatment_advice"],
            sections["prevention_advice"]) if x)
    db.info['diagnosis_transaction'] = True
    saved = storage.update_unreviewed_diagnosis(
        diagnosis_id,
        symptoms=symptoms,
        final_diagnosis=sections["final_diagnosis"],
        treatment_advice=sections["treatment_advice"],
        prevention_advice=sections["prevention_advice"],
        confidence=confidence,
        candidate_diseases=candidates,
        status=final_status, questions=[], round=len(symptoms),
    )
    if not saved:
        raise HTTPException(status_code=409, detail="该诊断已由专家复核，请刷新记录")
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
        "status": final_status,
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
        "conditions": diagnosis.conditions, "medications": diagnosis.medications,
        "questions": diagnosis.questions or [], "round": diagnosis.round,
        "max_rounds": settings.DIAGNOSIS_MAX_ROUNDS, "version": diagnosis.version,
        "expert_notes": diagnosis.expert_notes,
        "image_analysis": diagnosis.image_analysis,
        "candidate_diseases": diagnosis.candidate_diseases,
        "final_diagnosis": diagnosis.final_diagnosis,
        "confidence": diagnosis.confidence,
        "treatment_advice": diagnosis.treatment_advice,
        "prevention_advice": diagnosis.prevention_advice,
        "status": diagnosis.status,
        "expert_reviewed": diagnosis.expert_reviewed,
        "created_at": to_iso(diagnosis.created_at),
        "updated_at": to_iso(diagnosis.updated_at),
    }
