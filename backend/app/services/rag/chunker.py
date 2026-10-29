"""中文农业知识的语义分块。

原实现 ``_split_paragraphs`` 以空行为唯一边界、短段落直接成块。在列表与表格
密集的整理页（``wiki/sources`` 摘要页）上，这会把每一条列表项切成独立小块——
实测 wiki 语料共切出 37418 块、中位块长仅 18 字、90% 的块不足 120 字。碎片块既
丢失上下文（不知道讲的是哪种作物/病害），又让向量检索难以命中。

本模块改为：

1. 按 Markdown 标题切分章节，保留「文档标题 › 章节」路径；
2. 章节内按空行切块，表格整体保留，超长块按中文标点切句；
3. 贪心装箱到目标长度，过短块与前块合并，块间保留句子级重叠；
4. 每块前缀注入「《文档标题》｜章节」上下文，弥补短块语义缺失。

对外主入口是 :func:`chunk_document`，``_split_paragraphs`` 保留为兼容包装。
"""
import re
from app.config import settings
from typing import Dict, List, Optional, Tuple

CHUNK_SIZE = settings.RAG_CHUNK_SIZE
MIN_CHUNK = 160
CHUNK_OVERLAP = settings.RAG_CHUNK_OVERLAP

_HEADING_RE = re.compile(r"^(#{1,6})\s*(\S.*?)\s*#*\s*$")
# 中文句末标点后切句；右引号/右括号紧跟时不切，避免切断引用
_SENT_RE = re.compile(r"(?<=[。！？；!?;])(?![”’」』）)])")
# 元信息行（来源/链接/发布日期等）对语义检索无贡献，且长 URL 会污染向量
_META_LINE_RE = re.compile(
    r"^\s*(?:[-*+]\s*)?(?:原文链接|原始文件|来源|发布日期|发布时间|链接|网址|作者|编辑|审核|责编|字体)"
    r"\s*[：:]\s*\S*\s*$"
)
_URL_ONLY_RE = re.compile(r"^\s*(?:[-*+]\s*)?https?://\S+\s*$")


def _is_heading(line: str) -> Optional[Tuple[int, str]]:
    m = _HEADING_RE.match(line.strip())
    if not m:
        return None
    return len(m.group(1)), m.group(2).strip()


def _clean_lines(text: str) -> List[str]:
    """去掉元信息行与孤立 URL 行，其余原样保留（含空行，用于后续分块）。"""
    out = []
    for raw in text.splitlines():
        line = raw.rstrip()
        stripped = line.strip()
        if stripped and (_META_LINE_RE.match(stripped) or _URL_ONLY_RE.match(stripped)):
            continue
        out.append(line)
    return out


def split_sections(text: str) -> List[Tuple[str, str]]:
    """按 Markdown 标题切分，返回 ``[(heading_path, body), ...]``。

    heading_path 用 ``›`` 连接各级标题；文档首个 ``#`` 标题之前的正文
    heading_path 为空串。
    """
    lines = _clean_lines(text)
    stack: List[Tuple[int, str]] = []
    sections: List[Tuple[str, str]] = []
    buf: List[str] = []

    def flush():
        body = "\n".join(buf).strip()
        if body:
            sections.append((" › ".join(h for _, h in stack), body))
        buf.clear()

    for line in lines:
        h = _is_heading(line)
        if h:
            flush()
            level, title = h
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, title))
            continue
        buf.append(line)
    flush()
    return sections


def _split_blocks(body: str) -> List[str]:
    """章节正文按空行切块；连续表格行合并为一个块。"""
    blocks: List[str] = []
    cur: List[str] = []
    in_table = False

    for line in body.splitlines():
        s = line.strip()
        if not s:
            if cur:
                blocks.append("\n".join(cur).strip())
                cur = []
            in_table = False
            continue
        is_row = s.startswith("|")
        if cur and in_table != is_row:
            blocks.append("\n".join(cur).strip())
            cur = []
        cur.append(s)
        in_table = is_row
    if cur:
        blocks.append("\n".join(cur).strip())

    return [b for b in blocks if b]


