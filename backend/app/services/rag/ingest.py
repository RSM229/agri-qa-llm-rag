"""文档处理和导入模块"""
import json
import hashlib
import re
from typing import List, Dict, Any
from pathlib import Path

from app.services.storage_service import StorageService
from app.services.rag.indexer import (
    _split_paragraphs,
    process_structured_item,
)
from app.config import settings

def import_directory(directory: str) -> Path:
    root = Path(settings.KNOWLEDGE_BASE_DIR).resolve()
    target = Path(directory).resolve()
    if not target.is_relative_to(root) or not target.is_dir():
        raise ValueError("只能导入知识暂存目录内的文件夹")
    return target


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
    """Import into the database; only an explicit rebuild publishes searchable content."""

    def __init__(self, db_session):
        self.storage = StorageService(db_session)
        self.processor = DocumentProcessor(db_session)

    def import_from_directory(self, directory, category="general", crop="", pest_disease="",
                              source="", created_by=None):
        result = {'total_files': 0, 'successful': 0, 'failed': 0, 'errors': [],
                  'skipped': 0, 'knowledge_ids': [], 'index_status': 'pending_rebuild'}
        directory = import_directory(directory)
        root = Path(settings.KNOWLEDGE_BASE_DIR).resolve()
        for path in directory.rglob('*'):
            if not path.is_file() or path.suffix.lower() not in DocumentProcessor.SUPPORTED_EXTENSIONS:
                continue
            result['total_files'] += 1
            try:
                if not path.resolve().is_relative_to(root):
                    raise ValueError('文件链接超出知识暂存目录，已拒绝')
                if path.suffix.lower() in ('.json', '.jsonl'):
                    text = path.read_text(encoding='utf-8-sig')
                    rows = ([json.loads(line) for line in text.splitlines() if line.strip()]
                            if path.suffix.lower() == '.jsonl' else json.loads(text))
                    rows = rows if isinstance(rows, list) else [rows]
                elif path.suffix.lower() in ('.md', '.txt'):
                    text = path.read_text(encoding='utf-8-sig')
                    if '<!-- rag:exclude -->' in text:
                        result['skipped'] += 1
                        continue
                    marker = re.search(r'<!-- knowledge-meta: (.*?) -->', text)
                    policy = json.loads(marker.group(1)) if marker else {}
                    rows = [{'title': path.stem, 'content': text, 'category': category,
                             'crop': crop, 'pest_disease': pest_disease,
                             'source': source or str(path), **policy}]
                else:
                    docs = self.processor.process_file(str(path))
                    rows = [{'title': path.stem, 'content': '\n\n'.join(d['text'] for d in docs),
                             'category': category, 'crop': crop, 'pest_disease': pest_disease,
                             'source': source or str(path)}]
                imported = self.import_structured_data(rows, created_by)
                result['knowledge_ids'].extend(imported['knowledge_ids'])
                if imported['failed']:
                    result['failed'] += 1
                    result['errors'].extend(imported['errors'])
                else:
                    result['successful'] += 1
            except Exception as exc:
                self.storage.db.rollback()
                result['failed'] += 1
                result['errors'].append(f'{path}: {exc}')
        return result

    def import_structured_data(self, data, created_by=None):
        from app.models.db_models import Knowledge
        result = {'total_items': len(data), 'successful': 0, 'failed': 0, 'errors': [],
                  'knowledge_ids': [], 'index_status': 'pending_rebuild', 'indexed': 0}
        for idx, item in enumerate(data):
            try:
                if not isinstance(item, dict) or not isinstance(item.get('content'), str) or not item['content'].strip():
                    raise ValueError('Missing content')
                status = item.get('status', 'published')
                if status not in ('draft', 'published', 'archived'):
                    raise ValueError('Invalid knowledge status')
                if item.get('policy') == 'archive':
                    status = 'archived'
                values = {key: item.get(key, '') for key in (
                    'crop', 'pest_disease', 'source', 'source_url', 'author')}
                values.update(title=item.get('title', f'知识条目_{idx}'), content=item['content'],
                              category=item.get('category', 'general'), status=status, created_by=created_by)
                # Retrying an identical import must not create duplicate knowledge rows.
                knowledge = self.storage.db.query(Knowledge).filter_by(**values).first()
                if knowledge is None:
                    knowledge = self.storage.create_knowledge(**values)
                result['knowledge_ids'].append(knowledge.id)
                result['successful'] += 1
            except Exception as exc:
                self.storage.db.rollback()
                result['failed'] += 1
                result['errors'].append(f'Item {idx}: {exc}')
        return result

    def update_knowledge(self, knowledge_id, updates):
        return bool(self.storage.update_knowledge(knowledge_id, **updates))
