import os
import json
import httpx
from typing import List, Dict, Any, Optional, AsyncGenerator
from app.services.ai.provider import BaseProvider
from app.config import settings


class ZhipuProvider(BaseProvider):
    def __init__(self, api_key: str = None, api_url: str = None, default_model: str = None):
        self.api_key = api_key or settings.ZHIPU_API_KEY
        self.api_url = api_url or settings.ZHIPU_API_URL
        self.default_model = default_model or settings.ZHIPU_DEFAULT_MODEL

        if not self.api_key:
            raise ValueError("ZHIPU_API_KEY not configured")

        self.client = httpx.AsyncClient(timeout=60.0)

    def _prepare_messages(
        self,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str] = None
    ) -> List[Dict[str, str]]:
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
            "model": model or self.default_model,
            "messages": self._prepare_messages(messages, system_prompt),
            "temperature": temperature,
            "stream": False,
        }
        if max_tokens:
            payload["max_tokens"] = max_tokens

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        response = await self.client.post(self.api_url, json=payload, headers=headers)
        response.raise_for_status()
        data = response.json()

        return data["choices"][0]["message"]["content"]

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
            "model": model or self.default_model,
            "messages": self._prepare_messages(messages, system_prompt),
            "temperature": temperature,
            "stream": True,
        }
        if max_tokens:
            payload["max_tokens"] = max_tokens

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        async with self.client.stream("POST", self.api_url, json=payload, headers=headers) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if line.startswith("data: "):
                    data_str = line[6:]
                    if data_str.strip() == "[DONE]":
                        yield {"type": "done"}
                        break
                    try:
                        data = json.loads(data_str)
                        delta = data["choices"][0]["delta"]
                        content = delta.get("content", "")
                        if content:
                            yield {"type": "message", "content": content, "reasoning_content": ""}
                    except json.JSONDecodeError:
                        continue

    async def close(self):
        await self.client.aclose()


class ZhipuSyncProvider:
    def __init__(self, api_key: str = None, api_url: str = None, default_model: str = None):
        self.api_key = api_key or settings.ZHIPU_API_KEY
        self.api_url = api_url or settings.ZHIPU_API_URL
        self.default_model = default_model or settings.ZHIPU_DEFAULT_MODEL
        self.client = httpx.Client(timeout=60.0)

    def _prepare_messages(self, messages, system_prompt=None):
        prepared = []
        if system_prompt:
            prepared.append({"role": "system", "content": system_prompt})
        prepared.extend(messages)
        return prepared

    def chat(self, messages, system_prompt=None, temperature=0.7, max_tokens=None, model=None):
        payload = {
            "model": model or self.default_model,
            "messages": self._prepare_messages(messages, system_prompt),
            "temperature": temperature,
            "stream": False,
        }
        if max_tokens:
            payload["max_tokens"] = max_tokens

        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        response = self.client.post(self.api_url, json=payload, headers=headers)
        response.raise_for_status()
        data = response.json()
        return data["choices"][0]["message"]["content"]

    def close(self):
        self.client.close()