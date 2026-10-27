from abc import ABC, abstractmethod
from typing import List, Dict, Any, Optional, AsyncGenerator
import json


class BaseProvider(ABC):
    """Base class for AI providers"""

    @abstractmethod
    def chat(
        self,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        **kwargs
    ) -> str:
        """Non-streaming chat completion"""
        pass

    @abstractmethod
    def stream_chat(
        self,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        **kwargs
    ) -> AsyncGenerator[Dict[str, Any], None]:
        """Streaming chat completion"""
        pass

    def vision(self, image_base64: str, prompt: str) -> str:
        """Vision analysis - optional"""
        raise NotImplementedError("Vision not supported by this provider")

    def speech_to_text(self, audio_bytes: bytes) -> str:
        """Speech to text - optional"""
        raise NotImplementedError("ASR not supported by this provider")

    def text_to_speech(self, text: str) -> bytes:
        """Text to speech - optional"""
        raise NotImplementedError("TTS not supported by this provider")


class ProviderManager:
    """Manages multiple AI providers with fallback"""

    def __init__(self):
        self.providers = {}
        self.default_provider = None

    def register(self, name: str, provider: BaseProvider, is_default: bool = False):
        self.providers[name] = provider
        if is_default or self.default_provider is None:
            self.default_provider = name

    def get(self, name: Optional[str] = None) -> BaseProvider:
        name = name or self.default_provider
        if name not in self.providers:
            raise ValueError(f"Provider '{name}' not found")
        return self.providers[name]

    def get_vision_provider(self, name: Optional[str] = None) -> BaseProvider:
        """Get provider that supports vision"""
        provider = self.get(name)
        if not hasattr(provider, 'vision') or provider.vision.__func__ == BaseProvider.vision:
            raise ValueError(f"Provider '{name}' does not support vision")
        return provider

    def get_voice_provider(self, name: Optional[str] = None) -> BaseProvider:
        """Get provider that supports voice"""
        provider = self.get(name)
        if not hasattr(provider, 'speech_to_text') or provider.speech_to_text.__func__ == BaseProvider.speech_to_text:
            raise ValueError(f"Provider '{name}' does not support voice")
        return provider

    async def chat_with_fallback(
        self,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str] = None,
        preferred_providers: Optional[List[str]] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        model: Optional[str] = None,
        **kwargs,
    ) -> str:
        """Try providers in order until one succeeds"""
        providers_to_try = preferred_providers or list(self.providers.keys())

        last_error = None
        for provider_name in providers_to_try:
            try:
                provider = self.get(provider_name)
                return provider.chat(
                    messages, system_prompt, temperature, max_tokens, model=model, **kwargs
                )
            except Exception as e:
                last_error = e
                continue

        raise Exception(f"All providers failed: {last_error}")

    async def stream_chat_with_fallback(
        self,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str] = None,
        preferred_providers: Optional[List[str]] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        model: Optional[str] = None,
        **kwargs,
    ) -> AsyncGenerator[Dict[str, Any], None]:
        """Stream chat with fallback

        注意：本地模型调用失败时要给出真实原因（Ollama 未启动 / 模型不存在），
        不能吞掉异常后只回一句「服务不可用」，否则排查会非常困难。
        """
        providers_to_try = preferred_providers or list(self.providers.keys())

        for provider_name in providers_to_try:
            provider = None
            try:
                provider = self.get(provider_name)
            except Exception as e:
                yield {"type": "message", "content": f"模型服务未就绪：{e}", "reasoning_content": ""}
                yield {"type": "done"}
                return

            try:
                async for chunk in provider.stream_chat(
                    messages, system_prompt, temperature, max_tokens, model=model, **kwargs
                ):
                    yield chunk
                return
            except Exception as e:
                yield {
                    "type": "message",
                    "content": f"本地模型调用失败：{e}",
                    "reasoning_content": "",
                }
                yield {"type": "done"}
                return