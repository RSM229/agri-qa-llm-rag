"""三方对比评测脚本的护栏测试。

历史缺陷（2026-10-28 修复前）：
1. 配置 B 用 retrieve() 返回 {"text","metadata","score"} 嵌套结构,而来源命中
   判定读 d["source"],导致 B 的 hit@1 恒为 0(指标静默失效);
2. hit@1 实际统计的是「任意一条命中」,即 hit@k,标签与含义不符;
3. 生成/judge 失败被 except 后 continue,失败样本不进分母,n 静默变小、指标虚高;
4. judge 失败回落到 keyword_judge 且幻觉恒为 False,系统性压低幻觉率;
5. 配置 C 硬编码 retrieve_with_rerank,与线上 retrieve_with_details(rerank=配置)
   + RAG_MIN_SCORE 过滤不一致;
6. citation_rate 判据含「【参考来源」,而提示词明确禁止输出该占位符。
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
for _p in (_ROOT, os.path.join(_ROOT, "backend")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from evaluation import comparison_eval as ce  # noqa: E402


class TestEndpointResolution(unittest.TestCase):
    def test_placeholder_key_is_rejected(self):
        # .env 里遗留的 CHANGE_ME 不应被当成有效密钥去发请求
        self.assertTrue(ce._looks_placeholder("CHANGE_ME"))
        self.assertTrue(ce._looks_placeholder("your_api_key_here"))
        self.assertTrue(ce._looks_placeholder("sk-xxx"))
        self.assertTrue(ce._looks_placeholder(""))
        self.assertTrue(ce._looks_placeholder(True and "short"))

    def test_real_key_is_accepted(self):
        self.assertFalse(ce._looks_placeholder("sk-0123456789abcdef0123456789abcdef"))


class TestCitationMetrics(unittest.TestCase):
    def test_cite_numbers_extracts_markers(self):
        self.assertEqual(ce._cite_numbers("用 [1] 和 [12] 号资料"), [1, 12])
        self.assertEqual(ce._cite_numbers("没有引用"), [])

    def test_reference_header_is_not_counted_as_citation(self):
        # 提示词要求不输出「参考来源」占位符,它不应被算作有效引用
        self.assertEqual(ce._cite_numbers("【参考来源】知识库"), [])

    def test_citation_validity_range(self):
        # 编号必须落在实际资料条数内,越界即无效引用
        self.assertEqual(ce._cite_numbers("见 [1][3]"), [1, 3])
        self.assertFalse(all(1 <= c <= 2 for c in ce._cite_numbers("见 [1][3]")))
        self.assertTrue(all(1 <= c <= 3 for c in ce._cite_numbers("见 [1][3]")))


class TestSpecificsDetection(unittest.TestCase):
    def test_dates_are_not_specifics(self):
        # 年份不是剂量,不能算作「无据具体数据」
        self.assertEqual(ce._specific_numbers("2021年3月发布的防控方案"), [])

    def test_dosage_is_detected(self):
        got = ce._specific_numbers("用 20% 吡虫啉 10 毫升兑水 15 公斤")
        self.assertIn(("20", "%"), got)
        self.assertIn(("10", "毫升"), got)

    def test_supported_specific_is_not_flagged(self):
        basis = "推荐 20% 吡虫啉可湿性粉剂"
        total, bad = ce._unsupported_specifics("可用 20% 吡虫啉", basis)
        self.assertEqual(total, 1)
        self.assertEqual(bad, 0)

    def test_unsupported_specific_is_flagged(self):
        # 资料只提到药名、未给剂量,模型补写 3000 倍液属于无据具体数据
        basis = "推荐 20% 吡虫啉可湿性粉剂"
        total, bad = ce._unsupported_specifics("可用 20% 吡虫啉 3000 倍液", basis)
        self.assertEqual(total, 2)
        self.assertEqual(bad, 1)

    def test_empty_basis_makes_metric_a_tautology(self):
        """恒等式陷阱: basis 不含数字时,凡出现数字必判"无据",bad 恒等于 total。

        这正是通用大模型组(A)的情形 —— 它不做检索,basis 只有 SYSTEM_GENERIC,
        不含任何数字。此时 100% 是口径的必然结果而非测量结论,不得当作
        "通用大模型编造了全部数据"来引用。
        """
        basis = ce.SYSTEM_GENERIC
        self.assertFalse(any(ch.isdigit() for ch in basis), "前提: A 组 basis 不含数字")
        for answer in ("可用 20% 吡虫啉 3000 倍液", "亩用 150 克", "病丛率达 20% 时施药"):
            total, bad = ce._unsupported_specifics(answer, basis)
            self.assertGreater(total, 0)
            self.assertEqual(bad, total, "basis 无数字时 bad 必然等于 total")


class TestUnsupportedSpecificsReporting(unittest.TestCase):
    """无据具体数据率在报告里的呈现:无检索配置必须标 None 而非 100%。"""

    def _report(self):
        stats = {
            m: {"n": 2, "accurate": 2, "hallucinated": 0, "cited": 2,
                "cited_valid": 2, "spec_total": 4, "spec_unsupported": 4,
                "hit1": 2, "hitk": 2, "retrievable": 2 if c["retrieve"] else 0,
                "empty": 0, "lat": 4.0}
            for m, c in ce.CONFIGS.items()
        }
        args = mock.Mock(qa_path="qa.jsonl", seed=42, max_tokens=1500,
                         disable_thinking=False, prompt_variant="auto")
        with mock.patch.object(ce, "_index_generation", return_value="idx-x"), \
                mock.patch.object(ce, "_now_iso", return_value="2026-10-29T00:00:00Z"):
            return ce._build_report(stats, args, "m", "j", "llm", 2)

    def test_no_retrieval_config_reports_none(self):
        rows = {r["config"]: r for r in self._report()["rows"]}
        self.assertFalse(ce.CONFIGS["A"]["retrieve"])
        self.assertIsNone(rows["A"]["unsupported_specifics"],
                          "A 组不检索,该指标是恒等式,必须为 None 而非 100%")

    def test_retrieval_configs_keep_percentage(self):
        rows = {r["config"]: r for r in self._report()["rows"]}
        for m in ("B", "C"):
            self.assertTrue(ce.CONFIGS[m]["retrieve"])
            self.assertEqual(rows[m]["unsupported_specifics"], 100.0, m)

    def test_meta_records_na_configs(self):
        self.assertEqual(self._report()["meta"]["unsupported_specifics_na"], ["A"])

    def test_md_explains_the_dash(self):
        """渲染出的说明必须解释 A 组为何是 —,否则读者会误读成"未统计"。"""
        md = "\n".join(ce._render_md(self._report()))
        self.assertIn("恒等式", md)
        self.assertIn("通用大模型组标注为 —", md)


class TestHitRank(unittest.TestCase):
    def test_top1_hit_returns_one(self):
        docs = [{"source": "concepts/稻瘟病.md"}, {"source": "concepts/纹枯病.md"}]
        self.assertEqual(ce._hit_rank(docs, ["concepts/稻瘟病.md"]), 1)

    def test_second_position_is_not_hit_at_one(self):
        # 核心断言:hit@1 只看第一条,不能拿「任意一条命中」冒充
        docs = [{"source": "concepts/纹枯病.md"}, {"source": "concepts/稻瘟病.md"}]
        self.assertEqual(ce._hit_rank(docs, ["concepts/稻瘟病.md"]), 2)

    def test_no_hit_returns_zero(self):
        docs = [{"source": "concepts/纹枯病.md"}]
        self.assertEqual(ce._hit_rank(docs, ["concepts/稻瘟病.md"]), 0)

    def test_nested_metadata_structure_is_invisible(self):
        # retrieve() 的嵌套结构取不到 source,正是旧实现 B 恒为 0 的原因;
        # 现在 B 统一走 retrieve_with_details,该结构不应再出现
        docs = [{"text": "x", "metadata": {"source": "concepts/稻瘟病.md"}, "score": 0.5}]
        self.assertEqual(ce._hit_rank(docs, ["concepts/稻瘟病.md"]), 0)

    def test_any_of_multiple_expected_sources_counts_as_hit(self):
        """自然集 20.5% 条目标注了多个同样有效的来源,命中任一即算命中。

        只读单字段 source 会系统性低估(实测 hit@1 62.39% vs 多来源 67.52%)。
        """
        docs = [{"source": "entities/赤眼蜂.md"}, {"source": "concepts/玉米螟.md"}]
        expected = ["concepts/玉米螟.md", "entities/赤眼蜂.md", "entities/夜蛾黑卵蜂.md"]
        # 第一条即命中 expected 中的赤眼蜂 → rank=1
        self.assertEqual(ce._hit_rank(docs, expected), 1)

    def test_only_secondary_expected_source_hit_still_counts(self):
        """命中 expected 中排第二的来源也应算命中(顺序无关)。"""
        docs = [{"source": "entities/夜蛾黑卵蜂.md"}]
        expected = ["concepts/玉米螟.md", "entities/夜蛾黑卵蜂.md"]
        self.assertEqual(ce._hit_rank(docs, expected), 1)

    def test_plain_string_must_not_be_iterated_as_chars(self):
        """防回退:传字符串会被逐字符迭代,导致永不命中(静默变 0)。

        调用方必须传 list;此断言锁住"传字符串不会碰巧通过"。
        """
        docs = [{"source": "concepts/稻瘟病.md"}]
        self.assertEqual(ce._hit_rank(docs, "concepts/稻瘟病.md"), 0)

    def test_empty_expected_returns_zero(self):
        docs = [{"source": "concepts/稻瘟病.md"}]
        self.assertEqual(ce._hit_rank(docs, []), 0)
        self.assertEqual(ce._hit_rank(docs, None), 0)


class TestJudgeParsing(unittest.TestCase):
    def test_yes_no_parsing(self):
        self.assertTrue(ce._parse_yes_no("是", "accurate"))
        self.assertFalse(ce._parse_yes_no("否（资料不足）", "accurate"))
        with self.assertRaises(ce.LLMRequestError):
            ce._parse_yes_no("不确定", "accurate")

    def test_judge_failure_raises_instead_of_silent_fallback(self):
        # 旧实现 except 后返回 (keyword_judge(...), False),把失败伪装成「无幻觉」
        with mock.patch.object(ce, "chat_completion", side_effect=ce.LLMRequestError("boom")):
            with self.assertRaises(ce.LLMRequestError):
                ce.llm_judge("http://x", "k", "m", "参考答案", "模型回答")

    def test_judge_non_json_raises(self):
        with mock.patch.object(ce, "chat_completion", return_value="我认为可以"):
            with self.assertRaises(ce.LLMRequestError):
                ce.llm_judge("http://x", "k", "m", "gt", "answer")


class TestRetrievalAlignment(unittest.TestCase):
    def test_config_c_uses_online_chain(self):
        """C 必须走 retrieve_with_details,并把 rerank 交给配置、阈值过滤照搬线上。"""
        docs = [{"source": "a.md", "text": "t", "score": 0.9},
                {"source": "b.md", "text": "t", "score": 0.05}]
        with mock.patch("app.services.rag.retriever.retrieve_with_details",
                        return_value=docs) as m, \
                mock.patch.object(ce.settings, "RAG_RERANK", False), \
                mock.patch.object(ce.settings, "RAG_MIN_SCORE", 0.2):
            got = ce._retrieve_docs("C", "稻瘟病怎么防")
        self.assertEqual(m.call_count, 1)
        self.assertFalse(m.call_args.kwargs["rerank"])
        # 低于 MIN_SCORE 的噪声必须被过滤,否则 prompt 里会塞进无关资料
        self.assertEqual([d["source"] for d in got], ["a.md"])

    def test_config_b_returns_flat_structure(self):
        """B 与 C 同结构,否则来源命中判定读不到 source。"""
        docs = [{"source": "a.md", "text": "t", "score": 0.9}]
        with mock.patch("app.services.rag.retriever.retrieve_with_details",
                        return_value=docs) as m:
            got = ce._retrieve_docs("B", "q")
        self.assertEqual(m.call_count, 1)
        self.assertIn("source", got[0])
        self.assertEqual(ce._hit_rank(got, ["a.md"]), 1)

    def test_config_a_does_not_retrieve(self):
        with mock.patch("app.services.rag.retriever.retrieve_with_details") as m:
            self.assertEqual(ce._retrieve_docs("A", "q"), [])
        m.assert_not_called()

    def test_config_c_keeps_domain_prompt_when_no_docs(self):
        """无资料时 C 仍要给垂域 system prompt(要求说明资料不足),旧实现直接不给。"""
        for mode in ("B", "C"):
            msgs = ce._build_messages(mode, "q", [])
            self.assertEqual(msgs[0]["role"], "system", mode)
            self.assertTrue(msgs[0]["content"].strip(), mode)


class TestAbortOnFailure(unittest.TestCase):
    def _run(self, chat_side_effect):
        tmp = tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8")
        tmp.write(json.dumps({"question": "稻瘟病怎么防治", "answer": "答",
                              "source": "concepts/稻瘟病.md"}, ensure_ascii=False) + "\n")
        tmp.close()
        args = mock.Mock(qa_path=tmp.name, sample=1, seed=42, max_tokens=64,
                         timeout=5.0, judge_model="", judge="llm", wiki_sources="")
        buf = io.StringIO()
        try:
            with mock.patch.object(ce, "load_source_alias", lambda *_a, **_k: None), \
                    mock.patch.object(ce, "_retrieve_docs", return_value=[]), \
                    mock.patch.object(ce, "chat_completion", side_effect=chat_side_effect), \
                    contextlib.redirect_stdout(buf):
                ce.evaluate(args, "http://x", "k", "m")
        finally:
            os.unlink(tmp.name)
        return buf.getvalue()

    def test_generation_failure_aborts(self):
        # 失败即中止:不允许 continue 跳过,否则失败样本被排除在分母外
        with self.assertRaises(SystemExit) as cm:
            self._run(ce.LLMRequestError("HTTP 401"))
        self.assertIn("中止", str(cm.exception))
        self.assertIn("HTTP 401", str(cm.exception))


class TestReportShape(unittest.TestCase):
    def _report(self, rows_stats):
        args = mock.Mock(qa_path="/x/qa.jsonl", sample=2, seed=1, max_tokens=512, judge="llm")
        return ce._build_report(rows_stats, args, "m", "m", "llm", 2)

    def test_empty_denominator_yields_none_not_zero(self):
        """分母为 0 时必须给 None(表格显示 —),不能报 0% 假装达标。"""
        stats = {k: {"n": 2, "accurate": 0, "hallucinated": 0, "cited": 0,
                     "cited_valid": 0, "spec_total": 0, "spec_unsupported": 0,
                     "hit1": 0, "hitk": 0, "retrievable": 0, "empty": 0,
                     "lat": 0.0} for k in ce.CONFIGS}
        rep = self._report(stats)
        row_a = next(r for r in rep["rows"] if r["config"] == "A")
        self.assertIsNone(row_a["hit@1"])
        self.assertIsNone(row_a["citation_validity"])
        self.assertIsNone(row_a["unsupported_specifics"])
        self.assertEqual(row_a["accuracy"], 0.0)

    def test_meta_records_caliber(self):
        """报告必须自带口径(索引代/重排/阈值),否则数字无法复核。"""
        stats = {k: {"n": 1, "accurate": 1, "hallucinated": 0, "cited": 1,
                     "cited_valid": 1, "spec_total": 1, "spec_unsupported": 0,
                     "hit1": 1, "hitk": 1, "retrievable": 1, "empty": 0,
                     "lat": 1.0} for k in ce.CONFIGS}
        meta = self._report(stats)["meta"]
        for key in ("rerank", "top_k", "min_score", "index_generation",
                    "generation_model", "judge_model"):
            self.assertIn(key, meta)
        self.assertEqual(meta["samples_requested"], 2)

    def test_markdown_renders_without_crash(self):
        stats = {k: {"n": 0, "accurate": 0, "hallucinated": 0, "cited": 0,
                     "cited_valid": 0, "spec_total": 0, "spec_unsupported": 0,
                     "hit1": 0, "hitk": 0, "retrievable": 0, "empty": 0,
                     "lat": 0.0} for k in ce.CONFIGS}
        md = "\n".join(ce._render_md(self._report(stats)))
        self.assertIn("三方对比实验报告", md)
        self.assertIn("引用编号有效率", md)


if __name__ == "__main__":
    unittest.main()
