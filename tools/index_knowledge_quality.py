"""Publish selected vetted wiki pages as an atomic incremental vector generation.

Run inside the backend container after copying the scoped manifest/wiki bundle.
Unrelated documents and their embeddings are preserved exactly.
"""
import hashlib
import json
import os
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, '/app')
import numpy as np
from sentence_transformers import SentenceTransformer
from app.services.rag import indexer
from app.services.rag.vector_store import active_directory
from app.database import SessionLocal
from app.models.db_models import Knowledge

ROOT = Path(os.environ.get('KNOWLEDGE_BUNDLE_DIR', '/tmp/knowledge-quality'))
BASE = Path('/app/data/vector_store')


def main():
    old_dir = Path(active_directory(str(BASE)))
    old_docs = [json.loads(line) for line in (old_dir / 'documents.jsonl').read_text(encoding='utf-8').splitlines() if line.strip()]
    old_vectors = np.load(old_dir / 'embeddings.npy')
    model_info = json.loads((old_dir / 'embedding_model.json').read_text())
    assert model_info['embed_model'] == indexer.EMBED_MODEL
    assert len(old_docs) == len(old_vectors) and np.isfinite(old_vectors).all()
    manifest = json.loads((ROOT / 'manifest.json').read_text(encoding='utf-8'))
    assert manifest and len({entry['path'] for entry in manifest}) == len(manifest)
    entries = {'knowledge/wiki/' + entry['path']: entry for entry in manifest}
    selected = {source for source, entry in entries.items() if not entry.get('metadata_only')}
    indexer._SOURCE_ROOT = str(ROOT)
    new_docs = indexer.load_knowledge_docs(ROOT / 'wiki')
    new_docs = [doc for doc in new_docs if doc['metadata']['source'] in selected]
    assert new_docs and {d['metadata']['source'] for d in new_docs} == selected
    assert all(d['metadata']['crop'] == entries[d['metadata']['source']].get('crop', '水稻') and d['metadata']['source_url'] for d in new_docs)
    assert all('knowledge-meta' not in d['text'] for d in new_docs)
    for doc in new_docs:
        doc['metadata']['source_year'] = entries[doc['metadata']['source']].get('source_year', 2026)
    with SessionLocal() as db:
        for doc in new_docs:
            source = 'agri-wiki/' + doc['metadata']['source'].removeprefix('knowledge/')
            record = db.query(Knowledge).filter(Knowledge.source == source).one()
            assert record.status == 'published' and record.source_url == doc['metadata']['source_url']
            doc['metadata']['knowledge_id'] = record.id
        metadata_updates = {}
        for source, entry in entries.items():
            if entry.get('metadata_only'):
                record = db.query(Knowledge).filter(Knowledge.source == 'agri-wiki/' + source.removeprefix('knowledge/')).one()
                assert record.status == 'published' and record.source_url == entry['source_url']
                metadata_updates[source] = {'source_url': record.source_url, 'source_urls': entry['source_urls'],
                                            'knowledge_id': record.id, 'crop': record.crop,
                                            'pest_disease': record.pest_disease, 'type': record.category}
    modified_metadata = 0
    for doc in old_docs:
        update = metadata_updates.get(doc['metadata'].get('source'))
        if update and any(doc['metadata'].get(key) != value for key, value in update.items()):
            doc['metadata'].update(update)
            modified_metadata += 1
    old_by_id = {d['id']: d for d in old_docs}
    if not modified_metadata and all(old_by_id.get(d['id']) == d for d in new_docs) and sum(d['metadata'].get('source') in selected for d in old_docs) == len(new_docs):
        print(json.dumps({'unchanged': True, 'total': len(old_docs)}, ensure_ascii=False))
        return
    keep = [i for i, d in enumerate(old_docs) if d['metadata'].get('source') not in selected]
    model = SentenceTransformer(indexer.EMBED_MODEL, local_files_only=True)
    model.max_seq_length = 512
    appended = model.encode([d['text'] for d in new_docs], normalize_embeddings=True, convert_to_numpy=True, batch_size=16)
    vectors = np.concatenate([old_vectors[keep], appended.astype(np.float32)], axis=0)
    docs = [old_docs[i] for i in keep] + new_docs
    assert vectors.shape == (len(docs), old_vectors.shape[1])
    assert np.isfinite(vectors).all() and len({d['id'] for d in docs}) == len(docs)
    assert np.allclose(np.linalg.norm(vectors, axis=1), 1, atol=1e-3)
    assert np.array_equal(vectors[:len(keep)], old_vectors[keep])
    generation = time.strftime('knowledge-%Y%m%d-%H%M%S-') + uuid.uuid4().hex[:8]
    stage = BASE / 'generations' / generation
    stage.mkdir(parents=True)
    np.save(stage / 'embeddings.npy', vectors)
    (stage / 'documents.jsonl').write_text(''.join(json.dumps(d, ensure_ascii=False) + '\n' for d in docs), encoding='utf-8')
    (stage / 'embedding_model.json').write_text(json.dumps(model_info), encoding='utf-8')
    assert len(np.load(stage / 'embeddings.npy')) == len(docs)
    pointer = BASE / 'current.json'
    old_pointer = pointer.read_text() if pointer.exists() else None
    report = {'before': len(old_docs), 'after': len(docs), 'appended_chunks': len(new_docs),
              'preserved_chunks': len(keep), 'replaced_chunks': len(old_docs)-len(keep),
              'updated_metadata_chunks': modified_metadata,
              'generation': generation, 'previous_directory': str(old_dir),
              'previous_pointer': old_pointer, 'unrelated_vectors_unchanged': True,
              'documents_sha256': hashlib.sha256((stage / 'documents.jsonl').read_bytes()).hexdigest()}
    (ROOT / 'incremental-index.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    # Reject concurrent publication; the old generation remains available for rollback.
    assert (pointer.read_text() if pointer.exists() else None) == old_pointer
    temp_pointer = BASE / f'current-{uuid.uuid4().hex}.tmp'
    temp_pointer.write_text(json.dumps({'generation': generation}), encoding='utf-8')
    os.replace(temp_pointer, pointer)
    print(json.dumps(report, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    lock = BASE / '.knowledge-quality.lock'
    descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        main()
    finally:
        os.close(descriptor)
        lock.unlink()
