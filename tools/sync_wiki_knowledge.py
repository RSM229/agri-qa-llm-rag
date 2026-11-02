"""将 agri-wiki 中已有的概念页、实体页和来源摘要同步到后端知识库。

只处理 wiki/ 下的整理页，不读取或改写 raw/。以 source 路径做幂等键，
可重复执行；向量索引由现有 agri-wiki 索引维护，数据库记录用于小程序知识库列表、详情和收藏。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import uuid
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = Path(os.environ.get("KNOWLEDGE_BACKEND_DIR", PROJECT_ROOT / "backend"))
WIKI_DIR = Path(os.environ.get("KNOWLEDGE_WIKI_DIR", PROJECT_ROOT / "agri-wiki" / "wiki"))
sys.path.insert(0, str(BACKEND_DIR))
# 配置中的 .env 和 SQLite 路径均相对 backend，避免从根目录误连另一数据库。
os.chdir(BACKEND_DIR)

from app.database import SessionLocal  # noqa: E402
from app.models.db_models import Knowledge, KnowledgeChunk  # noqa: E402


def split_paragraphs(text: str, max_len: int = 500, overlap: int = 80) -> list[str]:
    """与 RAG indexer 保持一致的轻量分块，避免同步时加载 embedding 模型。"""
    paragraphs = re.split(r"\n{2,}", text)
    chunks: list[str] = []
    for paragraph in paragraphs:
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        if len(paragraph) <= max_len:
            chunks.append(paragraph)
            continue
        sentences = re.split(r"(?<=[。！？\.\!\?])", paragraph)
        buffer = ""
        for sentence in sentences:
            if len(buffer) + len(sentence) > max_len and buffer:
                chunks.append(buffer.strip())
                buffer = buffer[-overlap:] if len(buffer) > overlap else ""
            buffer += sentence
        if buffer.strip():
            chunks.append(buffer.strip())
    return chunks


CROP_NAMES = {"玉米", "水稻", "小麦", "甘蔗", "高粱"}
PEST_CROPS = {"稻飞虱": "水稻", "草地贪夜蛾": "玉米", "荔枝蒂蛀虫": "荔枝", "柑橘红蜘蛛": "柑橘"}
DISEASE_CROPS = {"柑橘黄龙病": "柑橘", "香蕉枯萎病": "香蕉", "稻瘟病": "水稻", "白叶枯病": "水稻"}
TREATMENT_NAMES = {
    "白僵菌", "绿僵菌", "苏云金杆菌", "虱螨脲", "虫螨腈", "茚虫威",
    "赤眼蜂", "夜蛾黑卵蜂", "草地贪夜蛾防控", "草地贪夜蛾防控技术手册",
    "氯虫苯甲酰胺", "甲氨基阿维菌素苯甲酸盐", "乙基多杀菌素",
}
PREVENTION_NAMES = {
    "高空测报灯", "自动虫情测报灯", "性诱捕器", "农业农村部",
    "全国农技推广服务中心", "中国农科院", "植物检疫员",
    "植物检疫性有害生物名单",
}


def read_title(path: Path, fallback: str) -> str:
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("# "):
            return line[2:].strip() or fallback
    return fallback


def classify(path: Path, title: str) -> tuple[str, str, str]:
    """返回 category、crop、pest_disease，均只使用当前小程序支持的分类。"""
    title = path.stem  # 标题可含别名，分类按稳定的页面名匹配。
    if path.parent.name == "sources":
        return "source", "", ""
    if title in CROP_NAMES:
        return "crop", title, ""
    if title in PEST_CROPS:
        return "pest", PEST_CROPS[title], title
    if title in DISEASE_CROPS:
        return "disease", DISEASE_CROPS[title], title
    if title in TREATMENT_NAMES:
        return "treatment", "", ""
    if title in PREVENTION_NAMES:
        return "prevention", "", ""
    if path.parent.name == "concepts":
        return "general", "", ""
    return "prevention", "", ""


def source_for(path: Path) -> str:
    return "agri-wiki/wiki/" + path.relative_to(WIKI_DIR).as_posix()


def sync(session=None, selected_paths=None) -> dict[str, int]:
    paths = sorted(selected_paths) if selected_paths is not None else sorted(
        path for folder in (WIKI_DIR / "concepts", WIKI_DIR / "entities", WIKI_DIR / "sources")
        for path in folder.glob("*.md")
        if path.is_file()
    )
    stats = {"files": len(paths), "created": 0, "updated": 0, "unchanged": 0, "chunks": 0}
    db = session or SessionLocal()
    try:
        for path in paths:
            content = path.read_text(encoding="utf-8").strip()
            if not content:
                continue
            title = read_title(path, path.stem)
            marker = re.search(r'<!-- knowledge-meta: (.*?) -->', content)
            metadata = json.loads(marker.group(1)) if marker else {}
            category, crop, pest_disease = classify(path, title)
            category = metadata.get('category', category)
            crop = metadata.get('crop', crop)
            pest_disease = metadata.get('pest_disease', pest_disease)
            if category not in {'source', 'general', 'crop', 'pest', 'disease', 'treatment', 'prevention'}:
                raise ValueError(f'Invalid knowledge category: {category}')
            source = source_for(path)
            existing = db.query(Knowledge).filter(Knowledge.source == source).first()
            chunks = split_paragraphs(content)
            if existing:
                old_hash = hashlib.sha256((existing.title + "\n" + existing.content).encode()).hexdigest()
                new_hash = hashlib.sha256((title + "\n" + content).encode()).hexdigest()
                if old_hash == new_hash and existing.category == category and existing.crop == crop and existing.pest_disease == pest_disease and (not metadata.get('url') or existing.source_url == metadata['url']) and (metadata.get('status') != 'draft' or existing.status == 'draft'):
                    stats["unchanged"] += 1
                    stats["chunks"] += db.query(KnowledgeChunk).filter(KnowledgeChunk.knowledge_id == existing.id).count()
                    continue
                existing.title = title
                existing.content = content
                existing.category = category
                existing.crop = crop
                existing.pest_disease = pest_disease
                if metadata.get('status') == 'draft':
                    existing.status = 'draft'
                if metadata.get('url'):
                    existing.source_url = metadata['url']
                db.query(KnowledgeChunk).filter(KnowledgeChunk.knowledge_id == existing.id).delete()
                knowledge = existing
                stats["updated"] += 1
            else:
                knowledge = Knowledge(
                    id=str(uuid.uuid4()),
                    title=title,
                    content=content,
                    category=category,
                    crop=crop,
                    pest_disease=pest_disease,
                    source=source,
                    status=metadata.get('status', 'published'),
                    source_url=metadata.get('url', ''),
                )
                db.add(knowledge)
                stats["created"] += 1
                db.flush()

            for index, chunk_content in enumerate(chunks):
                db.add(KnowledgeChunk(
                    id=str(uuid.uuid4()),
                    knowledge_id=knowledge.id,
                    chunk_index=index,
                    content=chunk_content,
                    meta={
                        "source": source,
                        "type": category,
                        "title": title,
                        "crop": crop,
                        "pest_disease": pest_disease,
                    },
                ))
            stats["chunks"] += len(chunks)
        db.flush()
        if session is None:
            db.commit()
        return stats
    except Exception:
        db.rollback()
        raise
    finally:
        if session is None:
            db.close()


if __name__ == "__main__":
    print(sync())
