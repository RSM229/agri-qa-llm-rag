import os
import json
import base64
import httpx
from typing import List, Dict, Any, Optional, AsyncGenerator
from app.services.ai.provider import BaseProvider
from app.config import settings


_TTS_MAX_BYTES = 20 * 1024 * 1024  # 20MB：异常大响应直接拒绝


def _validate_tts_audio(content: bytes, content_type: str = "") -> bytes:
    """校验云端 TTS 响应确为音频，拒绝空/超大/JSON-HTML 错误体（B6-14）。"""
    if not content:
        raise ValueError("TTS 上游返回空音频")
    if len(content) > _TTS_MAX_BYTES:
        raise ValueError("TTS 上游返回音频过大")
    ct = (content_type or "").lower()
    if content[:4] == b"RIFF":
        return content
    if ct.startswith("audio/"):
        return content
    # 非 audio 且非 RIFF：很可能是 JSON/HTML 错误体，拒绝当作 WAV 保存。
    raise ValueError("TTS 上游返回非音频内容")


class TongyiProvider(BaseProvider):
    def __init__(
        self,
        api_key: str = None,
        chat_model: str = None,
        vision_model: str = None,
        asr_model: str = None,
        tts_model: str = None
    ):
        self.api_key = api_key or settings.DASHSCOPE_API_KEY
        self.chat_model = chat_model or settings.TONGYI_CHAT_MODEL
        self.vision_model = vision_model or settings.TONGYI_VISION_MODEL
        self.asr_model = asr_model or settings.TONGYI_ASR_MODEL
        self.tts_model = tts_model or settings.TONGYI_TTS_MODEL

        if not self.api_key:
            raise ValueError("DASHSCOPE_API_KEY not configured")

        self.base_url = "https://dashscope.aliyuncs.com/api/v1"
        self.client = httpx.AsyncClient(timeout=120.0)

    def _prepare_messages(
        self,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        prepared = []
        if system_prompt:
            prepared.append({"role": "system", "content": system_prompt})
        prepared.extend(messages)
        return prepared

    async def chat(
        self,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        model: Optional[str] = None,
        **kwargs
    ) -> str:
        payload = {
            "model": model or self.chat_model,
            "input": {"messages": self._prepare_messages(messages, system_prompt)},
            "parameters": {"temperature": temperature},
        }
        if max_tokens:
            payload["parameters"]["max_tokens"] = max_tokens

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "X-DashScope-SSE": "disable",
        }

        response = await self.client.post(f"{self.base_url}/services/aigc/text-generation/generation", json=payload, headers=headers)
        response.raise_for_status()
        data = response.json()

        if data.get("output", {}).get("choices"):
            return data["output"]["choices"][0]["message"]["content"]
        raise Exception(f"Tongyi API error: {data}")

    async def stream_chat(
        self,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        model: Optional[str] = None,
        **kwargs
    ) -> AsyncGenerator[Dict[str, Any], None]:
        payload = {
            "model": model or self.chat_model,
            "input": {"messages": self._prepare_messages(messages, system_prompt)},
            "parameters": {"temperature": temperature, "incremental_output": True},
        }
        if max_tokens:
            payload["parameters"]["max_tokens"] = max_tokens

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "X-DashScope-SSE": "enable",
        }

        async with self.client.stream(
            "POST",
            f"{self.base_url}/services/aigc/text-generation/generation",
            json=payload,
            headers=headers
        ) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if line.startswith("data: "):
                    data_str = line[6:]
                    try:
                        data = json.loads(data_str)
                        if data.get("output", {}).get("choices"):
                            choice = data["output"]["choices"][0]
                            content = choice.get("message", {}).get("content", "")
                            if content:
                                yield {"type": "message", "content": content, "reasoning_content": ""}
                        if data.get("output", {}).get("finish_reason"):
                            yield {"type": "done"}
                            break
                    except json.JSONDecodeError:
                        continue

    async def vision(self, image_base64: str, prompt: str) -> str:
        """Vision analysis using Qwen-VL"""
        messages = [{
            "role": "user",
            "content": [
                {"text": prompt},
                {"image": f"data:image/jpeg;base64,{image_base64}"}
            ]
        }]

        payload = {
            "model": self.vision_model,
            "input": {"messages": messages},
            "parameters": {"temperature": 0.3},
        }

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        response = await self.client.post(
            f"{self.base_url}/services/aigc/multimodal-generation/generation",
            json=payload,
            headers=headers
        )
        response.raise_for_status()
        data = response.json()

        if data.get("output", {}).get("choices"):
            return data["output"]["choices"][0]["message"]["content"][0]["text"]
        raise Exception(f"Tongyi Vision error: {data}")

    async def speech_to_text(self, audio_bytes: bytes) -> str:
        """Speech recognition using Paraformer"""
        # Convert audio to base64
        audio_base64 = base64.b64encode(audio_bytes).decode('utf-8')

        payload = {
            "model": self.asr_model,
            "input": {"file": audio_base64},
            "parameters": {},
        }

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        response = await self.client.post(
            f"{self.base_url}/services/aigc/asr/speech-recognition",
            json=payload,
            headers=headers
        )
        response.raise_for_status()
        data = response.json()

        if data.get("output", {}).get("sentence"):
            return data["output"]["sentence"]["text"]
        return ""

    async def text_to_speech(self, text: str) -> bytes:
        """Text to speech using Sambert"""
        payload = {
            "model": self.tts_model,
            "input": {"text": text},
            "parameters": {"voice": "zhichu", "format": "wav", "sample_rate": 16000},
        }

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        response = await self.client.post(
            f"{self.base_url}/services/aigc/tts/speech-synthesis",
            json=payload,
            headers=headers
        )
        response.raise_for_status()
        data = response.json()

        if data.get("output", {}).get("audio", {}).get("url"):
            audio_url = data["output"]["audio"]["url"]
            audio_response = await self.client.get(audio_url)
            audio_response.raise_for_status()
            return _validate_tts_audio(
                audio_response.content,
                audio_response.headers.get("content-type", ""),
            )
        return b""

    async def close(self):
        await self.client.aclose()


