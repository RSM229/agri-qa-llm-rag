"""evaluation/common.py 的指标工具护栏测试。

2026-10-29 修复:cer() 空参考文本旧实现返回 0.0(满分),等于"没有标准答案
也算全对"——坏默认值会静默把缺陷伪装成好结果。现改为抛 ValueError,迫使
调用方显式过滤空参考。归一化(标点/大小写/小数点)一律不做,保持字符级严格比对。
"""
import os
import sys
import unittest

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
for _p in (_ROOT, os.path.join(_ROOT, "backend")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from evaluation.common import cer, wer, _edit_distance, hit_rate, overall_accuracy  # noqa: E402


class TestEditDistance(unittest.TestCase):
    def test_known_cases(self):
        for a, b, exp in [("abc", "abc", 0), ("abc", "abd", 1), ("abc", "ab", 1),
                          ("abc", "abcd", 1), ("", "abc", 3), ("abc", "", 3),
                          ("kitten", "sitting", 3)]:
            with self.subTest(a=a, b=b):
                self.assertEqual(_edit_distance(a, b), exp)


class TestCER(unittest.TestCase):
    def test_identical_is_zero(self):
        self.assertEqual(cer("稻瘟病", "稻瘟病"), 0.0)

    def test_single_substitution(self):
        # 稻瘟病→稻瘟症:1 处替换 / 3 字
        self.assertAlmostEqual(cer("稻瘟病", "稻瘟症"), 1 / 3, places=3)

    def test_decimal_point_is_not_normalized_away(self):
        """红线:小数点不可当标点删——2.5%→25% 必须算作错误(4字里错1)。"""
        self.assertGreater(cer("用2.5%", "用25%"), 0)

    def test_punctuation_counts_as_error(self):
        """CER 是字符级严格比对,标点差异计入错误(不做归一化)。"""
        self.assertGreater(cer("稻瘟病。", "稻瘟病"), 0)

    def test_empty_reference_raises_not_silent_perfect(self):
        """核心断言:空参考必须抛异常,不得静默返回满分。"""
        with self.assertRaises(ValueError):
            cer("", "任意幻觉输出")
        with self.assertRaises(ValueError):
            cer("   ", "任意幻觉输出")

    def test_none_reference_raises(self):
        with self.assertRaises(ValueError):
            cer(None, "x")

    def test_empty_hypothesis_is_all_deletions(self):
        """参考非空、识别为空 = 全删,CER 应为 1.0(而非异常)。"""
        self.assertEqual(cer("稻瘟病", ""), 1.0)


class TestPercentHelpers(unittest.TestCase):
    def test_hit_rate_and_accuracy_zero_division(self):
        self.assertEqual(hit_rate(0, 0), 0.0)
        self.assertEqual(overall_accuracy(0, 0), 0.0)

    def test_hit_rate_normal(self):
        self.assertEqual(hit_rate(9, 10), 90.0)

    def test_overall_accuracy_normal(self):
        self.assertEqual(overall_accuracy(3, 4), 75.0)


if __name__ == "__main__":
    unittest.main()
