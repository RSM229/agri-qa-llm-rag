"""向量化后端可用性的回归测试。

对应故障（2026-10-28 实测）：镜像里既没有 `datasets` 也没有 `sentence-transformers`
的安装层，运行时靠手工 pip 装进去。缺 `datasets` 时 `sentence_transformers` 在
`model_card.py` 顶层就 `from datasets import Dataset` 失败，整包导入不成功，
`retriever.SentenceTransformer` 被置为 None，于是：

1. 任何检索都抛 `ImportError("sentence-transformers not installed")`——这条消息
   把人引向"没装向量库"，而真实原因是缺 `datasets`，属于误导性报错；
2. 异常被 `_rag_retrieve` 吞掉，退化为无资料来源的纯大模型回答；
3. `/api/health` 只探测索引文件，仍报 `index_loaded=true`，形成"健康但不可用"。

本测试锁住两点：报错要带上真实原因；health 要能单独反映 embedding 后端是否可用。
"""
import unittest
from unittest.mock import patch

from app.services.rag import retriever


class EmbedderStatusTest(unittest.TestCase):
    """embedder_status() 必须不加载模型就能判断 import 是否成功。"""

    def test_reports_unavailable_with_underlying_reason(self):
        with patch.object(retriever, "SentenceTransformer", None), patch.object(
            retriever,
            "_EMBED_IMPORT_ERROR",
            "ImportError: cannot import name 'Dataset' from 'datasets'",
        ):
            ok, reason = retriever.embedder_status()

        self.assertFalse(ok)
        # 关键：原因里要保留 datasets 这条线索，否则排查会被误导成"没装向量库"
        self.assertIn("datasets", reason)

    def test_reports_unavailable_without_reason(self):
        with patch.object(retriever, "SentenceTransformer", None), patch.object(
            retriever, "_EMBED_IMPORT_ERROR", ""
        ):
            ok, reason = retriever.embedder_status()

        self.assertFalse(ok)
        self.assertTrue(reason)  # 兜底文案，不能是空串

    def test_reports_available_when_import_succeeded(self):
        class _Dummy:  # 只要不是 None 即视为可用
            pass

        with patch.object(retriever, "SentenceTransformer", _Dummy):
            ok, reason = retriever.embedder_status()

        self.assertTrue(ok)
        self.assertEqual(reason, "")


class GetStoreErrorMessageTest(unittest.TestCase):
    """get_store 的 ImportError 必须指向真实原因，而不是笼统的 "not installed"。"""

    def test_error_message_carries_import_failure_detail(self):
        with patch.object(retriever, "SentenceTransformer", None), patch.object(
            retriever,
            "_EMBED_IMPORT_ERROR",
            "ImportError: cannot import name 'Dataset' from 'datasets'",
        ), patch.dict(retriever._retriever_cache, {}, clear=True):
            with self.assertRaises(ImportError) as ctx:
                retriever.get_store(persist_dir="/tmp/does-not-matter")

        msg = str(ctx.exception)
        self.assertIn("datasets", msg)
        self.assertIn("Dataset", msg)

    def test_error_message_mentions_missing_package_when_no_detail(self):
        with patch.object(retriever, "SentenceTransformer", None), patch.object(
            retriever, "_EMBED_IMPORT_ERROR", ""
        ), patch.dict(retriever._retriever_cache, {}, clear=True):
            with self.assertRaises(ImportError) as ctx:
                retriever.get_store(persist_dir="/tmp/does-not-matter")

        self.assertIn("sentence-transformers", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
