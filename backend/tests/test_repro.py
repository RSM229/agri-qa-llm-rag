"""evaluation/repro.py 的护栏测试。

背景缺陷（2026-10-29 实测）：`image_eval.py` 在完全相同配置（epochs=3、seed=42、
同数据集同划分）下三次跑出 **74.65 / 77.99 / 83.37%**，跨度 8.72pp 且
**跨越 80% 的 PASS/FAIL 边界** —— "图像指标达标"这一结论会随跑动翻转。
根因是只设了 `torch.manual_seed(42)`，未固定线程数与确定性算法，
CPU 上归约顺序随线程数/负载漂移，且报告不记录环境无法事后比对。

本测试锁住 repro 模块的关键契约：随机源确实被固定、线程数确实生效、
环境指纹可用于判断两次跑动是否同条件、重复调用不漂移。
"""
import os
import sys
import unittest

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
for _p in (_ROOT, os.path.join(_ROOT, "backend")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from evaluation import repro as rp  # noqa: E402


class TestSetupDeterminism(unittest.TestCase):
    def test_returns_effective_settings(self):
        info = rp.setup_determinism(seed=42, num_threads=1)
        self.assertEqual(info["seed"], 42)
        self.assertEqual(info["num_threads"], 1)
        # torch 可用时必须回报真实生效的线程数与版本，否则报告无法自证条件
        self.assertIn("torch_version", info)
        self.assertIn("torch_threads", info)

    def test_num_threads_actually_applied(self):
        """线程数必须真的设进去，否则"固定线程"只是纸面承诺。"""
        try:
            import torch
        except ImportError:
            self.skipTest("torch 不可用")
        rp.setup_determinism(seed=42, num_threads=1)
        self.assertEqual(torch.get_num_threads(), 1)
        rp.setup_determinism(seed=42, num_threads=2)
        self.assertEqual(torch.get_num_threads(), 2)

    def test_same_seed_same_draws(self):
        """同种子重复设置后，随机序列必须一致（可复现的最小前提）。"""
        import random
        rp.setup_determinism(seed=7, num_threads=1)
        first = [random.random() for _ in range(5)]
        rp.setup_determinism(seed=7, num_threads=1)
        second = [random.random() for _ in range(5)]
        self.assertEqual(first, second)

    def test_different_seed_different_draws(self):
        """反向断言：不同种子必须产生不同序列，防止"假固定"（恒返回同值）。"""
        import random
        rp.setup_determinism(seed=7, num_threads=1)
        a = [random.random() for _ in range(5)]
        rp.setup_determinism(seed=99, num_threads=1)
        b = [random.random() for _ in range(5)]
        self.assertNotEqual(a, b)

    def test_torch_draws_reproducible(self):
        """torch 权重初始化也必须可复现（模型起点漂移会直接改变结果）。"""
        try:
            import torch
        except ImportError:
            self.skipTest("torch 不可用")
        rp.setup_determinism(seed=42, num_threads=1)
        w1 = torch.randn(4, 4)
        rp.setup_determinism(seed=42, num_threads=1)
        w2 = torch.randn(4, 4)
        self.assertTrue(torch.equal(w1, w2))

    def test_blas_env_threads_pinned(self):
        """numpy 侧 BLAS 线程也必须钉住，否则归约顺序仍会漂。"""
        rp.setup_determinism(seed=42, num_threads=1)
        for var in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
            self.assertEqual(os.environ.get(var), "1", f"{var} 未钉到 1")

    def test_deterministic_algorithms_requested(self):
        try:
            import torch
        except ImportError:
            self.skipTest("torch 不可用")
        info = rp.setup_determinism(seed=42, num_threads=1)
        # 要么成功开启，要么必须回报失败原因（不能静默当成已开启）
        if not info.get("deterministic_algorithms"):
            self.assertIn("deterministic_error", info,
                          "未开启确定性算法时必须回报原因，不得静默")
        self.assertTrue(torch.are_deterministic_algorithms_enabled()
                        or "deterministic_error" in info)


class TestEnvironmentFingerprint(unittest.TestCase):
    def test_contains_comparable_fields(self):
        """指纹须含足以判断"两次跑动是否同条件"的字段。"""
        fp = rp.environment_fingerprint()
        for key in ("python", "platform", "cpu_count", "torch_version", "git_head"):
            self.assertIn(key, fp)

    def test_extra_merged(self):
        fp = rp.environment_fingerprint(extra={"epochs": 4, "split": "random"})
        self.assertEqual(fp["epochs"], 4)
        self.assertEqual(fp["split"], "random")

    def test_stable_across_calls(self):
        """同进程内两次采集应一致，否则指纹无对比意义。"""
        a = rp.environment_fingerprint()
        b = rp.environment_fingerprint()
        for key in ("python", "platform", "cpu_count", "torch_version"):
            self.assertEqual(a.get(key), b.get(key))

    def test_git_head_is_sha_or_none(self):
        head = rp.environment_fingerprint().get("git_head")
        self.assertTrue(head is None or (isinstance(head, str) and len(head) >= 7),
                        f"git_head 形态异常: {head!r}")


class TestDocContract(unittest.TestCase):
    def test_repro_doc_explains_why(self):
        """写入报告的说明必须解释"为什么需要"，否则后人会当成冗余删掉。"""
        self.assertIn("set_num_threads", rp.REPRO_DOC)
        self.assertIn("种子", rp.REPRO_DOC)


if __name__ == "__main__":
    unittest.main()
