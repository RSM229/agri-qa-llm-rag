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

_ALIAS: Dict[str, str] = {}        # 宽泛名(抹hash) -> raw 名,兼容不带 hash 的摘要页
_ALIAS_EXACT: Dict[str, str] = {}  # 带 hash 的文件名 -> raw 名,精确映射,防多版本坍缩
_ALIAS_COLLAPSE: Dict[str, int] = {}  # 宽泛名 -> 被覆盖的版本数(诊断用)


def stem(src) -> str:
    """去目录与 ``.md``,**保留 hash 与 ``_摘要`` 后缀**(比 norm_source 更精确)。

    索引里 wiki/sources 块的 source 形如
    ``knowledge/wiki/sources/全国农业气象周报_2dd830b4df_摘要.md``,
    hash 是区分同名多版本(如 5 个不同期次的气象周报)的唯一手段,不能抹掉。
    """
    name = os.path.basename(str(src or "").strip().replace("\\", "/"))
    if not name:
        return ""
    return re.sub(r"\.md$", "", name)


def norm_source(src) -> str:
    """来源路径 -> 可比较的文档名（去目录/扩展名/哈希与摘要后缀）。"""
    name = stem(src)
    if not name:
        return ""
    name = _HASH_SUFFIX_RE.sub("", name)
    return name.removesuffix("_摘要")


def source_key(src) -> str:
    """最终比较键：先按 raw 别名归一，再抹平空白/下划线差异。

    别名查询**两级**：
    1. 精确级 —— 用带 hash 的文件名查 ``_ALIAS_EXACT``。检索结果带 hash
       (实测 353 个 wiki/sources 来源中 333 个含 hash),故摘要页能映射回
       **它自己那一份** raw,不同期次不再互相坍缩;
    2. 回落级 —— 用抹 hash 的宽泛名查 ``_ALIAS``(兼容 20 个文件名不带 hash
       的摘要页,以及 raw 原文本身)。

    修复前只有第 2 级,而 ``build_alias`` 又以抹 hash 的名字作 key,导致
    「全国农业气象周报」5 个期次的摘要页在 dict 里互相覆盖、只留最后一个,
    产生双向错判(实测):
      - 假阳性(高估): 期望 07-27 那期,检索命中 07-06 的摘要页 → 两者 key 都
        坍缩成 07-27 → 误判命中;
      - 假阴性(低估): 期望 07-06 那期,检索命中 07-06 的摘要页 → key 被映射到
        07-27 → 同源却不认。
    本修复让映射更精确(各自映射到自己),**不放宽任何同一性规则**。
    """
    exact = _ALIAS_EXACT.get(stem(src))
    if exact is not None:
        return _INVISIBLE_RE.sub("", exact)
    name = norm_source(src)
    name = _ALIAS.get(name, name)
    return _INVISIBLE_RE.sub("", name)


def build_alias(wiki_sources_dir: str) -> Dict[str, str]:
    """扫描摘要页，返回 ``{摘要页名: raw 原文名}``（宽泛名映射，向后兼容）。

    同时填充模块级 ``_ALIAS_EXACT``（带 hash 的精确映射）。直接调用本函数
    不会清空已有表；正式入口请用 :func:`load_source_alias`。
    """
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
            exact_key = stem(f.name)
            loose_key = norm_source(f.name)
            _ALIAS_EXACT[exact_key] = norm_source(raw)
            # 记录宽泛名的坍缩: 同名摘要页指向不同 raw 时,宽泛级只能保留其一
            prev = alias.get(loose_key)
            target = norm_source(raw)
            if prev is not None and prev != target:
                _ALIAS_COLLAPSE[loose_key] = _ALIAS_COLLAPSE.get(loose_key, 1) + 1
            alias[loose_key] = target
    return alias


def load_source_alias(wiki_sources_dir: str) -> Dict[str, str]:
    """加载别名表到模块级缓存（评测入口调用一次即可）。"""
    _ALIAS.clear()
    _ALIAS_EXACT.clear()
    _ALIAS_COLLAPSE.clear()
    _ALIAS.update(build_alias(wiki_sources_dir))
    return dict(_ALIAS)


def alias_collisions() -> Dict[str, int]:
    """返回**宽泛名坍缩**的组 ``{宽泛名: 涉及版本数}``（诊断用）。

    一组同名摘要页（抹 hash 后同宽泛名）指向多份不同 raw 时，宽泛级映射
    只能保留其一 —— 这正是精确级（带 hash）必须存在的原因。
    修复前只有宽泛级，故坍缩会造成双向错判：
      - 假阳性：期望某期、检索命中另一期的摘要页 → 两者坍缩到同一 key → 误判命中；
      - 假阴性：期望某期、检索命中该期摘要页 → key 被映射到被保留的另一期 → 同源不认。
    调用方（评测入口）应打印此结果；非空即表示语料存在多版本同名资料，
    须确认评测走的是精确级映射。
    """
    return dict(_ALIAS_COLLAPSE)


def report_alias_health(prefix: str = "[alias]") -> Dict[str, int]:
    """打印别名表健康度，返回坍缩组（评测入口统一调用）。

    把坍缩从"静默的信息损失"变成"每次评测都可见的告警"：修复前 4 组同名多版本
    资料（气象周报 5 期 / 影响预报 4 期 / 另 2 组空格↔下划线）会无声坍缩，
    没有任何输出提示，直到有人逐条核对才可能发现。
    """
    coll = alias_collisions()
    print(f"{prefix} 别名表: 宽泛级 {len(_ALIAS)} 条 / 精确级(带hash) {len(_ALIAS_EXACT)} 条")
    if coll:
        print(f"{prefix} ⚠️ 检测到 {len(coll)} 组同名多版本资料(宽泛名会坍缩,已由精确级映射避免错判):")
        for name, nver in sorted(coll.items(), key=lambda x: -x[1]):
            print(f"{prefix}    {name[:46]!r}: {nver} 个版本")
        print(f"{prefix}    → 命中判定走精确级(带hash)映射,各版本分别映射到自己那份 raw;")
        print(f"{prefix}      若评测集 expected 涉及这些资料,须确认未发生跨版本误判。")
    return coll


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
