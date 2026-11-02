"""Monthly collection -> compilation -> transactional DB sync -> validated index publication.

Run with backend/venv/Scripts/python.exe tools/update_agri_knowledge.py [--collect].
No --collect means only process files already on disk. Reports never contain DB credentials.
"""
from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sys
import traceback
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
os.chdir(ROOT / 'backend')
os.environ.setdefault('HF_HUB_OFFLINE', '1')
REPORTS = ROOT / 'docs/knowledge-maintenance'


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding='utf-8')
    os.replace(temp, path)


def collect():
    # Reuse the existing site adapters without changing original files under raw/.
    spec = importlib.util.spec_from_file_location('monthly_collector', ROOT / 'agri-wiki/raw/monthly_agri_check.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    errors = []
    for name in ('fetch_get', 'fetch_post'):
        original = getattr(module, name)
        def checked(*args, _original=original, **kwargs):
            result = _original(*args, **kwargs)
            if result is None:
                errors.append(str(args[0]))
            return result
        setattr(module, name, checked)
    original_list = module.gd_fetch_list
    def checked_list(*args, **kwargs):
        result = original_list(*args, **kwargs)
        if not result:
            errors.append('广东通知列表为空，需检查页面结构')
        return result
    module.gd_fetch_list = checked_list
    original_top = module.natesc_top_news
    def checked_top(*args, **kwargs):
        result = original_top(*args, **kwargs)
        if not result:
            errors.append('全国农技中心列表为空，需检查接口')
        return result
    module.natesc_top_news = checked_top
    added_n, existing_n = module.natesc_scan()
    added_g, existing_g = module.gd_scan()
    result = {'downloaded': len(added_n) + len(added_g), 'existing': len(existing_n) + len(existing_g), 'errors': errors}
    if errors:
        raise RuntimeError('采集未完整成功：' + json.dumps(result, ensure_ascii=False))
    return result


def validate_store(directory, expected):
    import numpy as np
    actual = [json.loads(line) for line in (directory / 'documents.jsonl').read_text(encoding='utf-8').splitlines() if line.strip()]
    vectors = np.load(directory / 'embeddings.npy')
    if actual != expected:
        raise ValueError('索引文档、元数据或顺序校验失败')
    if not actual or len({d['id'] for d in actual}) != len(actual):
        raise ValueError('索引为空或含重复ID')
    if vectors.ndim != 2 or vectors.shape[0] != len(actual) or not np.isfinite(vectors).all():
        raise ValueError('向量数量、维度或数值异常')
    norms = np.linalg.norm(vectors, axis=1)
    if not np.allclose(norms, 1.0, atol=0.01):
        raise ValueError('向量未正确归一化')
    return {'chunks': len(actual), 'pages': len({d['metadata']['file'] for d in actual}), 'shape': list(vectors.shape)}


def stage_index(directory, docs, previous):
    import numpy as np
    from app.services.rag.indexer import EMBED_MODEL, SentenceTransformer
    from app.services.rag.vector_store import LocalVectorStore
    old = LocalVectorStore(str(previous), EMBED_MODEL)
    by_text = {d['text']: i for i, d in enumerate(old._docs)} if old._vectors is not None and len(old._vectors) == len(old._docs) else {}
    if old._vectors is not None and old._vectors.shape[1] != 768:
        by_text = {}
    missing = [i for i, d in enumerate(docs) if d['text'] not in by_text]
    if missing:
        model = SentenceTransformer(EMBED_MODEL)
        model.max_seq_length = 512
        encoded = model.encode([docs[i]['text'] for i in missing], batch_size=32,
                               normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=True)
    else:
        encoded = []
    new = dict(zip(missing, encoded))
    vectors = np.asarray([new[i] if i in new else old._vectors[by_text[d['text']]] for i, d in enumerate(docs)], dtype=np.float32)
    directory.mkdir(parents=True)
    (directory / 'documents.jsonl').write_text(''.join(json.dumps(d, ensure_ascii=False)+'\n' for d in docs), encoding='utf-8')
    np.save(directory / 'embeddings.npy', vectors)
    write_json(directory / 'embedding_model.json', {'embed_model': EMBED_MODEL})
    return {'encoded': len(missing), 'reused': len(docs)-len(missing), **validate_store(directory, docs)}


def run(do_collect=False):
    from compile_agri_sources import compile_sources, WIKI
    from sync_wiki_knowledge import sync, source_for
    from app.database import SessionLocal, engine
    from app.models.db_models import Knowledge, KnowledgeChunk
    from app.services.rag.indexer import DEFAULT_PERSIST_DIR, load_knowledge_docs
    from app.services.rag.vector_store import active_directory
    stamp = dt.datetime.now().strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:6]
    out = REPORTS / stamp
    out.mkdir(parents=True)
    report = {'run': stamp, 'started_at': dt.datetime.now().isoformat(), 'status': 'running'}
    write_json(REPORTS / 'latest.json', report)
    db = None
    try:
        if engine.dialect.name != 'mysql':
            raise RuntimeError('MySQL不可用，拒绝降级写入SQLite')
        if do_collect:
            report['collection'] = collect()
        shutil.copytree(WIKI, out / 'wiki-before')
        shutil.copy2(ROOT / 'agri-wiki/index.md', out / 'index-before.md')
        report['compilation'] = compile_sources()
        write_json(out / 'sources.json', report['compilation'])
        db = SessionLocal()
        old_rows = db.query(Knowledge).all()
        write_json(out / 'database-before.json', {
            'knowledge': [{c.name: getattr(r, c.key) for c in Knowledge.__table__.columns} for r in old_rows],
            'chunks': [{'id': r.id, 'knowledge_id': r.knowledge_id, 'chunk_index': r.chunk_index,
                        'content': r.content, 'meta': r.meta, 'embedding': r.embedding} for r in db.query(KnowledgeChunk).all()]})
        report['database_sync'] = sync(session=db)
        rows = db.query(Knowledge).all()
        by_source = {r.source: r for r in rows}
        files = [p for folder in ('concepts', 'entities', 'sources') for p in (WIKI / folder).glob('*.md')]
        mismatches = [str(p) for p in files if source_for(p) not in by_source or by_source[source_for(p)].content != p.read_text(encoding='utf-8').strip()]
        if mismatches:
            raise ValueError('数据库正文不一致：' + json.dumps(mismatches, ensure_ascii=False))
        report['database_check'] = {'wiki_pages': len(files), 'matched': len(files),
                                    'published': sum(r.status == 'published' for r in rows),
                                    'draft': sum(r.status == 'draft' for r in rows)}
        docs = load_knowledge_docs(str(WIKI))
        # Respect manually retained draft/archived state, even for legacy pages.
        docs = [d for d in docs if by_source.get('agri-wiki/wiki/'+d['metadata']['file']) and
                by_source['agri-wiki/wiki/'+d['metadata']['file']].status == 'published']
        base = Path(DEFAULT_PERSIST_DIR)
        previous = Path(active_directory(str(base)))
        report['previous_index'] = str(previous)
        staged = base / 'generations' / stamp
        report['index_check'] = stage_index(staged, docs, previous)
        # No publication occurs until the complete replacement is validated.
        db.commit()
        write_json(base / 'current.json', {'generation': stamp})
        report['active_check'] = validate_store(Path(active_directory(str(base))), docs)
        report['status'] = 'success_with_review' if report['compilation']['review'] else 'success'
    except Exception as exc:
        if db is not None:
            db.rollback()
        report['status'] = 'failed'
        # Keep diagnostics local; never serialize a connection URL or SQL parameters.
        report['error_type'] = type(exc).__name__
        report['error'] = str(exc) if isinstance(exc, (RuntimeError, ValueError)) else '执行异常，参见本次控制台日志；未发布未验证索引'
        traceback.print_exc()
    finally:
        if db is not None:
            db.close()
        report['finished_at'] = dt.datetime.now().isoformat()
        write_json(out / 'report.json', report)
        write_json(REPORTS / 'latest.json', report)
        with (ROOT / 'agri-wiki/log.md').open('a', encoding='utf-8') as f:
            f.write(f'\n## {report["finished_at"]} 资料整理与同步\n\n- 状态：{report["status"]}\n- 完整报告：`docs/knowledge-maintenance/{stamp}/report.json`\n')
    print(json.dumps({k: v for k, v in report.items() if k != 'compilation'}, ensure_ascii=False, indent=2))
    return 1 if report['status'] == 'failed' else 0


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser()
    parser.add_argument('--collect', action='store_true')
    args = parser.parse_args()
    # OS file locking is released even if the scheduled process is killed.
    import msvcrt
    REPORTS.mkdir(parents=True, exist_ok=True)
    with (REPORTS / 'update.lock').open('a+b') as lock:
        lock.seek(0)
        if not lock.read(1):
            lock.write(b'0'); lock.flush()
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            print('已有知识库更新任务在运行，本次退出。')
            sys.exit(2)
        try:
            code = run(args.collect)
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
        sys.exit(code)
