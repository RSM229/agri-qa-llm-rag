"""natural_qa_eval 的 answer@k 口径护栏测试。

历史缺陷(2026-10-29 修复前):
  _answer_available 只读 source 对应的**整页 markdown**,而线上模型实际只看到
  检索命中的 chunk(480 字装箱;本地模式再截断到 LOCAL_CONTEXT_CHARS=300)。
  答案关键词若落在同页其他段落,整页口径会判"可得",模型其实看不到 →
  answer@k 系统性高估。实测 117 条:
    B 纯向量   answer@1 整页 88.03% vs chunk 70.94%(高估 17.09pp)
    C 两阶段   answer@1 整页 88.89% vs chunk 74.36%(高估 14.53pp)
    本地截断   再降至 65.81% / 67.52%(高估 21.4~22.2pp)
  而 answer@1=88.89% 已被写进 EVALUATION_REPORT 第一节当作权威值。

修复:新增 scope 参数,默认 "chunk"(用检索块原文);"page" 保留旧口径仅用于
与历史数据对照。summary 记录 answer_scope 与说明。

⚠️ 本文件的被测模块在**导入期**就会 os.chdir(BACKEND) 并把项目根从 sys.path
摘掉(为避免项目根 datasets/ 遮蔽 HuggingFace 的 datasets 包),会污染同进程内
其他测试的导入。故所有断言都在 subprocess 中执行。
"""
import os
import subprocess
import sys
import textwrap
import unittest

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
_BACKEND = os.path.join(_ROOT, "backend")

_PROBE = textwrap.dedent('''
    import json, os, sys
    sys.path.insert(0, os.environ["_T_ROOT"])
    sys.path.insert(0, os.environ["_T_BACKEND"])
    os.environ.setdefault("USE_MYSQL", "false")
    from evaluation import natural_qa_eval as ne

    KEYS = ["三环唑", "病丛率20%"]
    # chunk 只含第一个关键实体;整页另有一段落含第二个 → 整页口径会判"可得"
    CHUNK = "防治稻瘟病可选三环唑,于发病初期喷雾。"
    PAGE = CHUNK + "\\n\\n## 其他章节\\n分蘖末期病丛率20%时应施药。"
    page_path = "/tmp/_probe_page.md"
    with open(page_path, "w", encoding="utf-8") as f:
        f.write(PAGE)

    docs = [{"source": page_path, "text": CHUNK, "score": 0.9}]
    out = {}
    out["keys_in_chunk"] = sum(1 for k in KEYS if ne._norm(k) in ne._norm(CHUNK))
    out["keys_in_page"] = sum(1 for k in KEYS if ne._norm(k) in ne._norm(PAGE))
    out["chunk_scope"] = ne._answer_at(docs, KEYS, 1, scope="chunk")
    out["page_scope"] = ne._answer_at(docs, KEYS, 1, scope="page")
    out["default_is_chunk"] = ne._answer_at(docs, KEYS, 1) == out["chunk_scope"]
    # text 非空时不得回落到整页
    out["text_takes_priority"] = ne._answer_available(KEYS, 2, src=page_path, text=CHUNK) is False
    # 两个关键实体都在 chunk 内时应判可得(need=2 门槛确实能满足)
    both = "三环唑与病丛率20%均需关注"
    out["both_keys_in_chunk"] = ne._answer_at(
        [{"source": page_path, "text": both, "score": 0.9}], KEYS, 1, scope="chunk")
    # 空 chunk / 空 keys 必须判否,不得抛异常
    out["empty_text_false"] = ne._answer_at(
        [{"source": page_path, "text": "", "score": 0.9}], KEYS, 1, scope="chunk") is False
    out["empty_keys_false"] = ne._answer_available([], 2, text=CHUNK) is False
    # top-k 截断仍生效:第 2 条才有答案时 answer@1 应为 False
    docs2 = [{"source": page_path, "text": "无关内容", "score": 0.9},
             {"source": page_path, "text": both, "score": 0.8}]
    out["topk_at1_false"] = ne._answer_at(docs2, KEYS, 1, scope="chunk") is False
    out["topk_at3_true"] = ne._answer_at(docs2, KEYS, 3, scope="chunk") is True
    print("PROBE" + json.dumps(out, ensure_ascii=False))
''')


