"""生成真实检索资料列表，并过滤模型输出的来源占位尾注。"""
import re
from pathlib import PurePosixPath


_MARKERS = ("【参考来源", "【参考资料", "【检索参考资料")


def reference_footer(citations: list[dict]) -> str:
    if not citations:
        return ""
    items = []
    for citation in citations:
        title = citation.get("title") or PurePosixPath(citation.get("source", "").replace("\\", "/")).stem
        title = " ".join(title.split())
        items.append(f"[{citation['index']}] {title}")
    return "\n\n【检索参考资料：" + "；".join(items) + "】"


def format_references(content: str, citations: list[dict], append_footer: bool = False) -> str:
    """清掉模型自编的来源尾注。

    默认不再往正文追加【检索参考资料】脚注：前端消息卡片已有「查看知识依据」
    结构化来源区（可点击看标题/来源/相关度/原文），正文再加纯文本脚注属重复。
    需要兼容旧版纯文本输出时传 append_footer=True。
    """
    content = re.split(r"【(?:参考来源|参考资料|检索参考资料)", content, maxsplit=1)[0].rstrip()
    valid = {str(c['index']) for c in citations}
    content = re.sub(r'\[(\d+)\]', lambda match: match.group(0) if match.group(1) in valid else '', content)
    return content + reference_footer(citations) if append_footer else content


class ReferenceFilter:
    """保留少量尾部字符，避免跨 SSE 分块的来源占位符漏到页面。"""
    def __init__(self):
        self.pending = ""
        self.footer_started = False

    def feed(self, content: str) -> str:
        if self.footer_started:
            return ""
        self.pending += content
        positions = [self.pending.find(marker) for marker in _MARKERS if marker in self.pending]
        if positions:
            output = self.pending[:min(positions)]
            self.pending = ""
            self.footer_started = True
            return output
        keep = max(len(marker) for marker in _MARKERS) - 1
        output = self.pending[:-keep] if len(self.pending) > keep else ""
        self.pending = self.pending[-keep:]
        return output

    def finish(self) -> str:
        output, self.pending = self.pending, ""
        return output
