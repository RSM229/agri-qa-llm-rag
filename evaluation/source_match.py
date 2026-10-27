# -*- coding: utf-8 -*-
"""来源同一性判定：判断检索结果与 QA 期望来源是否是同一份资料。

知识库是两层结构（见 agri-wiki/AGENTS.md）：

- ``agri-wiki/raw/<目录>/X.md``：原始资料，事实的唯一源头；
- ``agri-wiki/wiki/sources/X_<hash>_摘要.md``：它的整理摘要页，正文含
  「整理正文（保留原文数值）」，即原文全文，且页面头部的
  ``<!-- knowledge-meta: {"raw": "raw/..."} -->`` 记录了原始文件路径。

这两者是同一份资料的两种形态。若评测只做 basename 精确比较，
「检索命中摘要页」会被误判为未命中，从而系统性低估召回率。
本模块据此做三件事：

1. ``norm_source`` 抹掉目录、``.md`` 扩展名、``_<hash>_摘要`` 后缀；
2. ``load_source_alias`` 从摘要页的 knowledge-meta 读出其 raw 原文名；
3. ``source_key`` 再抹掉空白与下划线差异（摘要页文件名会把空格写成 ``_``）。
"""
import json
import os
import re
from pathlib import Path
from typing import Dict, Iterable, Optional

_HASH_SUFFIX_RE = re.compile(r"_[0-9a-f]{8,}_摘要$")
_META_RE = re.compile(r"<!-- knowledge-meta: (.*?) -->", re.S)
_INVISIBLE_RE = re.compile(r"[\s_]+")

_ALIAS: Dict[str, str] = {}


def norm_source(src) -> str:
    """来源路径 -> 可比较的文档名（去目录/扩展名/哈希与摘要后缀）。"""
    name = os.path.basename(str(src or "").strip().replace("\\", "/"))
    if not name:
        return ""
    name = re.sub(r"\.md$", "", name)
    name = _HASH_SUFFIX_RE.sub("", name)
    return name.removesuffix("_摘要")


def source_key(src) -> str:
    """最终比较键：先按 raw 别名归一，再抹平空白/下划线差异。"""
    name = norm_source(src)
    name = _ALIAS.get(name, name)
    return _INVISIBLE_RE.sub("", name)


def build_alias(wiki_sources_dir: str) -> Dict[str, str]:
    """扫描摘要页，返回 ``{摘要页名: raw 原文名}``。"""
    alias: Dict[str, str] = {}
    base = Path(wiki_sources_dir)
    if not base.exists():
        return alias
    for f in base.glob("*.md"):
        try:
            head = f.read_text(encoding="utf-8", errors="ignore")[:3000]
        except OSError:
            continue
        m = _META_RE.search(head)
        if not m:
            continue
        try:
            meta = json.loads(m.group(1))
        except (ValueError, TypeError):
            continue
        raw = str(meta.get("raw") or "").strip()
        if raw:
            alias[norm_source(f.name)] = norm_source(raw)
    return alias


def load_source_alias(wiki_sources_dir: str) -> Dict[str, str]:
    """加载别名表到模块级缓存（评测入口调用一次即可）。"""
    _ALIAS.clear()
    _ALIAS.update(build_alias(wiki_sources_dir))
    return dict(_ALIAS)


def match_any(expected: str, candidates: Iterable[str]) -> bool:
    """expected 是否与 candidates 中任一来源指向同一份资料。"""
    key = source_key(expected)
    if not key:
        return False
    return any(source_key(c) == key for c in candidates)


def hit_at(expected: str, ranked_sources: Iterable[str], k: Optional[int] = None) -> bool:
    """命中判定：前 k 个检索结果里是否有与 expected 同源的。"""
    srcs = list(ranked_sources)
    if k is not None:
        srcs = srcs[:k]
    return match_any(expected, srcs)
