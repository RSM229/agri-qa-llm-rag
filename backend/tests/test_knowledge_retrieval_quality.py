import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from app.services.rag.text_cleaning import clean_retrieval_text
from app.services.rag import indexer, retriever
from app.services.rag.prompt import should_retrieve
from app.routers.chat import rag_search, ChatMessage


class KnowledgeRetrievalQualityTests(unittest.TestCase):
    def test_cross_crop_search_does_not_filter_to_first_crop(self):
        """检索接口不做作物硬过滤：实体抽取只是提示，不是用户给定的显式过滤条件。

        背景（d6db74531 代码审查批次1）：原实现取 ``entities['crops'][0]`` 作为过滤条件，
        查「小麦纹枯病和水稻纹枯病」会只留下第一个作物；且早期文档没有结构化 crop
        标签时会被整批误杀，故整体移除过滤、改为直接按问题本身检索。
        本测试原先断言「单作物时应传 filter_metadata」，是该变更前��残留断言，
        现按当前有意设计更正——「多作物不被第一个作物过滤」这一核心保障仍然成立。
        """
        with patch('app.routers.chat.retrieve', return_value=[]) as search, \
             patch('app.routers.chat.settings.RAG_ENABLED', True):
            rag_search(ChatMessage(session_id='', content='小麦纹枯病和水稻纹枯病'), {}, None)
            self.assertIsNone(search.call_args.kwargs.get('filter_metadata'))
            rag_search(ChatMessage(session_id='', content='小麦纹枯病'), {}, None)
            self.assertIsNone(search.call_args.kwargs.get('filter_metadata'))

    def test_comparison_reserves_both_control_sections(self):
        def doc(name, section):
            return {'text': name + section, 'metadata': {'pest_disease': name, 'section': section}}
        ranked = [doc('二化螟', '注意事项'), doc('稻纵卷叶螟', '注意事项'),
                  doc('稻纵卷叶螟', '防控措施'), doc('二化螟', '防控措施')]
        result = retriever._cover_comparison_subjects('二化螟和稻纵卷叶螟分别如何防控？', ranked, 3)
        self.assertEqual({d['metadata']['pest_disease'] for d in result[:2]}, {'二化螟', '稻纵卷叶螟'})
        self.assertTrue(all(d['metadata']['section'] == '防控措施' for d in result[:2]))

    def test_short_agricultural_queries_retrieve_but_greetings_do_not(self):
        for query in ('纹枯病', '稻瘟病', '二化螟', '福寿螺', '水稻'):
            self.assertTrue(should_retrieve(query), query)
        for query in ('你好', '你好！', 'hi', '测试', '嗯', '哈哈'):
            self.assertFalse(should_retrieve(query), query)

    def test_named_subject_matches_combined_title_without_cross_disease_match(self):
        self.assertTrue(retriever._matches_named_subject('水稻纹枯病何时防治', {'crop': '水稻', 'pest_disease': '水稻纹枯病'}))
        self.assertTrue(retriever._matches_named_subject('穗腐病何时防治', {'crop': '水稻', 'pest_disease': '稻曲病和穗腐病'}))
        self.assertFalse(retriever._matches_named_subject('水稻立枯病何时防治', {'crop': '水稻', 'pest_disease': '水稻纹枯病'}))
        self.assertTrue(retriever._matches_named_subject('纹枯病', {'crop': '水稻', 'pest_disease': '水稻纹枯病'}))
        self.assertFalse(retriever._matches_named_subject('小麦纹枯病', {'crop': '水稻', 'pest_disease': '水稻纹枯病'}))
        self.assertTrue(retriever._matches_named_subject('玉米螟', {'crop': '玉米', 'pest_disease': '玉米螟'}))
        self.assertFalse(retriever._matches_named_subject('玉米桃蛀螟', {'crop': '玉米', 'pest_disease': '玉米螟'}))

    def test_html_cleaning_preserves_thresholds_and_removes_hidden_content(self):
        text = '<p style="color:red">病丛率20%；密度1—2头/平方米。</p><script>danger()</script><p>7—10天&amp;轮换</p>'
        clean = clean_retrieval_text(text)
        self.assertIn('病丛率20%；密度1—2头/平方米。', clean)
        self.assertIn('7—10天&轮换', clean)
        self.assertNotIn('danger', clean)
        self.assertNotIn('style=', clean)

    def test_fragment_cleaning_preserves_plain_comparisons_and_strips_comments(self):
        self.assertEqual(clean_retrieval_text('数量<20，比例>5%。'), '数量<20，比例>5%。')
        self.assertEqual(clean_retrieval_text('条件<!-- knowledge-meta: {} -->正文'), '条件正文')
        self.assertEqual(clean_retrieval_text('正文</p><p style="text-indent'), '正文')

    def test_indexer_carries_authoritative_crop_metadata(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / '纹枯病.md'
            path.write_text('# 水稻纹枯病\n\n<!-- knowledge-meta: {"category":"disease","crop":"水稻","pest_disease":"纹枯病","url":"https://example.test/source"} -->\n\n<p>病丛率达到20%时防控。</p>', encoding='utf-8')
            docs = indexer.load_knowledge_docs(folder)
        self.assertTrue(docs)
        self.assertEqual(docs[0]['metadata']['type'], 'disease')
        self.assertEqual(docs[0]['metadata']['crop'], '水稻')
        self.assertEqual(docs[0]['metadata']['source_url'], 'https://example.test/source')
        self.assertIn('20%', docs[0]['text'])
        self.assertNotIn('<p>', docs[0]['text'])

    def test_lexical_path_cannot_reintroduce_historical_forecast(self):
        docs = [
            {'text': '往年水稻病害预报', 'metadata': {'historical_only': True}},
            {'text': '<p>水稻病害防治措施</p>', 'metadata': {'title': '技术措施'}},
        ]
        store = SimpleNamespace(_docs=docs, count=lambda: len(docs))
        bm25 = SimpleNamespace(search=lambda query, top_k: [(0, 9), (1, 8)])
        with patch.object(retriever, 'get_store', return_value=(store, None)), \
             patch.object(retriever, '_vector_candidates', return_value=[]), \
             patch.object(retriever, '_get_bm25', return_value=bm25):
            current = retriever.retrieve('水稻病害', use_lexical=True)
            historical = retriever.retrieve('往年水稻病害', use_lexical=True)
        self.assertEqual(len(current), 1)
        self.assertEqual(current[0]['text'], '水稻病害防治措施')
        self.assertEqual(len(historical), 2)

    def test_year_specific_subject_preference_preserves_older_year_queries(self):
        docs = [
            {'text': '2026年水稻纹枯病20%', 'metadata': {'crop': '水稻', 'pest_disease': '水稻纹枯病', 'source_year': 2026}},
            {'text': '2023年水稻防治技术方案', 'metadata': {'source_year': 2023}},
        ]
        store = SimpleNamespace(_docs=docs, count=lambda: len(docs))
        bm25 = SimpleNamespace(search=lambda query, top_k: [(0, 9), (1, 8)])
        with patch.object(retriever, 'get_store', return_value=(store, None)), \
             patch.object(retriever, '_vector_candidates', return_value=[]), \
             patch.object(retriever, '_get_bm25', return_value=bm25):
            current = retriever.retrieve('2026年水稻纹枯病', use_lexical=True)
            older = retriever.retrieve('2023年水稻纹枯病', use_lexical=True)
        self.assertEqual(len(current), 1)
        self.assertEqual(len(older), 1)
        self.assertIn('2023年', older[0]['text'])

    def _raw_vs_named_subject_docs(self):
        """概念页（带 pest_disease）+ raw 原始情报页（不带 pest_disease）。

        真实场景：全库仅 1.9% 的块带 pest_disease 元数据且全部在 wiki 层，
        raw 层 3590 块一个都没有。
        """
        return [
            {'text': '小麦条锈病防控措施：病叶率0.5%—1%时用戊唑醇。',
             'metadata': {'crop': '小麦', 'pest_disease': '小麦条锈病',
                          'source': 'knowledge/wiki/concepts/小麦条锈病.md'}},
            {'text': '小麦条锈病防控全面展开：全国累计发病面积1000万亩以上。',
             'metadata': {'source': 'knowledge/raw/小麦条锈病/小麦条锈病防控全面展开.md'}},
        ]

    def _retrieve_with_docs(self, docs, query, top_k=5):
        store = SimpleNamespace(_docs=docs, count=lambda: len(docs))
        bm25 = SimpleNamespace(search=lambda q, top_k: [(0, 9), (1, 8)])
        with patch.object(retriever, 'get_store', return_value=(store, None)), \
             patch.object(retriever, '_vector_candidates', return_value=[]), \
             patch.object(retriever, '_get_bm25', return_value=bm25):
            return retriever.retrieve(query, top_k=top_k, use_lexical=True)

    def test_named_subject_soft_priority_keeps_raw_intelligence_in_pool(self):
        """命名主体优先必须是「软优先」，不能把 raw 原始情报整体剔除。

        2026-10-13 新增 35 个 concepts 页后，硬替换（merged = specific）导致
        候选池坍缩到只剩带 pest_disease 元数据的块，raw 情报全部出局，
        不 rerank 口径 hit@3 由 95.67% 掉到 92.67%（300 抽样，9 条退化全为此模式）。
        """
        docs = self._raw_vs_named_subject_docs()
        result = self._retrieve_with_docs(docs, '小麦条锈病防控全面展开是什么？')
        sources = [r['source'] for r in result]
        # 概念页仍排第一（保留「命名主体优先」的原设计意图）
        self.assertIn('concepts/小麦条锈病', sources[0])
        # raw 原始情报必须仍在 top-k 内，不被整体剔除
        self.assertTrue(any('raw/小麦条锈病/小麦条锈病防控全面展开' in s for s in sources),
                        f'raw 情报被命名主体硬替换剔除: {sources}')
        self.assertEqual(len(result), 2)

    def test_named_subject_hard_mode_is_reproducible_for_ab_regression(self):
        """RAG_NAMED_SUBJECT_MODE=hard 必须能精确复现旧行为，供 A/B 对照与回退。"""
        docs = self._raw_vs_named_subject_docs()
        with patch.object(retriever, '_NAMED_SUBJECT_MODE', 'hard'):
            result = self._retrieve_with_docs(docs, '小麦条锈病防控全面展开是什么？')
        self.assertEqual(len(result), 1)
        self.assertIn('concepts/小麦条锈病', result[0]['source'])

    def test_named_subject_none_mode_can_admit_cross_subject_noise(self):
        """RAG_NAMED_SUBJECT_MODE=none 会放进与 query 主体无关的通用页。

        这是不采用 none 作为默认值的依据：虽然 QA 集上 none 的 hit@1 略高
        （生产口径 90.0 vs 89.17），但那份优势依赖重排器兜底。
        2026-10-26 起重排已默认关闭（RAG_RERANK=false），没有重排兜底，
        因此 soft 的命名主体优先是防止跨主体污染的唯一防线，更不可退到 none。
        """
        docs = self._raw_vs_named_subject_docs() + [
            {'text': '植保无人机施药作业规范通用要求。',
             'metadata': {'source': 'knowledge/raw/植保技术方案/植保无人机作业规范.md'}},
        ]
        store = SimpleNamespace(_docs=docs, count=lambda: len(docs))
        # 三条都进召回池，且通用页词面分最高（模拟它会抢排序位）
        bm25 = SimpleNamespace(search=lambda q, top_k: [(2, 9), (0, 8), (1, 7)])

        def _run(mode):
            with patch.object(retriever, '_NAMED_SUBJECT_MODE', mode), \
                 patch.object(retriever, 'get_store', return_value=(store, None)), \
                 patch.object(retriever, '_vector_candidates', return_value=[]), \
                 patch.object(retriever, '_get_bm25', return_value=bm25):
                return retriever.retrieve('小麦条锈病防控全面展开是什么？', top_k=3,
                                          use_lexical=True)

        none_result = _run('none')
        soft_result = _run('soft')
        # none 模式：命名主体不参与排序，词面最高的无关通用页挤进 top-k
        self.assertIn('植保无人机作业规范', none_result[0]['source'])
        # soft 模式：命名主体（概念页）优先排前，无关通用页被挤出 top-2
        self.assertNotIn('植保无人机作业规范', soft_result[0]['source'])
        self.assertIn('concepts/小麦条锈病', soft_result[0]['source'])

    def test_rerank_defaults_to_off_after_2026_ablation(self):
        """重排默认关闭：2026-10-26 消融后的既定决策，不得无声改回。

        依据：117 条自然提问集上重排增益不显著（hit@1 +0.86, McNemar p=1.0），
        top3 用户口径 answer@3 纯向量反超（97.44 vs 95.73），延迟 16 倍
        （271ms -> 4494ms）。代码保留，RAG_RERANK=true 可随时回退。
        详见 outputs/natural-qa-评测报告-20261023.md。
        """
        from app.config import Settings
        self.assertFalse(Settings().RAG_RERANK)

    def test_min_score_does_not_kill_unreranked_results(self):
        """关闭重排后 score 语义变化（0.93~0.99 -> 0.49~0.77），MIN_SCORE 不得误杀。

        无重排时 score 是向量余弦/RRF 归一融合分；生产链路 chat.py 会按
        `score >= RAG_MIN_SCORE` 过滤。2026-10-26 探针实测（40 题）：
        无重排 score min=0.492、p10=0.610，全部存活、零误杀答案页。
        本测试锁住该安全边界：MIN_SCORE 必须显著低于无重排分数分布的下沿。
        """
        from app.config import Settings
        s = Settings()
        # 实测无重排分布 min=0.492 / p10=0.610，留足余量
        self.assertLessEqual(s.RAG_MIN_SCORE, 0.3,
                             'MIN_SCORE 超过 0.3 将逼近无重排分数下沿(0.492)，有误杀风险')
        # 过滤逻辑对典型无重排分数必须放行
        typical_unreranked = [0.492, 0.564, 0.612, 0.698, 0.726, 0.77]
        kept = [x for x in typical_unreranked if x >= s.RAG_MIN_SCORE]
        self.assertEqual(kept, typical_unreranked,
                         f'MIN_SCORE={s.RAG_MIN_SCORE} 误杀了无重排典型分数 {set(typical_unreranked) - set(kept)}')


if __name__ == '__main__':
    unittest.main()
