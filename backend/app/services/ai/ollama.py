"""本地大模型 Provider（Ollama）。

对外暴露与云端 provider 完全一致的 BaseProvider 接口，但所有推理都在本机完成，
不产生任何外部网络请求（只访问 settings.OLLAMA_BASE_URL，默认 127.0.0.1:11434）。

模型别名：
  local / ollama / 7b / qwen2.5:7b   -> settings.OLLAMA_DEFAULT_MODEL（默认 qwen2.5:latest = 7B）
  14b / qwen2.5:14b                  -> settings.OLLAMA_LARGE_MODEL
  其他字符串                          -> 原样透传给 Ollama（允许直接用已 pull 的任意模型名）
"""
import json
import logging
from typing import Any, AsyncGenerator, Dict, List, Optional

import httpx

from app.config import settings
from app.services.ai.provider import BaseProvider

logger = logging.getLogger(__name__)

# 友好别名 -> Ollama 真实模型名
_ALIASES = {
    "local": lambda: settings.OLLAMA_DEFAULT_MODEL,
    "ollama": lambda: settings.OLLAMA_DEFAULT_MODEL,
    "default": lambda: settings.OLLAMA_DEFAULT_MODEL,
    "7b": lambda: settings.OLLAMA_DEFAULT_MODEL,
    "small": lambda: settings.OLLAMA_DEFAULT_MODEL,
    "qwen2.5:7b": lambda: settings.OLLAMA_DEFAULT_MODEL,
    "14b": lambda: settings.OLLAMA_LARGE_MODEL,
    "large": lambda: settings.OLLAMA_LARGE_MODEL,
    "qwen2.5:14b": lambda: settings.OLLAMA_LARGE_MODEL,
}


def resolve_model(name: Optional[str]) -> str:
    """把别名/空值解析为实际要传给 Ollama 的模型名。"""
    if not name:
        return settings.OLLAMA_DEFAULT_MODEL
    key = name.strip()
    if key in _ALIASES:
        return _ALIASES[key]()
    return key


def _timeout() -> httpx.Timeout:
    """CPU 推理很慢：读超时必须给足，否则长回答会被客户端提前掐断。"""
    return httpx.Timeout(
        connect=settings.OLLAMA_CONNECT_TIMEOUT,
        read=settings.OLLAMA_READ_TIMEOUT,
        write=30.0,
        pool=30.0,
    )


class OllamaProvider(BaseProvider):
    """本地 Ollama 文本模型（流式 + 非流式）。"""

    def __init__(self, base_url: str = None, default_model: str = None):
        self.base_url = (base_url or settings.OLLAMA_BASE_URL).rstrip("/")
        self.default_model = default_model or settings.OLLAMA_DEFAULT_MODEL
        self.client = httpx.AsyncClient(timeout=_timeout())

    # ---------- 内部工具 ----------
    def _prepare_messages(
        self,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str] = None,
    ) -> List[Dict[str, str]]:
        prepared: List[Dict[str, str]] = []
        if system_prompt:
            prepared.append({"role": "system", "content": system_prompt})
        for m in messages:
            content = m.get("content")
            # 多模态消息（content 为 list）在纯文本模型下退化为拼接文本
            if isinstance(content, list):
                content = " ".join(
                    part.get("text", "") for part in content if isinstance(part, dict)
                )
            prepared.append({"role": m.get("role", "user"), "content": content or ""})
        return prepared

    def _options(self, temperature: float, max_tokens: Optional[int]) -> Dict[str, Any]:
        opts: Dict[str, Any] = {
            "temperature": temperature,
            "num_ctx": settings.OLLAMA_NUM_CTX,
        }
        # 本地推理速度受限，默认限制输出长度以保证响应时间可控
        opts["num_predict"] = int(max_tokens or settings.OLLAMA_MAX_TOKENS)
        return opts

    def _payload(
        self,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str],
        temperature: float,
        max_tokens: Optional[int],
        model: Optional[str],
        stream: bool,
    ) -> Dict[str, Any]:
        return {
            "model": resolve_model(model or self.default_model),
            "messages": self._prepare_messages(messages, system_prompt),
            "stream": stream,
            "options": self._options(temperature, max_tokens),
            "keep_alive": settings.OLLAMA_KEEP_ALIVE,
        }

    # ---------- 非流式 ----------
    def chat(
        self,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        model: Optional[str] = None,
        **kwargs,
    ) -> str:
        payload = self._payload(messages, system_prompt, temperature, max_tokens, model, False)
        with httpx.Client(timeout=_timeout()) as client:
            resp = client.post(f"{self.base_url}/api/chat", json=payload)
            resp.raise_for_status()
            data = resp.json()
        content = (data.get("message") or {}).get("content", "")
        # B3-7 分层防御：模型层直接拒空，不把空正文交给上层误存为成功
        if not content.strip():
            raise RuntimeError("本地模型返回空回答")
        return content

    # ---------- 流式 ----------
    async def stream_chat(
        self,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        model: Optional[str] = None,
        **kwargs,
    ) -> AsyncGenerator[Dict[str, Any], None]:
        payload = self._payload(messages, system_prompt, temperature, max_tokens, model, True)
        async with self.client.stream(
            "POST", f"{self.base_url}/api/chat", json=payload
        ) as response:
            response.raise_for_status()
            emitted = False
            async for line in response.aiter_lines():
                if not line.strip():
                    continue
                try:
                    data = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if data.get("error"):
                    raise RuntimeError(f"本地模型错误: {data['error']}")
                msg = data.get("message") or {}
                content = msg.get("content", "")
                reasoning = msg.get("thinking", "") or ""
                if content or reasoning:
                    emitted = True
                    yield {"type": "message", "content": content, "reasoning_content": reasoning}
                if data.get("done"):
                    # B3-7 分层防御：收到 done 却从未产出任何内容/思考，判定为空回答
                    if not emitted:
                        raise RuntimeError("本地模型返回空回答")
                    yield {"type": "done"}
                    return
        raise RuntimeError("本地模型回答流未完成，请重试")

    # ---------- 能力探测 ----------
    def list_models(self) -> List[str]:
        """列出本机已安装模型（用于设置页/健康检查）。"""
        try:
            with httpx.Client(timeout=httpx.Timeout(5.0)) as client:
                resp = client.get(f"{self.base_url}/api/tags")
                resp.raise_for_status()
                return [m.get("name", "") for m in resp.json().get("models", [])]
        except Exception as e:
            logger.warning("Ollama 模型列表获取失败: %s", e)
            return []

    def is_available(self) -> bool:
        return bool(self.list_models())

    async def close(self):
        await self.client.aclose()


class OllamaSyncProvider(OllamaProvider):
    """同步场景（多轮问诊等）使用；stream_chat 直接复用异步实现。"""

    def vision(self, image_base64: str, prompt: str) -> str:
        raise NotImplementedError(
            "本地文本模型不支持图片直读；图片诊断请走本地 YOLO + MobileNetV3 集成通道"
        )
