"""文档处理和导入模块"""
import logging
import os
import json
import uuid
import hashlib
from typing import List, Dict, Any, Optional
from pathlib import Path
from datetime import datetime

from app.services.storage_service import StorageService
from app.services.rag.indexer import (
    _split_paragraphs,
    process_structured_item,
)
from app.services.rag.vector_store import LocalVectorStore
from app.config import settings

logger = logging.getLogger(__name__)


class DocumentProcessor:
    """处理各种格式的文档并转换为知识库条目"""

    SUPPORTED_EXTENSIONS = {'.md', '.txt', '.json', '.jsonl', '.pdf', '.docx'}

    def __init__(self, db_session):
        self.storage = StorageService(db_session)

    def process_file(self, file_path: str, metadata: Dict = None) -> List[Dict[str, Any]]:
        """处理单个文件"""
        ext = Path(file_path).suffix.lower()
        metadata = metadata or {}

        if ext in ['.md', '.txt']:
            return self._process_text_file(file_path, metadata)
        elif ext in ['.json', '.jsonl']:
            return self._process_json_file(file_path, metadata)
        elif ext == '.pdf':
            return self._process_pdf_file(file_path, metadata)
        elif ext == '.docx':
            return self._process_docx_file(file_path, metadata)
        else:
            raise ValueError(f"Unsupported file type: {ext}")

    def _process_text_file(self, file_path: str, metadata: Dict) -> List[Dict[str, Any]]:
        with open(file_path, 'r', encoding='utf-8') as f:
            text = f.read()

        if not text.strip():
            return []

        chunks = _split_paragraphs(text)
        docs = []
        rel_path = metadata.get('relative_path', Path(file_path).name)

        for i, chunk in enumerate(chunks):
            doc_id = self._generate_doc_id(file_path, i)
            docs.append({
                "id": doc_id,
                "text": chunk,
                "metadata": {
                    "source": f"file/{rel_path}",
                    "type": metadata.get("type", "general"),
                    "chunk_idx": i,
                    "file": rel_path,
                    **metadata
                },
            })
        return docs

    def _process_json_file(self, file_path: str, metadata: Dict) -> List[Dict[str, Any]]:
        docs = []
        rel_path = metadata.get('relative_path', Path(file_path).name)

        with open(file_path, 'r', encoding='utf-8') as f:
            if Path(file_path).suffix == '.jsonl':
                for idx, line in enumerate(f):
                    if not line.strip():
                        continue
                    row = json.loads(line)
                    doc = process_structured_item(row, Path(file_path), idx)
                    doc["metadata"].update(metadata)
                    docs.append(doc)
            else:
                data = json.load(f)
                if isinstance(data, list):
                    for idx, item in enumerate(data):
                        doc = process_structured_item(item, Path(file_path), idx)
                        doc["metadata"].update(metadata)
                        docs.append(doc)
                elif isinstance(data, dict):
                    doc = process_structured_item(data, Path(file_path), 0)
                    doc["metadata"].update(metadata)
                    docs.append(doc)
        return docs

    def _process_pdf_file(self, file_path: str, metadata: Dict) -> List[Dict[str, Any]]:
        # 需要安装 pypdf 或 pdfplumber
        try:
            import pdfplumber
        except ImportError:
            raise ImportError("pdfplumber not installed. Run: pip install pdfplumber")

        docs = []
        rel_path = metadata.get('relative_path', Path(file_path).name)

        with pdfplumber.open(file_path) as pdf:
            full_text = ""
            for page in pdf.pages:
                text = page.extract_text()
                if text:
                    full_text += text + "\n\n"

        if not full_text.strip():
            return []

        chunks = _split_paragraphs(full_text)
        for i, chunk in enumerate(chunks):
            doc_id = self._generate_doc_id(file_path, i)
            docs.append({
                "id": doc_id,
                "text": chunk,
                "metadata": {
                    "source": f"file/{rel_path}",
                    "type": metadata.get("type", "general"),
                    "chunk_idx": i,
                    "file": rel_path,
                    **metadata
                },
            })
        return docs

    def _process_docx_file(self, file_path: str, metadata: Dict) -> List[Dict[str, Any]]:
        # 需要安装 python-docx
        try:
            from docx import Document
        except ImportError:
            raise ImportError("python-docx not installed. Run: pip install python-docx")

        docs = []
        rel_path = metadata.get('relative_path', Path(file_path).name)

        doc = Document(file_path)
        full_text = "\n".join([p.text for p in doc.paragraphs if p.text.strip()])

        if not full_text.strip():
            return []

        chunks = _split_paragraphs(full_text)
        for i, chunk in enumerate(chunks):
            doc_id = self._generate_doc_id(file_path, i)
            docs.append({
                "id": doc_id,
                "text": chunk,
                "metadata": {
                    "source": f"file/{rel_path}",
                    "type": metadata.get("type", "general"),
                    "chunk_idx": i,
                    "file": rel_path,
                    **metadata
                },
            })
        return docs

    def _generate_doc_id(self, file_path: str, chunk_idx: int) -> str:
        """生成稳定的文档ID"""
        content = f"{file_path}:{chunk_idx}"
        return f"doc:{hashlib.md5(content.encode()).hexdigest()[:12]}:{chunk_idx}"