def _split_long_block(block: str, max_len: int) -> List[str]:
    """超长块按句末标点切分，单句仍过长时按长度硬切。"""
    out: List[str] = []
    buf = ""
    for sent in _SENT_RE.split(block):
        if not sent:
            continue
        if len(sent) > max_len:
            if buf:
                out.append(buf.strip())
                buf = ""
            for i in range(0, len(sent), max_len):
                piece = sent[i:i + max_len].strip()
                if piece:
                    out.append(piece)
            continue
        if buf and len(buf) + len(sent) > max_len:
            out.append(buf.strip())
            buf = ""
        buf += sent
    if buf.strip():
        out.append(buf.strip())
    return out


def _tail_context(text: str, overlap: int) -> str:
    """取块尾若干字符作为下一块的重叠上下文，尽量从句首开始。"""
    if overlap <= 0 or not text:
        return ""
    tail = text[-overlap:]
    m = re.search(r"[。！？；!?;]", tail)
    if m and m.end() < len(tail):
        return tail[m.end():].strip()
    return tail.strip()


def _pack(blocks: List[str], max_len: int, overlap: int) -> List[str]:
    """贪心装箱：尽量填满 max_len，块尾留 overlap 重叠。"""
    chunks: List[str] = []
    cur = ""
    for block in blocks:
        pieces = [block] if len(block) <= max_len else _split_long_block(block, max_len)
        for piece in pieces:
            if not piece:
                continue
            if cur and len(cur) + len(piece) + 1 > max_len:
                chunks.append(cur.strip())
                cur = _tail_context(cur, overlap)
            cur = f"{cur}\n{piece}" if cur else piece
    if cur.strip():
        chunks.append(cur.strip())
    return chunks


def _merge_small(chunks: List[str], min_len: int, max_len: int) -> List[str]:
    """把过短的块并入相邻块；允许拼到 max_len*1.4 以消化长块残留。"""
    ceiling = int(max_len * 1.4)
    out: List[str] = []
    for c in chunks:
        if out and len(c) < min_len and len(out[-1]) + len(c) + 1 <= ceiling:
            out[-1] = f"{out[-1]}\n{c}"
        else:
            out.append(c)
    if len(out) >= 2 and len(out[0]) < min_len and len(out[0]) + len(out[1]) + 1 <= ceiling:
        out[1] = f"{out[0]}\n{out[1]}"
        out.pop(0)
    return out


def chunk_document(
    text: str,
    title: str = "",
    max_len: int = CHUNK_SIZE,
    min_len: int = MIN_CHUNK,
    overlap: int = CHUNK_OVERLAP,
    with_context: bool = True,
) -> List[Dict[str, str]]:
    """把一篇文档切成带上下文的块。

    返回 ``[{"text": 注入上下文后的块文本, "heading": 章节路径}, ...]``。
    """
    if max_len <= 0 or not 0 <= overlap < max_len:
        raise ValueError('Chunk overlap must be smaller than chunk size')
    results: List[Dict[str, str]] = []
    for heading, body in split_sections(text):
        blocks = _split_blocks(body)
        if not blocks:
            continue
        chunks = _merge_small(_pack(blocks, max_len, overlap), min_len, max_len)
        for chunk in chunks:
            if len(chunk) < 8:
                continue
            prefix = ""
            if with_context:
                ctx: List[str] = []
                if title:
                    ctx.append(f"《{title}》")
                if heading and heading != title:
                    ctx.append(heading)
                if ctx:
                    prefix = "｜".join(ctx) + "\n"
            # Account for the prefix and overlap/merge expansion in the final text.
            prefix = prefix[:max_len // 3]
            for piece in _split_long_block(chunk, max_len - len(prefix)):
                results.append({"text": prefix + piece, "heading": heading})
    return results


def split_paragraphs(
    text: str,
    max_len: int = CHUNK_SIZE,
    overlap: int = CHUNK_OVERLAP,
) -> List[str]:
    """兼容旧接口：只返回块文本列表（不带标题上下文）。"""
    return [d["text"] for d in chunk_document(text, title="", max_len=max_len,
                                              overlap=overlap, with_context=False)]
