import os
import json
import httpx
from typing import List, Dict, Any, Optional, AsyncGenerator
from app.services.ai.provider import BaseProvider
from app.config import settings


class OpenAIProvider(BaseProvider):
    def __init__(self, api_key: str = None, api_url: str = None, default_model: str = "gpt-4o"):
        self.api_key = api_key or settings.OPENAI_API_KEY
        self.api_url = (api_key or settings.OPENAI_API_KEY) and (settings.OPENAI_API_URL.rstrip('/') + "/chat/completions")
        self.default_model = default_model

        if not self.api_key:
            raise ValueError("OPENAI_API_KEY not configured")

        self.client = httpx.AsyncClient(timeout=120.0)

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

    async def vision(self, image_base64: str, prompt: str) -> str:
        """Vision analysis using GPT-4V"""
        messages = [{
            "role": "user",
            "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_base64}"}}
            ]
        }]
        return await self.chat(messages, temperature=0.3, max_tokens=2000, model="gpt-4o")

    async def close(self):
        await self.client.aclose()


class OpenAISyncProvider:
    def __init__(self, api_key: str = None, api_url: str = None, default_model: str = "gpt-4o"):
        self.api_key = api_key or settings.OPENAI_API_KEY
        self.api_url = (self.api_key) and (settings.OPENAI_API_URL.rstrip('/') + "/chat/completions")
        self.default_model = default_model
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

    def vision(self, image_base64: str, prompt: str) -> str:
        messages = [{
            "role": "user",
            "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_base64}"}}
            ]
        }]
        return self.chat(messages, temperature=0.3, max_tokens=2000, model="gpt-4o")

    def close(self):
        self.client.close()