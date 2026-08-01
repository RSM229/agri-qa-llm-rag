import json
import requests
from app.config import settings


class OpenAIProvider:
    def __init__(self):
        self.api_key = settings.OPENAI_API_KEY
        self.base_url = settings.OPENAI_API_URL
        self.default_model = "gpt-3.5-turbo"

    def chat(self, messages: list, model: str = None) -> str:
        if not self.api_key:
            return "演示模式：OpenAI 服务未配置 API Key"

        data = {
            "model": model or self.default_model,
            "messages": messages,
        }

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        url = f"{self.base_url}/chat/completions"
        response = requests.post(url, headers=headers, json=data, timeout=60)
        response.raise_for_status()

        result = response.json()
        return result["choices"][0]["message"]["content"]

    def stream_chat(self, messages: list, model: str = None):
        if not self.api_key:
            yield json.dumps({"content": "演示模式：OpenAI 服务未配置 API Key", "reasoning_content": ""})
            yield "[DONE]"
            return

        data = {
            "model": model or self.default_model,
            "messages": messages,
            "stream": True,
        }

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        url = f"{self.base_url}/chat/completions"

        try:
            with requests.post(url, headers=headers, json=data, stream=True, timeout=120) as response:
                response.raise_for_status()
                for line in response.iter_lines():
                    if line:
                        line_str = line.decode("utf-8")
                        if line_str.startswith("data: "):
                            line_str = line_str[6:]
                        if line_str == "[DONE]":
                            yield "[DONE]"
                            break
                        try:
                            chunk = json.loads(line_str)
                            if chunk.get("choices"):
                                delta = chunk["choices"][0]["delta"]
                                content = delta.get("content", "")
                                reasoning_content = delta.get("reasoning_content", "")
                                if content or reasoning_content:
                                    yield json.dumps({"content": content, "reasoning_content": reasoning_content})
                        except json.JSONDecodeError:
                            continue
        except Exception as e:
            yield json.dumps({"content": f"对话错误: {str(e)}", "reasoning_content": ""})
            yield "[DONE]"

    def vision(self, image_base64: str, prompt: str = "描述这张图片") -> str:
        if not self.api_key:
            return "演示模式：OpenAI 视觉服务未配置 API Key"

        data = {
            "model": "gpt-4o",
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/jpeg;base64,{image_base64}"},
                        },
                    ],
                }
            ],
        }

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        url = f"{self.base_url}/chat/completions"
        response = requests.post(url, headers=headers, json=data, timeout=60)
        response.raise_for_status()

        result = response.json()
        return result["choices"][0]["message"]["content"]

    def speech_to_text(self, audio_bytes: bytes) -> str:
        if not self.api_key:
            return "演示模式：OpenAI 语音识别服务未配置 API Key"

        headers = {
            "Authorization": f"Bearer {self.api_key}",
        }

        url = f"{self.base_url}/audio/transcriptions"
        files = {"file": ("audio.wav", audio_bytes, "audio/wav")}
        data = {"model": "whisper-1", "response_format": "json"}

        response = requests.post(url, headers=headers, files=files, data=data, timeout=60)
        response.raise_for_status()

        result = response.json()
        return result.get("text", "语音识别失败")

    def text_to_speech(self, text: str) -> bytes:
        if not self.api_key:
            return b""

        data = {
            "model": "tts-1",
            "input": text,
            "voice": "alloy",
            "response_format": "wav",
        }

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        url = f"{self.base_url}/audio/speech"
        response = requests.post(url, headers=headers, json=data, timeout=60)
        response.raise_for_status()

        return response.content
