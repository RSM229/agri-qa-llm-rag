"""generate_report.py 的护栏测试:禁止自动覆盖人工维护的权威文档。

历史事故(2026-10-29 修复前):
  generate_report.py 直接 `open(EVALUATION_REPORT.md, "w")` 覆盖,而 run_all.py
  第 54 行无条件调用它。EVALUATION_REPORT.md 是人工维护的权威文档(红线口径清单、
  全量 117 条三方对比、作废数字存档说明、逐节口径注释),一旦被覆盖就退化成
  基于 reports/*.json 陈旧产物的 30 行简报。更糟的是 reports/qa_report.json
  仍是 2026-09-15 的泄漏索引时代产物(hit@1=92.67%,红线禁用数字),
  覆盖后会把作废数字写回权威文档。
"""
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from evaluation import generate_report as gr  # noqa: E402

MAIN_BODY = "# 系统评测报告\n\n> 红线:严禁引用 93% / 92.67%(泄漏索引)\n\n## 二、三方对比\n全量117条数据...\n"


class TestMainDocProtection(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.rep_dir = os.path.join(self.tmp.name, "reports")
        os.makedirs(self.rep_dir, exist_ok=True)
        self.main = os.path.join(self.tmp.name, "EVALUATION_REPORT.md")
        with open(self.main, "w", encoding="utf-8") as f:
            f.write(MAIN_BODY)
        self._patches = [
            mock.patch.object(gr, "REPORT_DIR", self.rep_dir),
            mock.patch.object(gr, "MAIN_MD", self.main),
            mock.patch.object(gr, "AUTO_MD", os.path.join(self.rep_dir, "AUTO_SUMMARY.md")),
            # reports/ 为空 → 三模块全部"未运行",仍必须走完流程
        ]
        for p in self._patches:
            p.start()

    def tearDown(self):
        for p in self._patches:
            p.stop()
        self.tmp.cleanup()

    def _run(self, argv):
        with mock.patch.object(sys, "argv", ["generate_report.py"] + argv):
            gr.main()

    def test_default_does_not_touch_main_doc(self):
        """核心断言:默认路径绝不覆盖人工文档。"""
        self._run([])
        with open(self.main, encoding="utf-8") as f:
            self.assertEqual(f.read(), MAIN_BODY)
        self.assertTrue(os.path.exists(os.path.join(self.rep_dir, "AUTO_SUMMARY.md")))

    def test_auto_summary_written_to_reports_dir(self):
        self._run([])
        auto = os.path.join(self.rep_dir, "AUTO_SUMMARY.md")
        self.assertTrue(os.path.exists(auto))
        with open(auto, encoding="utf-8") as f:
            self.assertIn("自动生成", f.read())

    def test_write_main_requires_explicit_flag_and_backs_up(self):
        """显式 --write-main 才覆盖,且必须先留时间戳备份(可回退)。"""
        self._run(["--write-main"])
        with open(self.main, encoding="utf-8") as f:
            self.assertNotEqual(f.read(), MAIN_BODY)  # 确实被覆盖了
        baks = [f for f in os.listdir(self.tmp.name) if ".bak-" in f]
        self.assertEqual(len(baks), 1, "覆盖前必须留一份备份")
        with open(os.path.join(self.tmp.name, baks[0]), encoding="utf-8") as f:
            self.assertEqual(f.read(), MAIN_BODY)  # 备份须是原文

    def test_stale_json_gets_warning(self):
        """陈旧 JSON 必须被告警,避免作废数字被当成现行数据。"""
        stale_path = os.path.join(self.rep_dir, "qa_report.json")
        with open(stale_path, "w", encoding="utf-8") as f:
            f.write(json.dumps({"hit_rates": {"hit@1": 92.67}}))
        old = time.time() - 40 * 86400
        os.utime(stale_path, (old, old))
        self._run([])
        with open(os.path.join(self.rep_dir, "AUTO_SUMMARY.md"), encoding="utf-8") as f:
            body = f.read()
        self.assertIn("陈旧", body, "摘要内须标注陈旧输入")


if __name__ == "__main__":
    unittest.main()