def _probe():
    """在子进程里跑断言,回传结果字典(隔离被测模块的导入期副作用)。"""
    env = dict(os.environ, _T_ROOT=_ROOT, _T_BACKEND=_BACKEND)
    cmd = [sys.executable, "-c", _PROBE]
    proc = subprocess.run(cmd, cwd=_BACKEND, env=env,
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=300)
    for line in (proc.stdout or "").splitlines():
        if line.startswith("PROBE"):
            import json
            return json.loads(line[5:])
    raise AssertionError(
        f"探针未输出结果\nrc={proc.returncode}\n"
        f"stdout={(proc.stdout or '')[-600:]}\nstderr={(proc.stderr or '')[-600:]}")


class TestAnswerScope(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = _probe()

    def test_setup_is_as_intended(self):
        """前提校验:构造的 chunk/整页确实只在整页里凑齐 2 个关键实体。"""
        self.assertEqual(self.r["keys_in_chunk"], 1)
        self.assertEqual(self.r["keys_in_page"], 2)

    def test_page_scope_overestimates(self):
        """核心断言:旧整页口径判"可得",而模型实际看不到那个段落。"""
        self.assertTrue(self.r["page_scope"])
        self.assertFalse(self.r["chunk_scope"])

    def test_default_scope_is_chunk(self):
        """默认必须是诚实口径,否则改动等于没生效。"""
        self.assertTrue(self.r["default_is_chunk"])

    def test_text_takes_priority_over_page(self):
        self.assertTrue(self.r["text_takes_priority"])

    def test_both_keys_in_chunk_passes(self):
        """chunk 口径不是"一律判否",证据充分时仍应可得。"""
        self.assertTrue(self.r["both_keys_in_chunk"])

    def test_degenerate_inputs_are_false(self):
        self.assertTrue(self.r["empty_text_false"])
        self.assertTrue(self.r["empty_keys_false"])

    def test_topk_window_still_applies(self):
        self.assertTrue(self.r["topk_at1_false"])
        self.assertTrue(self.r["topk_at3_true"])


class TestImportSideEffects(unittest.TestCase):
    """被测模块的导入期副作用必须可控,否则会打乱 unittest discover 的其他模块。"""

    def test_import_strips_project_root_from_syspath(self):
        code = textwrap.dedent('''
            import os, sys, json
            root = os.environ["_T_ROOT"]
            sys.path.insert(0, root)
            sys.path.insert(0, os.environ["_T_BACKEND"])
            before = root in sys.path
            os.environ.setdefault("USE_MYSQL", "false")
            from evaluation import natural_qa_eval
            after = root in sys.path
            # 摘掉项目根后,同进程内 comparison_eval 仍须可导入
            try:
                from evaluation import comparison_eval  # noqa: F401
                sib_ok = True
            except Exception:
                sib_ok = False
            print("PROBE" + json.dumps({"before": before, "after": after, "sib_ok": sib_ok}))
        ''')
        env = dict(os.environ, _T_ROOT=_ROOT, _T_BACKEND=_BACKEND)
        proc = subprocess.run([sys.executable, "-c", code], cwd=_BACKEND, env=env,
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=300)
        import json
        got = None
        for line in (proc.stdout or "").splitlines():
            if line.startswith("PROBE"):
                got = json.loads(line[5:])
        self.assertIsNotNone(got, f"探针无输出: {(proc.stderr or '')[-500:]}")
        self.assertTrue(got["before"], "前提:项目根原本在 sys.path")
        self.assertFalse(got["after"], "导入后应摘掉项目根(防 datasets/ 遮蔽 HF datasets)")
        self.assertTrue(got["sib_ok"], "摘掉项目根后兄弟模块仍须可导入")


if __name__ == "__main__":
    unittest.main()