class KnowledgeImporter:
    """知识库导入器"""

    def __init__(self, db_session):
        self.storage = StorageService(db_session)
        self.processor = DocumentProcessor(db_session)
        self.vector_store = LocalVectorStore(settings.RAG_PERSIST_DIR, settings.RAG_EMBED_MODEL)

    def import_from_directory(
        self,
        directory: str,
        category: str = "general",
        crop: str = "",
        pest_disease: str = "",
        source: str = "",
        created_by: str = None,
    ) -> Dict[str, Any]:
        """从目录批量导入知识"""
        results = {
            "total_files": 0,
            "successful": 0,
            "failed": 0,
            "errors": [],
            "knowledge_ids": []
        }

        dir_path = Path(directory)
        if not dir_path.exists():
            results["errors"].append(f"Directory not found: {directory}")
            return results

        for file_path in dir_path.rglob("*"):
            if file_path.is_file() and file_path.suffix.lower() in DocumentProcessor.SUPPORTED_EXTENSIONS:
                results["total_files"] += 1
                try:
                    metadata = {
                        "type": category,
                        "crop": crop,
                        "pest_disease": pest_disease,
                        "source": source or str(file_path),
                        "relative_path": str(file_path.relative_to(dir_path)),
                    }
                    docs = self.processor.process_file(str(file_path), metadata)

                    if docs:
                        # 创建知识条目
                        knowledge = self.storage.create_knowledge(
                            title=file_path.stem,
                            content="\n\n".join([d["text"] for d in docs]),
                            category=category,
                            crop=crop,
                            pest_disease=pest_disease,
                            source=source or str(file_path),
                            created_by=created_by,
                            status="published"
                        )

                        # 存储chunks
                        for doc in docs:
                            self.storage.add_knowledge_chunk(
                                knowledge_id=knowledge.id,
                                chunk_index=doc["metadata"]["chunk_idx"],
                                content=doc["text"],
                                metadata=doc["metadata"]
                            )

                        # 添加到向量索引
                        self._add_to_vector_index(docs)

                        results["successful"] += 1
                        results["knowledge_ids"].append(knowledge.id)
                    else:
                        results["failed"] += 1
                        results["errors"].append(f"{file_path}: No content extracted")

                except Exception as e:
                    results["failed"] += 1
                    results["errors"].append(f"{file_path}: {str(e)}")

        return results

    def import_structured_data(
        self,
        data: List[Dict[str, Any]],
        created_by: str = None,
    ) -> Dict[str, Any]:
        """导入结构化数据"""
        results = {
            "total_items": len(data),
            "successful": 0,
            "failed": 0,
            "errors": [],
            "knowledge_ids": []
        }

        for idx, item in enumerate(data):
            try:
                # 验证必需字段
                if not item.get("content"):
                    results["failed"] += 1
                    results["errors"].append(f"Item {idx}: Missing content")
                    continue

                knowledge = self.storage.create_knowledge(
                    title=item.get("title", f"知识条目_{idx}"),
                    content=item["content"],
                    category=item.get("category", "general"),
                    crop=item.get("crop", ""),
                    pest_disease=item.get("pest_disease", ""),
                    source=item.get("source", ""),
                    source_url=item.get("source_url", ""),
                    author=item.get("author", ""),
                    status=item.get("status", "published"),
                    created_by=created_by,
                )

                # 分块存储
                chunks = _split_paragraphs(item["content"])
                for i, chunk in enumerate(chunks):
                    self.storage.add_knowledge_chunk(
                        knowledge_id=knowledge.id,
                        chunk_index=i,
                        content=chunk,
                        metadata={
                            "source": knowledge.source,
                            "type": knowledge.category,
                            "title": knowledge.title,
                            "crop": knowledge.crop,
                            "pest_disease": knowledge.pest_disease,
                        }
                    )

                # 添加到向量索引
                docs = [{
                    "id": f"kb:{knowledge.id}:{i}",
                    "text": chunk,
                    "metadata": {
                        "source": knowledge.source,
                        "type": knowledge.category,
                        "title": knowledge.title,
                        "crop": knowledge.crop,
                        "pest_disease": knowledge.pest_disease,
                    }
                } for i, chunk in enumerate(chunks)]
                self._add_to_vector_index(docs)

                results["successful"] += 1
                results["knowledge_ids"].append(knowledge.id)

            except Exception as e:
                results["failed"] += 1
                results["errors"].append(f"Item {idx}: {str(e)}")

        return results

    def _add_to_vector_index(self, docs: List[Dict[str, Any]]):
        """将文档添加到向量索引"""
        try:
            from sentence_transformers import SentenceTransformer
            model = SentenceTransformer(settings.RAG_EMBED_MODEL)
            model.max_seq_length = 512

            texts = [d["text"] for d in docs]
            embeddings = model.encode(texts, batch_size=64, show_progress_bar=False,
                                      normalize_embeddings=True, convert_to_numpy=True)

            self.vector_store.add(
                ids=[d["id"] for d in docs],
                documents=texts,
                metadatas=[d["metadata"] for d in docs],
                embeddings=embeddings,
            )
        except Exception as e:
            # 写入向量索引失败会让知识只进数据库、检索不到（静默退化），必须留痕。
            logger.warning("知识写入向量索引失败（该条目可能检索不到）: %s", e, exc_info=True)

    def update_knowledge(self, knowledge_id: str, updates: Dict[str, Any]) -> bool:
        """更新知识条目并同步向量索引"""
        knowledge = self.storage.get_knowledge(knowledge_id)
        if not knowledge:
            return False

        # 更新数据库
        updated = self.storage.update_knowledge(knowledge_id, **updates)
        if not updated:
            return False

        # 重新分块并更新向量索引
        if "content" in updates:
            # 删除旧chunks
            self.storage.delete_knowledge_chunks(knowledge_id)

            # 创建新chunks
            chunks = _split_paragraphs(updates["content"])
            docs = []
            for i, chunk in enumerate(chunks):
                self.storage.add_knowledge_chunk(
                    knowledge_id=knowledge_id,
                    chunk_index=i,
                    content=chunk,
                    metadata={
                        "source": updated.source,
                        "type": updated.category,
                        "title": updated.title,
                        "crop": updated.crop,
                        "pest_disease": updated.pest_disease,
                    }
                )
                docs.append({
                    "id": f"kb:{knowledge_id}:{i}",
                    "text": chunk,
                    "metadata": {
                        "source": updated.source,
                        "type": updated.category,
                        "title": updated.title,
                        "crop": updated.crop,
                        "pest_disease": updated.pest_disease,
                    }
                })

            # 更新向量索引 (需要重建或增量更新)
            self._add_to_vector_index(docs)

        return True