# Sync wrapper
class TongyiSyncProvider:
    def __init__(
        self,
        api_key: str = None,
        chat_model: str = None,
        vision_model: str = None,
        asr_model: str = None,
        tts_model: str = None,
    ):
        self.api_key = api_key or settings.DASHSCOPE_API_KEY
        self.chat_model = chat_model or settings.TONGYI_CHAT_MODEL
        self.vision_model = vision_model or settings.TONGYI_VISION_MODEL
        self.asr_model = asr_model or settings.TONGYI_ASR_MODEL
        self.tts_model = tts_model or settings.TONGYI_TTS_MODEL
        self.base_url = "https://dashscope.aliyuncs.com/api/v1"
        self.client = httpx.Client(timeout=60.0)

    def _prepare_messages(self, messages, system_prompt=None):
        prepared = []
        if system_prompt:
            prepared.append({"role": "system", "content": system_prompt})
        prepared.extend(messages)
        return prepared

    def chat(self, messages, system_prompt=None, temperature=0.7, max_tokens=None, model=None):
        payload = {
            "model": model or self.chat_model,
            "input": {"messages": self._prepare_messages(messages, system_prompt)},
            "parameters": {"temperature": temperature},
        }
        if max_tokens:
            payload["parameters"]["max_tokens"] = max_tokens

        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        response = self.client.post(f"{self.base_url}/services/aigc/text-generation/generation", json=payload, headers=headers)
        response.raise_for_status()
        data = response.json()
        if data.get("output", {}).get("choices"):
            return data["output"]["choices"][0]["message"]["content"]
        raise Exception(f"Tongyi API error: {data}")

    def vision(self, image_base64: str, prompt: str) -> str:
        messages = [{
            "role": "user",
            "content": [
                {"text": prompt},
                {"image": f"data:image/jpeg;base64,{image_base64}"}
            ]
        }]
        payload = {"model": self.vision_model, "input": {"messages": messages}, "parameters": {"temperature": 0.3}}
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        response = self.client.post(f"{self.base_url}/services/aigc/multimodal-generation/generation", json=payload, headers=headers)
        response.raise_for_status()
        data = response.json()
        if data.get("output", {}).get("choices"):
            return data["output"]["choices"][0]["message"]["content"][0]["text"]
        raise Exception(f"Tongyi Vision error: {data}")

    def speech_to_text(self, audio_bytes: bytes) -> str:
        """Speech recognition using Paraformer."""
        payload = {
            "model": self.asr_model,
            "input": {"file": base64.b64encode(audio_bytes).decode("utf-8")},
            "parameters": {},
        }
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        response = self.client.post(
            f"{self.base_url}/services/aigc/asr/speech-recognition",
            json=payload,
            headers=headers,
        )
        response.raise_for_status()
        data = response.json()
        return data.get("output", {}).get("sentence", {}).get("text", "")

    def text_to_speech(self, text: str) -> bytes:
        """Text to speech using Sambert."""
        payload = {
            "model": self.tts_model,
            "input": {"text": text},
            "parameters": {"format": "wav", "sample_rate": 16000},
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Accept": "audio/wav",
        }
        response = self.client.post(
            f"{self.base_url}/services/aigc/text2audio/text2audio",
            json=payload,
            headers=headers,
        )
        response.raise_for_status()
        return _validate_tts_audio(
            response.content, response.headers.get("content-type", "")
        )

    def close(self):
        self.client.close()
