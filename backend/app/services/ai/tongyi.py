import json
import base64
import requests
from app.config import settings


class TongyiProvider:
    def __init__(self):
        self.api_key = settings.DASHSCOPE_API_KEY
        self.base_url = "https://dashscope.aliyuncs.com/api/v1"
        self.vision_model = settings.TONGYI_VISION_MODEL
        self.asr_model = settings.TONGYI_ASR_MODEL
        self.tts_model = settings.TONGYI_TTS_MODEL

    def _make_request(self, endpoint, data, timeout=60, headers=None):
        if headers is None:
            headers = {}
        headers["Authorization"] = f"Bearer {self.api_key}"
        url = f"{self.base_url}{endpoint}"
        response = requests.post(url, headers=headers, json=data, timeout=timeout)
        response.raise_for_status()
        return response.json()

    def vision(self, image_base64: str, prompt: str = "描述这张图片") -> str:
        if not self.api_key:
            return ""

        data = {
            "model": self.vision_model,
            "input": {
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_base64}"}},
                            {"type": "text", "text": prompt},
                        ],
                    }
                ]
            },
            "parameters": {"result_format": "message"},
        }

        try:
            result = self._make_request(
                "/services/aigc/multimodal-generation/generation", data
            )
            if result.get("output") and result["output"].get("choices"):
                return result["output"]["choices"][0]["message"]["content"]
            return ""
        except Exception as e:
            print(f"Tongyi vision error: {e}")
            return ""

    def speech_to_text(self, audio_bytes: bytes, format: str = "wav") -> str:
        if not self.api_key:
            return ""

        headers = {
            "Authorization": f"Bearer {self.api_key}",
        }

        # Convert to base64 for API
        audio_b64 = base64.b64encode(audio_bytes).decode("utf-8")

        data = {
            "model": self.asr_model,
            "input": {
                "audio": audio_b64,
                "format": format,
            },
        }

        try:
            result = self._make_request(
                "/services/aigc/asr/paraformer", data, timeout=60
            )
            if result.get("output"):
                output = result["output"]
                if isinstance(output, dict) and output.get("text"):
                    return output["text"]
                elif isinstance(output, list) and len(output) > 0:
                    return output[0].get("text", "")
            return ""
        except Exception as e:
            print(f"Tongyi ASR error: {e}")
            return ""

    def text_to_speech(self, text: str) -> bytes:
        if not self.api_key:
            return b""

        data = {
            "model": self.tts_model,
            "input": {"text": text},
            "parameters": {
                "format": "wav",
                "sample_rate": 16000,
            },
        }

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Accept": "audio/wav",
        }

        url = f"{self.base_url}/services/aigc/text2audio/text2audio"
        try:
            response = requests.post(url, headers=headers, json=data, timeout=60)
            response.raise_for_status()
            return response.content
        except Exception as e:
            print(f"Tongyi TTS error: {e}")
            return b""

    def chat(self, messages: list) -> str:
        if not self.api_key:
            return ""

        data = {
            "model": "qwen-turbo",
            "input": {"messages": messages},
            "parameters": {"result_format": "message"},
        }

        try:
            result = self._make_request("/services/aigc/text-generation/generation", data)
            if result.get("output"):
                return result["output"]["choices"][0]["message"]["content"]
            return ""
        except Exception as e:
            print(f"Tongyi chat error: {e}")
            return ""

    def stream_chat(self, messages: list, model: str = None):
        if not self.api_key:
            yield json.dumps({"content": "", "reasoning_content": ""})
            yield "[DONE]"
            return

        data = {
            "model": model or "qwen-turbo",
            "input": {"messages": messages},
            "parameters": {"result_format": "message", "stream": True},
        }

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        url = f"{self.base_url}/services/aigc/text-generation/generation"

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
                            if chunk.get("output"):
                                content = chunk["output"]["choices"][0]["message"]["content"]
                                yield json.dumps({"content": content, "reasoning_content": ""})
                        except json.JSONDecodeError:
                            continue
        except Exception as e:
            yield json.dumps({"content": f"对话错误: {str(e)}", "reasoning_content": ""})
            yield "[DONE]"
