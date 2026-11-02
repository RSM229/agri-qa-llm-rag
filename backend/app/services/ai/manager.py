from contextlib import aclosing
from typing import Optional, List, Dict, Any, AsyncGenerator
from app.services.ai.provider import ProviderManager, BaseProvider
from app.services.ai.ollama import OllamaProvider, OllamaSyncProvider, resolve_model
from app.services.ai.deepseek import DeepSeekProvider, DeepSeekSyncProvider
from app.services.ai.tongyi import TongyiProvider, TongyiSyncProvider
from app.services.ai.zhipu import ZhipuProvider, ZhipuSyncProvider
from app.services.ai.openai import OpenAIProvider, OpenAISyncProvider
from app.config import settings


# Global provider managers
_async_manager = None
_sync_manager = None


def cloud_allowed() -> bool:
    """是否允许注册/调用云端 API。纯本地模式（LOCAL_ONLY）下恒为 False。"""
    return settings.ALLOW_CLOUD_API and not settings.LOCAL_ONLY


def get_async_manager() -> ProviderManager:
    global _async_manager
    if _async_manager is None:
        _async_manager = ProviderManager()

        # 本地模型为默认且始终注册（不依赖网络可达性，调用时再报错）
        _async_manager.register("local", OllamaProvider(), is_default=True)
        _async_manager.register("ollama", OllamaProvider())

        if cloud_allowed():
            if settings.DEEPSEEK_API_KEY:
                _async_manager.register("deepseek", DeepSeekProvider())
            if settings.DASHSCOPE_API_KEY:
                _async_manager.register("tongyi", TongyiProvider())
            if settings.ZHIPU_API_KEY:
                _async_manager.register("zhipu", ZhipuProvider())
            if settings.OPENAI_API_KEY:
                _async_manager.register("openai", OpenAIProvider())

    return _async_manager


def get_sync_manager() -> ProviderManager:
    global _sync_manager
    if _sync_manager is None:
        _sync_manager = ProviderManager()

        _sync_manager.register("local", OllamaSyncProvider(), is_default=True)
        _sync_manager.register("ollama", OllamaSyncProvider())

        if cloud_allowed():
            if settings.DEEPSEEK_API_KEY:
                _sync_manager.register("deepseek", DeepSeekSyncProvider())
            if settings.DASHSCOPE_API_KEY:
                _sync_manager.register("tongyi", TongyiSyncProvider())
            if settings.ZHIPU_API_KEY:
                _sync_manager.register("zhipu", ZhipuSyncProvider())
            if settings.OPENAI_API_KEY:
                _sync_manager.register("openai", OpenAISyncProvider())

    return _sync_manager


def get_provider(name: Optional[str] = None):
    """Get sync provider"""
    return get_sync_manager().get(name)


def get_vision_provider(name: Optional[str] = None):
    """Get sync provider with vision"""
    return get_sync_manager().get_vision_provider(name)


def get_voice_provider(name: Optional[str] = None):
    """Get sync provider with voice"""
    return get_sync_manager().get_voice_provider(name)


def normalize_text_provider(name: Optional[str]) -> str:
    """把请求里的 provider 名归一化到已注册的本地 provider。

    前端/历史设置里可能仍存着 deepseek/tongyi 等云端名；纯本地模式下这些名字
    没有注册，直接调用会报 provider not found。这里统一落到 local，保证平滑切换。
    """
    manager = get_async_manager()
    if name and name in manager.providers:
        return name
    return manager.default_provider or "local"


async def stream_chat(
    messages: List[Dict[str, str]],
    text_provider: str = "local",
    model: Optional[str] = None,
    system_prompt: Optional[str] = None,
    temperature: float = 0.7,
    max_tokens: Optional[int] = None,
) -> AsyncGenerator[Dict[str, Any], None]:
    """Stream chat with fallback"""
    manager = get_async_manager()
    provider_name = normalize_text_provider(text_provider)
    # 模型别名（local / 7b / 14b）在这里统一解析
    resolved_model = resolve_model(model) if model else None
    source = manager.stream_chat_with_fallback(
        messages,
        system_prompt=system_prompt,
        preferred_providers=[provider_name],
        temperature=temperature,
        max_tokens=max_tokens,
        model=resolved_model,
    )
    async with aclosing(source):
        async for chunk in source:
            yield chunk
