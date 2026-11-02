"""Scoped container import with backup and idempotency verification."""
import importlib.util
import json
import os
from pathlib import Path

os.environ['KNOWLEDGE_BACKEND_DIR'] = '/app'
root = Path(os.environ.get('KNOWLEDGE_BUNDLE_DIR', '/tmp/knowledge-quality'))
os.environ['KNOWLEDGE_WIKI_DIR'] = str(root / 'wiki')
spec = importlib.util.spec_from_file_location('wiki_sync', root / 'sync_wiki_knowledge.py')
sync_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sync_module)
from app.database import engine, SessionLocal
from app.models.db_models import Knowledge, KnowledgeChunk, KnowledgeVersion

assert engine.dialect.name == 'mysql', 'Refuse unexpected database'
manifest = json.loads((root / 'manifest.json').read_text(encoding='utf-8'))
paths = [sync_module.WIKI_DIR / entry['path'] for entry in manifest]
with SessionLocal() as db:
    backup = {model.__tablename__: [
        {column.name: getattr(row, column.name) for column in model.__table__.columns}
        for row in db.query(model).all()]
        for model in (Knowledge, KnowledgeChunk, KnowledgeVersion)}
    if not (root / 'database-backup.json').exists():
        (root / 'database-backup.json').write_text(json.dumps(backup, ensure_ascii=False, default=str), encoding='utf-8')
    before = db.query(Knowledge).count()
    first = sync_module.sync(db, selected_paths=paths)
    second = sync_module.sync(db, selected_paths=paths)
    assert second['unchanged'] == len(paths) and second['created'] == second['updated'] == 0
    checks = []
    for item in manifest:
        source = 'agri-wiki/wiki/' + item['path']
        rows = db.query(Knowledge).filter(Knowledge.source == source).all()
        assert len(rows) == 1
        row = rows[0]
        assert row.category == item['category'] and row.crop == item.get('crop', '水稻')
        assert row.status == 'published' and row.source_url == item['source_url']
        assert db.query(Knowledge).filter(Knowledge.status == 'published', Knowledge.title.ilike('%' + item['title'] + '%')).count() >= 1
        checks.append({'title': row.title, 'category': row.category, 'searchable': True, 'source_url': row.source_url})
    report = {'before': before, 'after': db.query(Knowledge).count(),
              'published': db.query(Knowledge).filter(Knowledge.status == 'published').count(),
              'first_sync': first, 'second_sync': second, 'checks': checks}
    db.commit()
    (root / 'verification.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False))
