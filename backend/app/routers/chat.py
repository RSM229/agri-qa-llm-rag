import json
import os
import uuid
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session
from app.database import get_db
from app.routers.auth import get_current_user
from app.config import settings
from app.services.storage_service import StorageService
from app.services.ai.provider_manager import stream_chat, get_vision_provider, get_voice_provider, get_provider

router = APIRouter(prefix="/api/chat", tags=["chat"])


class ChatMessage(BaseModel):
    session_id: str
    content: str


class StreamChatRequest(BaseModel):
    session_id: str
    content: str
    text_provider: str = "deepseek"
    model: str = ""
    temperature: float = 0.7


class VisionRequest(BaseModel):
    session_id: str
    image_base64: str
    prompt: str = "描述这张图片"
    vision_provider: str = "tongyi"


class SynthesizeRequest(BaseModel):
    text: str
    voice_provider: str = "tongyi"


@router.post("", response_model=dict)
def send_message(message: ChatMessage, current_user: Annotated[dict, Depends(get_current_user)], db: Annotated[Session, Depends(get_db)]):
    storage = StorageService(db)

    session = storage.get_session(message.session_id)
    if not session or session.user_id != current_user["id"]:
        raise HTTPException(status_code=404, detail="Session not found")

    storage.add_message(message.session_id, "user", message.content)

    messages = storage.get_messages(message.session_id, limit=100)
    message_history = [{"role": m.role, "content": m.content} for m in messages]

    from app.services.ai.deepseek import call_deepseek
    try:
        ai_response = call_deepseek(message_history)
        storage.add_message(message.session_id, "assistant", ai_response)
        return {"success": True, "content": ai_response}
    except Exception as e:
        fallback_response = "抱歉，AI服务暂时不可用，请稍后重试。"
        storage.add_message(message.session_id, "assistant", fallback_response)
        return {"success": True, "content": fallback_response}


@router.post("/stream")
async def stream_message(request: StreamChatRequest, current_user: Annotated[dict, Depends(get_current_user)], db: Annotated[Session, Depends(get_db)]):
    storage = StorageService(db)

    session = storage.get_session(request.session_id)
    if not session or session.user_id != current_user["id"]:
        raise HTTPException(status_code=404, detail="Session not found")

    storage.add_message(request.session_id, "user", request.content)

    messages = storage.get_messages(request.session_id, limit=100)
    message_history = [{"role": m.role, "content": m.content} for m in messages]

    message_id = str(uuid.uuid4())
    full_content = ""
    full_reasoning = ""

    def event_generator():
        nonlocal full_content, full_reasoning
        try:
            for chunk in stream_chat(
                message_history,
                text_provider=request.text_provider,
                model=request.model or None,
            ):
                if chunk == "[DONE]":
                    storage.add_message(
                        request.session_id,
                        "assistant",
                        full_content,
                        reasoning_content=full_reasoning,
                    )
                    yield f"data: {json.dumps({'type': 'done', 'message_id': message_id})}\n\n"
                    break
                try:
                    data = json.loads(chunk)
                    content = data.get("content", "")
                    reasoning = data.get("reasoning_content", "")
                    full_content += content
                    full_reasoning += reasoning
                    yield f"data: {json.dumps({'type': 'message', 'content': content, 'reasoning_content': reasoning})}\n\n"
                except json.JSONDecodeError:
                    continue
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
def vision_analysis(request: VisionRequest, current_user: Annotated[dict, Depends(get_current_user)], db: Annotated[Session, Depends(get_db)]):
    storage = StorageService(db)

    session = storage.get_session(request.session_id)
    if not session or session.user_id != current_user["id"]:
        raise HTTPException(status_code=404, detail="Session not found")

    storage.add_message(request.session_id, "user", f"[图片] {request.prompt}")

    result = ""

    if settings.DASHSCOPE_API_KEY:
        provider = get_vision_provider(request.vision_provider)
        result = provider.vision(request.image_base64, request.prompt)

    if not result:
        # Fallback: use text AI to respond with a helpful message about the image
        try:
            from app.services.ai.deepseek import call_deepseek
            fallback_messages = [
                {"role": "user", "content": f"用户上传了一张图片并询问：{request.prompt}。请作为农业病虫害助手，给出专业的回复，告诉用户你目前无法直接查看图片，请详细描述图片中的作物、叶片、果实等情况，以便给出更准确的诊断和建议。"}
            ]
            result = call_deepseek(fallback_messages)
        except Exception:
            result = "我已收到您发送的图片。由于图片识别服务暂未配置，无法直接分析图片内容。请您描述一下图片中的作物、叶片或果实情况，我会为您提供病虫害诊断和防治建议。"

    storage.add_message(request.session_id, "assistant", result)

    return {"success": True, "content": result}


@router.post("/audio/transcribe")
def transcribe_audio(
    current_user: Annotated[dict, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    session_id: str = "",
    voice_provider: str = "tongyi",
    file: UploadFile = File(...),
):
    storage = StorageService(db)

    if session_id:
        session = storage.get_session(session_id)
        if not session or session.user_id != current_user["id"]:
            raise HTTPException(status_code=404, detail="Session not found")

    audio_bytes = file.file.read()
    text = ""

    if settings.DASHSCOPE_API_KEY:
        provider = get_voice_provider(voice_provider)
        text = provider.speech_to_text(audio_bytes)

    if not text:
        text = "语音识别服务暂不可用，请使用文字输入或配置语音识别服务。"

    if session_id:
        storage.add_message(session_id, "user", text)

    return {"success": True, "text": text}


@router.post("/audio/synthesize")
def synthesize_audio(
    request: SynthesizeRequest,
    current_user: Annotated[dict, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    provider = get_voice_provider(request.voice_provider)
    audio_bytes = provider.text_to_speech(request.text)

    if not audio_bytes:
        return {"success": False, "error": "语音合成服务未配置，请在 .env 中设置 DASHSCOPE_API_KEY"}

    os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
    filename = f"tts_{uuid.uuid4()}.wav"
    filepath = os.path.join(settings.UPLOAD_DIR, filename)

    with open(filepath, "wb") as f:
        f.write(audio_bytes)

    return {"success": True, "url": f"/api/files/{filename}"}
