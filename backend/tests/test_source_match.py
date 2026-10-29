"""source_match 同源判定的护栏测试。

核心缺陷(2026-10-29 修复前): build_alias 用**抹掉 hash** 的 norm_source(文件名) 作 key,
而同一份资料的不同版本(如「全国农业气象周报」5 个期次)摘要页抹 hash 后同名,
在 dict 里互相覆盖、只留最后一个 → **多版本坍缩**,产生双向错判(均经真实数据实证):

  假阳性(高估 hit@k): 期望 07-27 那期,检索命中 07-06 的摘要页
    → 两者 key 都坍缩成 "全国农业气象周报2026-07-27" → 误判命中;
  假阴性(低估 hit@k): 期望 07-06 那期,检索命中 07-06 的摘要页
    → 该摘要页 key 被映射到 07-27 → 同源却不认。

修复: 双级映射 —— 精确级 `_ALIAS_EXACT`(带 hash 的文件名 → 它自己那份 raw,
实测 353 个 wiki/sources 来源中 333 个含 hash,故检索结果可精确回溯)
优先;宽泛级 `_ALIAS`(抹 hash)仅作回落,兼容 20 个文件名不带 hash 的摘要页
与 raw 原文本身。**本修复让映射更精确(各自映射到自己),不放宽任何同一性规则。**

影响面实测(干净 HEAD 基线 + 7927 索引):
  - 模板集 120 抽样: 修复前后 hit@k 逐位相同(90.83/94.17/97.5),0 条判定变化;
  - 全量扫描受影响的 107 条(气象周报/影响预报类): 两口径均 0.00% hit,
    因检索从未命中气象类摘要页(实际命中的是「农业农村部…气象防灾减灾通知」),
    坍缩未被触发 → 属**真实存在但未发生**的潜在缺陷,修复零副作用。
  - 权威数字 90.83/94.17/97.5 不变。
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
for _p in (_ROOT, os.path.join(_ROOT, "backend")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from evaluation import source_match as sm  # noqa: E402

SUMMARY_TMPL = ("---\n# {title}\n\n"
                "<!-- knowledge-meta: {{\"raw\": \"{raw}\", \"category\": \"source\"}} -->\n\n"
                "整理正文（保留原文数值）……\n")


class AliasFixtureMixin:
    """构造一组"同名多版本"摘要页,复现坍缩场景。"""

    def _make_wiki(self, specs):
        """specs: [(摘要页文件名, raw 路径)] → 返回临时 wiki/sources 目录。"""
        d = tempfile.mkdtemp(prefix="alias_fixture_")
        for fname, raw in specs:
            Path(d, fname).write_text(
                SUMMARY_TMPL.format(title=fname, raw=raw), encoding="utf-8")
        return d

    def tearDown(self):
        # 清空模块级缓存,避免污染其他测试模块
        sm._ALIAS.clear()
        sm._ALIAS_EXACT.clear()
        sm._ALIAS_COLLAPSE.clear()
        super().tearDown()


class TestMultiVersionNoCollapse(AliasFixtureMixin, unittest.TestCase):
    SPECS = [
        ("全国农业气象周报_acdceb1154_摘要.md", "raw/气象/全国农业气象周报_2026-07-06.md"),
        ("全国农业气象周报_68b8f4a7d2_摘要.md", "raw/气象/全国农业气象周报_2026-07-13.md"),
        ("全国农业气象周报_b481473c7b_摘要.md", "raw/气象/全国农业气象周报_2026-07-27.md"),
    ]

    def setUp(self):
        self.wiki = self._make_wiki(self.SPECS)
        sm.load_source_alias(self.wiki)

    def _sum(self, fname):
        return f"knowledge/wiki/sources/{fname}"

    def test_each_version_maps_to_its_own_raw(self):
        """核心:每份摘要页映射回它自己那一期,不再全部坍缩到同一期。"""
        mapping = {fname: sm.source_key(self._sum(fname))
                   for fname, _ in self.SPECS}
        self.assertEqual(len(set(mapping.values())), 3,
                         f"3 个期次应得到 3 个不同 key,实际: {sorted(mapping.values())}")
        # 各自映射到自己那一期(source_key 会抹掉下划线)
        self.assertEqual(mapping[self.SPECS[0][0]], "全国农业气象周报2026-07-06")
        self.assertEqual(mapping[self.SPECS[1][0]], "全国农业气象周报2026-07-13")
        self.assertEqual(mapping[self.SPECS[2][0]], "全国农业气象周报2026-07-27")

    def test_false_positive_eliminated(self):
        """假阳性:期望 07-27,检索命中 07-06 的摘要页 → 必须判否。"""
        expected = "agri-wiki/raw/气象/全国农业气象周报_2026-07-27.md"
        wrong_hit = self._sum(self.SPECS[0][0])   # 07-06 那期的摘要页
        self.assertFalse(sm.match_any(expected, [wrong_hit]),
                         "命中别的期次不得判为命中(修复前因坍缩会误判 True)")

    def test_true_positive_preserved(self):
        """真阳性:期望 07-27,检索命中 07-27 自己的摘要页 → 必须判是。

        这一条防止"修复过头":精确化不得破坏原本正确的 raw↔摘要页同源识别。
        """
        expected = "agri-wiki/raw/气象/全国农业气象周报_2026-07-27.md"
        right_hit = self._sum(self.SPECS[2][0])
        self.assertTrue(sm.match_any(expected, [right_hit]))

    def test_false_negative_eliminated(self):
        """假阴性:期望 07-06,检索命中 07-06 自己的摘要页 → 必须判是。"""
        expected = "agri-wiki/raw/气象/全国农业气象周报_2026-07-06.md"
        right_hit = self._sum(self.SPECS[0][0])
        self.assertTrue(sm.match_any(expected, [right_hit]),
                       "修复前该摘要页被映射到 07-27,导致同源不认")

    def test_hit_at_window_still_respected(self):
        expected = "agri-wiki/raw/气象/全国农业气象周报_2026-07-27.md"
        ranked = ["knowledge/raw/别的.md", "knowledge/raw/又别的.md",
                  self._sum(self.SPECS[2][0])]
        self.assertFalse(sm.hit_at(expected, ranked, k=2))
        self.assertTrue(sm.hit_at(expected, ranked, k=3))

    def test_collapse_diagnostic_detects_group(self):
        """诊断必须能检出坍缩组,否则入口打印形同虚设。"""
        coll = sm.alias_collisions()
        self.assertIn("全国农业气象周报", coll)
        self.assertEqual(coll["全国农业气象周报"], 3)


class TestLooseFallback(AliasFixtureMixin, unittest.TestCase):
    """精确级查不到时必须回落到宽泛级,兼容不带 hash 的摘要页与 raw 原文。"""

    def setUp(self):
        self.wiki = self._make_wiki([
            # 21 个真实摘要页文件名不含 hash,只能走宽泛级
            ("GBIF全球生物多样性信息平台_摘要.md", "raw/生物多样性/GBIF全球生物多样性信息平台.md"),
            ("2021年草地贪夜蛾防控技术方案_摘要.md", "raw/虫害/2021年草地贪夜蛾防控技术方案.md"),
        ])
        sm.load_source_alias(self.wiki)

    def test_no_hash_summary_page_still_maps(self):
        got = sm.source_key("knowledge/wiki/sources/GBIF全球生物多样性信息平台_摘要.md")
        self.assertEqual(got, "GBIF全球生物多样性信息平台")

    def test_raw_matches_its_no_hash_summary(self):
        self.assertTrue(sm.match_any(
            "agri-wiki/raw/生物多样性/GBIF全球生物多样性信息平台.md",
            ["knowledge/wiki/sources/GBIF全球生物多样性信息平台_摘要.md"]))

    def test_raw_maps_to_itself(self):
        """raw 原文本身不在 alias 里,应保持自身名(抹空白/下划线)。"""
        self.assertEqual(
            sm.source_key("agri-wiki/raw/虫害/2021年草地贪夜蛾防控技术方案.md"),
            "2021年草地贪夜蛾防控技术方案")

    def test_no_collapse_reported_for_distinct_names(self):
        self.assertEqual(sm.alias_collisions(), {})


class TestUnderscoreSpaceEquivalence(AliasFixtureMixin, unittest.TestCase):
    """空格↔下划线仍须判同源(摘要页文件名会把空格写成下划线)。"""

    def setUp(self):
        self.wiki = self._make_wiki([
            ("河南_抓好病虫害防治_夯实小麦丰产基础_摘要.md",
             "raw/新闻/河南 抓好病虫害防治 夯实小麦丰产基础.md"),
        ])
        sm.load_source_alias(self.wiki)

    def test_space_and_underscore_match(self):
        self.assertTrue(sm.match_any(
            "agri-wiki/raw/新闻/河南 抓好病虫害防治 夯实小麦丰产基础.md",
            ["knowledge/wiki/sources/河南_抓好病虫害防治_夯实小麦丰产基础_摘要.md"]))


class TestEdgeCases(unittest.TestCase):
    def test_empty_and_none_inputs(self):
        self.assertEqual(sm.stem(""), "")
        self.assertEqual(sm.norm_source(None), "")
        self.assertEqual(sm.source_key(None), "")
        self.assertFalse(sm.match_any("", ["a.md"]))
        self.assertFalse(sm.match_any("a.md", []))

    def test_match_any_requires_nonempty_expected(self):
        sm._ALIAS.clear()
        self.assertFalse(sm.match_any("", ["x.md"]))

    def test_real_corpus_collapse_is_four_groups(self):
        """真实语料回归:坍缩组恰为 4 组,精确级须把它们全部区分开。"""
        wiki = os.path.join(_ROOT, "agri-wiki", "wiki", "sources")
        if not os.path.isdir(wiki):
            self.skipTest("真实语料不可用")
        try:
            sm.load_source_alias(wiki)
            coll = sm.alias_collisions()
            self.assertEqual(set(coll.keys()), {
                "全国农业气象周报",
                "全国农业气象影响预报与评估",
                "河南 抓好病虫害防治 夯实小麦丰产基础",
                "财政部 农业部关于印发《中央财政农作物病虫害防治补助资金管理暂行办法》的通知",
            }, "坍缩组集合变化说明语料已更新,需重新核查影响面")
            self.assertEqual(coll["全国农业气象周报"], 5)
            self.assertEqual(coll["全国农业气象影响预报与评估"], 4)
            # 周报 5 个期次必须得到 5 个不同 key
            weeks = sorted(k for k in sm._ALIAS_EXACT if k.startswith("全国农业气象周报_"))
            keys = {sm.source_key(f"knowledge/wiki/sources/{w}.md") for w in weeks}
            self.assertEqual(len(keys), len(weeks),
                             f"精确级未能区分全部期次: {len(keys)}/{len(weeks)}")
        finally:
            sm._ALIAS.clear()
            sm._ALIAS_EXACT.clear()
            sm._ALIAS_COLLAPSE.clear()


if __name__ == "__main__":
    unittest.main()
