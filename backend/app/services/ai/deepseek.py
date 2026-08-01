import json
import requests
from app.config import settings

SYSTEM_PROMPT = """你是一个专业的农业病虫害智能问答助手，专注于帮助农民解决农业生产中的病虫害问题。

回答要求：
1. 精准诊断，直击要害，避免泛泛而谈
2. 简明扼要，控制在200字以内
3. 重点突出，分点清晰，每项不超过2句话
4. 语言通俗易懂，避免专业术语堆砌

你的职责：
- 准确识别农作物病虫害
- 提供科学的防治方法
- 给出合理的施肥建议
- 指导农药的正确使用
- 提供农业种植技术咨询"""


class DeepSeekProvider:
    def __init__(self):
        self.api_key = settings.DEEPSEEK_API_KEY
        self.api_url = settings.DEEPSEEK_API_URL
        self.default_model = settings.DEEPSEEK_DEFAULT_MODEL

    def chat(self, messages: list, model: str = None) -> str:
        if not self.api_key:
            raise ValueError("DeepSeek API Key 未配置")

        deepseek_messages = [{"role": "system", "content": SYSTEM_PROMPT}] + messages

        response = requests.post(
            self.api_url,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            json={
                "model": model or self.default_model,
                "messages": deepseek_messages,
                "temperature": 0.7,
            },
            timeout=60,
        )

        response.raise_for_status()
        data = response.json()
        return data["choices"][0]["message"]["content"]

    def stream_chat(self, messages: list, model: str = None):
        if not self.api_key:
            yield json.dumps({"content": "演示模式：DeepSeek 服务未配置 API Key", "reasoning_content": ""})
            yield "[DONE]"
            return

        deepseek_messages = [{"role": "system", "content": SYSTEM_PROMPT}] + messages
        target_model = model or self.default_model

        data = {
            "model": target_model,
            "messages": deepseek_messages,
            "temperature": 0.7,
            "stream": True,
        }

        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }

        try:
            with requests.post(self.api_url, headers=headers, json=data, stream=True, timeout=120) as response:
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


def call_deepseek(messages: list[dict]) -> str:
    provider = DeepSeekProvider()
    return provider.chat(messages)


def stream_deepseek(messages: list[dict], model: str = None):
    provider = DeepSeekProvider()
    return provider.stream_chat(messages, model)
