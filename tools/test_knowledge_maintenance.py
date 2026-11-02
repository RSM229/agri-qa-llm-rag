"""Offline regressions for ingestion policy, temporal retrieval, and staged publication."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
from compile_agri_sources import parse_source, policy
from update_agri_knowledge import validate_store, write_json
from app.services.rag.indexer import load_knowledge_docs
from app.services.rag.vector_store import LocalVectorStore, active_directory
import numpy as np


class MaintenanceTests(unittest.TestCase):
    def test_policies(self):
        self.assertEqual(policy('2021年稻飞虱发生趋势预报'), 'historical')
        self.assertEqual(policy('农药拟批准登记产品公示'), 'archive')
        self.assertEqual(policy('小麦病虫害防控技术方案'), 'technical')

    def test_preserve_numbers_and_quarantine_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'test.md'
            p.write_text('# 防治\n- 原文链接：https://example.org/article/1\n\n---\n\n每亩用量5～10克，温度25℃。\n' * 8, encoding='utf-8')
            self.assertIn('5～10克', parse_source(p)['body'])
            p.write_text('# 技术\n- 原文链接：https://example.org/article/1\n\n正文无文字描述，已下载配图。', encoding='utf-8')
            self.assertTrue(parse_source(p)['reason'])

    def test_loader_excludes_draft_and_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, meta in [('draft', {'status':'draft'}), ('archive', {'policy':'archive'}), ('history', {'policy':'historical'})]:
                (root / (name+'.md')).write_text('# '+name+'\n<!-- knowledge-meta: '+json.dumps(meta)+' -->\n\n原始正文。', encoding='utf-8')
            docs = load_knowledge_docs(str(root))
            self.assertTrue(docs)
            self.assertEqual({d['metadata']['file'] for d in docs}, {'history.md'})
            self.assertTrue(all(d['metadata']['historical_only'] for d in docs))

    def test_history_filter_before_topk(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = LocalVectorStore(tmp, 'test')
            store.add(['old','tech'], ['历史虫情','防治知识'], [{'historical_only':True}, {}], [[1.,0.],[0.9,0.1]])
            self.assertEqual(store.query(np.array([1.,0.]), 1, allow_historical=False)[0]['text'], '防治知识')
            self.assertEqual(store.query(np.array([1.,0.]), 1, allow_historical=True)[0]['text'], '历史虫情')

    def test_corrupt_stage_keeps_active(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            old = base / 'generations/old'
            old.mkdir(parents=True)
            write_json(base / 'current.json', {'generation':'old'})
            new = base / 'generations/new'
            new.mkdir()
            doc = {'id':'1','text':'正文','metadata':{'file':'test.md'}}
            (new / 'documents.jsonl').write_text(json.dumps(doc)+'\n', encoding='utf-8')
            np.save(new / 'embeddings.npy', np.array([[float('nan'), 0.]]))
            with self.assertRaises(ValueError):
                validate_store(new, [doc])
            self.assertEqual(Path(active_directory(str(base))), old)


if __name__ == '__main__':
    unittest.main()
