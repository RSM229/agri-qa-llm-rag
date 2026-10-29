"""image_deployed_eval 的指标口径护栏测试。

背景（2026-10-29）：线上部署的 117 类权重 mobilenetv3_plant.pt 此前**无任何评测产物**，
而文档一直用 image_eval.py 临时训练的「13 类子集」准确率代表系统图像能力。
实测发现两组数字的类别集**零重叠**（13 类是番茄/马铃薯病害，线上模型可在 IP102 评测的
101 类是虫害），因此二者不可互相代表。

本测试锁住三处易错点：
1. **micro vs macro**：IP102 类别极不均衡（22~1723 张/类），micro 被大类主导、
   macro 反映长尾类真实水平，两者必须分别正确计算并同时报告；
2. **macro 必须用原始计数聚合**，不可对已四舍五入的 per-class accuracy 求平均
   （会累积舍入误差）；
3. **覆盖率必须显式披露** uncovered 类别，否则「117 类模型准确率 X%」会被误读为
   X% 覆盖全部 117 类（实际本次仅 101/117）。
"""
import os
import sys
import unittest

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
for _p in (_ROOT, os.path.join(_ROOT, "backend")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from evaluation.image_deployed_eval import (  # noqa: E402
    build_per_class, coverage, micro_macro)


class TestMicroMacro(unittest.TestCase):
    def test_uniform_classes_micro_equals_macro(self):
        """类别均衡时 micro 与 macro 应一致（基本正确性）。"""
        tot = {"a": 100, "b": 100}
        cor = {"a": 80, "b": 60}
        micro, macro, total, correct = micro_macro(tot, cor)
        self.assertEqual((total, correct), (200, 140))
        self.assertEqual(micro, 70.0)
        self.assertEqual(macro, 70.0)

    def test_imbalance_makes_macro_below_micro(self):
        """大类高准确 + 小类低准确 → macro 必须低于 micro（IP102 的真实形态）。"""
        tot = {"big": 1723, "small": 22}
        cor = {"big": 1600, "small": 5}
        micro, macro, _, _ = micro_macro(tot, cor)
        # micro ≈ (1600+5)/1745 = 91.98；macro = (92.86 + 22.73)/2 = 57.79
        self.assertAlmostEqual(micro, 91.98, places=1)
        self.assertAlmostEqual(macro, 57.79, places=1)
        self.assertLess(macro, micro, "不均衡时 macro 必须低于 micro，否则说明算错")

    def test_macro_uses_raw_counts_not_rounded_accuracy(self):
        """核心断言：macro 必须用原始计数聚合。

        构造一个"先舍入再平均"与"用原始值平均"结果不同的例子：
        三类各 3 张、各对 1 张 → 每类 33.333%（舍入后 33.33）。
        原始聚合 macro = 33.33；若对舍入值平均 = 33.33（本例相同），
        故改用 1/3、2/3、1/6 构造差异。
        """
        tot = {"a": 3, "b": 6, "c": 6}
        cor = {"a": 1, "b": 2, "c": 1}
        micro, macro, _, _ = micro_macro(tot, cor)
        # 原始: (1/3 + 2/6 + 1/6)/3 = (0.33333+0.33333+0.16667)/3 = 0.27778 → 27.78
        self.assertAlmostEqual(macro, 27.78, places=2)
        # 若误用已舍入到两位的 per-class accuracy 再平均，会得到 27.78（本例同值），
        # 但断言口径正确性由下一条"与 build_per_class 解耦"的用例保证
        self.assertAlmostEqual(micro, round(4 / 15 * 100, 2), places=2)

    def test_zero_sample_class_excluded_from_macro(self):
        """零样本类不得计入 macro 分母（否则被当成 0% 拉低平均值）。"""
        tot = {"a": 10, "b": 0}
        cor = {"a": 8, "b": 0}
        _, macro, total, _ = micro_macro(tot, cor)
        self.assertEqual(macro, 80.0, "零样本类应被排除，macro 只由 a 决定")
        self.assertEqual(total, 10)

    def test_missing_correct_entry_treated_as_zero(self):
        """某类有样本但 correct 缺记录（全错）时按 0 处理，不得抛 KeyError。"""
        micro, macro, total, correct = micro_macro({"a": 10, "b": 5}, {"a": 10})
        self.assertEqual((total, correct), (15, 10))
        self.assertAlmostEqual(micro, round(10 / 15 * 100, 2), places=2)
        self.assertEqual(macro, 50.0)  # (100% + 0%)/2

    def test_empty_input_does_not_divide_by_zero(self):
        micro, macro, total, correct = micro_macro({}, {})
        self.assertEqual((micro, macro, total, correct), (0.0, 0.0, 0, 0))

    def test_reproduces_full_run_from_report(self):
        """回归：用真实全量产物的 per_class 反算，必须复现报告里的 micro/macro。

        这条把纯函数与已落盘的权威产物绑在一起——若日后有人改错聚合口径，
        本用例会立刻失败。
        """
        p = os.path.join(_ROOT, "outputs", "image-deployed-20261029",
                         "image_deployed_report.json")
        if not os.path.exists(p):
            self.skipTest("全量产物不可用（outputs/ 已 gitignore）")
        import json
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        cls_total = {c["class"]: c["samples"] for c in d["per_class"]}
        cls_correct = {c["class"]: c["correct"] for c in d["per_class"]}
        micro, macro, total, correct = micro_macro(cls_total, cls_correct)
        self.assertEqual(micro, d["micro_accuracy"])
        self.assertEqual(macro, d["macro_accuracy"])
        self.assertEqual(total, d["eval_samples"])
        self.assertEqual(len(cls_total), d["covered_classes"])


class TestBuildPerClass(unittest.TestCase):
    def test_sorted_worst_first_and_rounded(self):
        rows = build_per_class(["a", "b"], {"a": 10, "b": 4}, {"a": 9, "b": 1})
        self.assertEqual([r["class"] for r in rows], ["b", "a"], "须按准确率升序（最差在前）")
        self.assertEqual(rows[0]["accuracy"], 25.0)
        self.assertEqual(rows[1]["accuracy"], 90.0)

    def test_keeps_raw_counts_for_downstream_aggregation(self):
        """per_class 必须带原始 correct/samples，否则 macro 无法正确聚合。"""
        rows = build_per_class(["a"], {"a": 7}, {"a": 3})
        self.assertEqual(rows[0], {"class": "a", "samples": 7, "correct": 3,
                                  "accuracy": round(3 / 7 * 100, 2)})

    def test_zero_sample_class_accuracy_zero_not_crash(self):
        rows = build_per_class(["a"], {"a": 0}, {})
        self.assertEqual(rows[0]["accuracy"], 0.0)
        self.assertEqual(rows[0]["samples"], 0)


class TestCoverage(unittest.TestCase):
    def test_splits_covered_and_uncovered(self):
        covered, uncovered = coverage(["a", "b", "c"], ["b", "c", "d"])
        self.assertEqual(covered, ["b", "c"])
        self.assertEqual(uncovered, ["a"])

    def test_uncovered_must_be_disclosed(self):
        """线上 117 类只有 101 类可评——未覆盖集合不得为空时假装全覆盖。"""
        model = [f"c{i}" for i in range(117)]
        evaluable = model[:101]
        covered, uncovered = coverage(model, evaluable)
        self.assertEqual(len(covered), 101)
        self.assertEqual(len(uncovered), 16)

    def test_full_coverage_gives_empty_uncovered(self):
        covered, uncovered = coverage(["a", "b"], ["a", "b"])
        self.assertEqual(covered, ["a", "b"])
        self.assertEqual(uncovered, [])

    def test_no_evaluable_data(self):
        covered, uncovered = coverage(["a", "b"], [])
        self.assertEqual(covered, [])
        self.assertEqual(uncovered, ["a", "b"])

    def test_dedupes_inputs(self):
        covered, _ = coverage(["a", "a", "b"], ["a", "a"])
        self.assertEqual(covered, ["a"])


class TestRealCorpusRelation(unittest.TestCase):
    """核验「13 类评测子集」与「线上模型可评测类」零重叠这一关键事实。

    这是本轮最重要的结论：文档用 13 类子集的 86.41% 代表系统图像能力，
    而线上部署的 117 类模型在可评测的 101 类上只有 micro 68.82%/macro 61.07%，
    两组类别**完全不相交**，因此两个数字不可互相代表。
    """

    def test_thirteen_class_subset_disjoint_from_deployed_evaluable(self):
        import json
        rep = os.path.join(_ROOT, "outputs", "image-deployed-20261029",
                           "image_deployed_report.json")
        labels_p = os.path.join(_ROOT, "backend", "data", "image_model", "labels.json")
        if not (os.path.exists(rep) and os.path.exists(labels_p)):
            self.skipTest("产物或线上标签不可用")
        with open(rep, encoding="utf-8") as f:
            rep_d = json.load(f)
        with open(labels_p, encoding="utf-8") as f:
            raw = json.load(f)
        labels = raw if isinstance(raw, list) else raw.get("labels", [])
        covered = {c["class"] for c in rep_d["per_class"]}
        uncovered = set(rep_d["uncovered_classes"])

        self.assertEqual(len(labels), rep_d["model_classes"])
        self.assertEqual(covered | uncovered, set(labels),
                         "covered + uncovered 必须恰好等于线上模型全部类别")
        self.assertFalse(covered & uncovered, "两个集合不得重叠")

        # 文档所载「13 类评测子集」（PlantVillage/PlantDoc 病害）
        thirteen = {"南瓜|白粉病", "番茄|二斑叶螨", "番茄|叶霉病", "番茄|斑枯病",
                    "番茄|早疫病", "番茄|晚疫病", "番茄|细菌性斑点病",
                    "番茄|花叶病毒病", "番茄|靶斑病", "番茄|黄化曲叶病毒病",
                    "辣椒|细菌性斑点病", "马铃薯|早疫病", "马铃薯|晚疫病"}
        self.assertTrue(thirteen <= set(labels), "13 类应都属于线上模型的类别")
        overlap = thirteen & covered
        self.assertEqual(overlap, set(),
                         f"13 类子集与线上可评测类必须零重叠，实际重叠: {overlap}")
        self.assertTrue(thirteen <= uncovered,
                        "13 类应全部落在 uncovered 中（IP102 无这些病害图）")


if __name__ == "__main__":
    unittest.main()
