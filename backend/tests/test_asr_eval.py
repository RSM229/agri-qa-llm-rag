"""asr_eval 的口径护栏测试。

2026-10-29 核查发现三处会让报告数字失真的缺陷,均已修复并抽出纯函数以便测试:

1. **评测跑在训练集上**:旧版 tarballs 以 train-000000.tar 在前,而 --sample 10
   远小于 train 条数(5000),循环 break 后恒取 train 前 10 条,test 分区(50 条)
   从未被用到。报告里的 59.91% 即由此而来 → split_tarballs 默认 test、
   "all" 分区强制 test 在前。
2. **726744 ms(726 秒/条)是冷启动污染**:脚本无预热,首条推理含模型冷启动
   (CPU 上可达数分钟)却被摊进平均值。对约 10s 音频意味 RTF≈72,而同项目
   粤语 SenseVoice 实测 RTF 仅 0.567,相差约 130 倍 → 已加预热并单列
   warmup_seconds,同时记录 min/max/median。
3. **--max-seconds 是死参数**:定义了但从未被使用 → select_utterances 内生效,
   且被跳过的长音频**不占 sample 名额**。
"""
import argparse
import io
import os
import sys
import unittest
import wave

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
for _p in (_ROOT, os.path.join(_ROOT, "backend")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

os.environ.setdefault("USE_MYSQL", "false")

from evaluation import asr_eval as ae  # noqa: E402


def _make_wav(seconds, rate=16000):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x00\x00" * rate * seconds)
    return buf.getvalue()


class TestWavSeconds(unittest.TestCase):
    def test_parses_duration(self):
        self.assertAlmostEqual(ae.wav_seconds(_make_wav(7)), 7.0, places=2)

    def test_respects_sample_rate(self):
        self.assertAlmostEqual(ae.wav_seconds(_make_wav(3, rate=8000)), 3.0, places=2)

    def test_garbage_returns_none_not_raises(self):
        """坏数据必须返回 None(取样时视为不过滤),不得抛异常打断整轮。"""
        self.assertIsNone(ae.wav_seconds(b"not a wav at all"))
        self.assertIsNone(ae.wav_seconds(b""))


class TestSplitTarballs(unittest.TestCase):
    def test_default_and_explicit_test(self):
        got = ae.split_tarballs("test")
        self.assertEqual(len(got), 1)
        self.assertIn(os.path.join("test", "test-000000.tar"), got[0])

    def test_train_only(self):
        got = ae.split_tarballs("train")
        self.assertEqual(len(got), 1)
        self.assertIn(os.path.join("train", "train-000000.tar"), got[0])

    def test_all_puts_test_before_train(self):
        """核心断言:all 分区 test 必须在前。

        train 有 5000 条、test 只有 50 条,而取样攒够 sample 就 break;
        若 train 在前,小样本永远取不到 test(即历史缺陷的成因)。
        """
        got = ae.split_tarballs("all")
        self.assertEqual(len(got), 2)
        self.assertIn("test", got[0])
        self.assertIn("train", got[1])

    def test_cli_default_split_is_test(self):
        """CLI 默认值必须是 test,否则不改命令行仍会测在训练集上。"""
        import inspect
        src = inspect.getsource(ae.main)
        self.assertIn('"--split"', src)
        self.assertIn('default="test"', src)

    def test_unknown_split_raises(self):
        with self.assertRaises(KeyError):
            ae.split_tarballs("validation")


class TestSelectUtterances(unittest.TestCase):
    def _corpus(self, specs):
        """specs: [(name, seconds)] → 生成器,模拟 iter_corpus。"""
        for name, sec in specs:
            yield name, _make_wav(sec), f"文本{name}"

    def test_stops_at_sample(self):
        utts, skipped = ae.select_utterances(
            self._corpus([(f"u{i}", 5) for i in range(50)]), sample=10)
        self.assertEqual(len(utts), 10)
        self.assertEqual(skipped, 0)

    def test_max_seconds_filters_long_audio(self):
        utts, skipped = ae.select_utterances(
            self._corpus([("short", 5), ("long", 300), ("short2", 8)]),
            sample=10, max_seconds=20)
        self.assertEqual([u[0] for u in utts], ["short", "short2"])
        self.assertEqual(skipped, 1, "超长音频须计数,便于核查过滤是否生效")

    def test_skipped_audio_does_not_consume_quota(self):
        """被过滤的长音频不得占用 sample 名额,否则实际评测条数会不足。"""
        utts, skipped = ae.select_utterances(
            self._corpus([("long", 300), ("s1", 5), ("s2", 5), ("s3", 5)]),
            sample=3, max_seconds=20)
        self.assertEqual(len(utts), 3, "应凑满 3 条有效样本")
        self.assertEqual([u[0] for u in utts], ["s1", "s2", "s3"])
        self.assertEqual(skipped, 1)

    def test_no_filter_when_max_seconds_zero(self):
        utts, skipped = ae.select_utterances(
            self._corpus([("a", 5), ("b", 300)]), sample=10, max_seconds=0)
        self.assertEqual(len(utts), 2)
        self.assertEqual(skipped, 0)

    def test_unparsable_audio_is_not_dropped(self):
        """时长解析失败(None)应按"不过滤"处理,避免因坏头而静默丢样本。"""
        def corpus():
            yield "bad", b"not a wav", "文本"
            yield "good", _make_wav(5), "文本"
        utts, skipped = ae.select_utterances(corpus(), sample=10, max_seconds=20)
        self.assertEqual(len(utts), 2)
        self.assertEqual(skipped, 0)

    def test_returns_empty_for_empty_corpus(self):
        utts, skipped = ae.select_utterances(iter([]), sample=10)
        self.assertEqual(utts, [])
        self.assertEqual(skipped, 0)


if __name__ == "__main__":
    unittest.main()
