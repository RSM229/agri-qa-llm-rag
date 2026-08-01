from .deepseek import DeepSeekProvider
from .tongyi import TongyiProvider
from .openai import OpenAIProvider

_providers = {
    "deepseek": DeepSeekProvider(),
    "tongyi": TongyiProvider(),
    "openai": OpenAIProvider(),
}


def get_provider(provider_name: str):
    return _providers.get(provider_name, _providers["deepseek"])


def get_text_provider(default_provider: str = "deepseek"):
    return get_provider(default_provider)


def get_vision_provider(default_provider: str = "tongyi"):
    return get_provider(default_provider)


def get_voice_provider(default_provider: str = "tongyi"):
    return get_provider(default_provider)


def stream_chat(
    messages: list,
    text_provider: str = "deepseek",
    vision_provider: str = "tongyi",
    voice_provider: str = "tongyi",
    auto_fallback: bool = True,
    model: str = None,
):
    providers = [text_provider]
    if auto_fallback:
        if text_provider != "deepseek":
            providers.append("deepseek")
        if text_provider != "tongyi":
            providers.append("tongyi")
        if text_provider != "openai":
            providers.append("openai")

    for provider_name in providers:
        provider = get_provider(provider_name)
        try:
            for chunk in provider.stream_chat(messages, model):
                yield chunk
            return
        except Exception:
            continue

    yield '{"content": "所有服务均不可用，请稍后重试", "reasoning_content": ""}'
    yield "[DONE]"
