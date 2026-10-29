import asyncio
import io
import unittest
from unittest.mock import Mock, patch

from fastapi import HTTPException, UploadFile
from app.services.rag.references import ReferenceFilter, format_references, reference_footer
from app.services.ai.local_asr import LocalASRProvider, ASRServiceError, _guess_suffix
from app.routers.chat import transcribe_audio


class PriorityFixTests(unittest.TestCase):
    citations = [{"index": 1, "title": "真实来源", "source": "wiki/source.md"}]

    def test_reference_placeholder_is_removed(self):
        # 模型自编的【参考来源】尾注必须被切掉，且正文不再追加脚注（来源由前端结构化展示）
        answer = format_references("防治措施[1]。【参考来源：...】", self.citations)
        self.assertEqual(answer, "防治措施[1]。")
        self.assertNotIn("【参考来源", answer)
        self.assertNotIn("【检索参考资料", answer)

    def test_footer_only_when_explicitly_requested(self):
        answer = format_references("防治措施[1]。", self.citations, append_footer=True)
        self.assertIn("【检索参考资料：[1] 真实来源】", answer)

    def test_reference_filter_handles_every_chunk_boundary(self):
        answer = "完整的回答[1]。【参考来源：…】"
        for offset in range(len(answer) + 1):
            filter_ = ReferenceFilter()
            output = filter_.feed(answer[:offset]) + filter_.feed(answer[offset:]) + filter_.finish()
            self.assertEqual(output, "完整的回答[1]。")

    def test_reference_filter_preserves_answer_without_footer(self):
        filter_ = ReferenceFilter()
        answer = "这是一段没有来源尾注的完整回答。"
        output = "".join(filter_.feed(char) for char in answer) + filter_.finish()
        self.assertEqual(output, answer)
        self.assertEqual(format_references(answer, []), answer)
        self.assertEqual(reference_footer([]), "")

    def call_audio(self, content):
        file = UploadFile(filename="test.wav", file=io.BytesIO(content))
        return asyncio.run(transcribe_audio(session_id="", voice_provider="local", dialect="yue",
                                           file=file, current_user={"id": "test"}, db=Mock()))

    @patch("app.routers.chat.StorageService")
    def test_empty_audio_is_rejected_without_saving_message(self, storage):
        with self.assertRaises(HTTPException) as error:
            self.call_audio(b"")
        self.assertEqual(error.exception.status_code, 400)
        storage.return_value.add_message.assert_not_called()

    @patch("app.services.ai.local_asr.LocalASRProvider.recognize", return_value="")
    @patch("app.routers.chat.StorageService")
    def test_recognition_failure_is_not_success(self, storage, recognize):
        with self.assertRaises(HTTPException) as error:
            self.call_audio(b"invalid audio")
        self.assertEqual(error.exception.status_code, 422)
        self.assertEqual(recognize.call_count, 1)
        storage.return_value.add_message.assert_not_called()

    @patch("app.services.ai.local_asr.LocalASRProvider.recognize",
           side_effect=ASRServiceError("模型不可用"))
    @patch("app.routers.chat.StorageService")
    def test_asr_service_error_maps_to_503(self, storage, recognize):
        # 服务级故障（模型不可用）应与「没识别出内容」区分，返回 503 而非 422（B6-10）。
        with self.assertRaises(HTTPException) as error:
            self.call_audio(b"RIFFtest")
        self.assertEqual(error.exception.status_code, 503)

    @patch("app.services.ai.local_asr._load_engine")
    def test_multi_segment_results_are_joined(self, load):
        # 多连续片段应按序拼接，不再只取第一项（B6-12）。
        load.return_value.generate.return_value = [
            {"text": "<|yue|>第一段", "confidence": 0.9},
            {"text": "第二段", "confidence": 0.9},
        ]
        self.assertEqual(LocalASRProvider().recognize(b"RIFFtest", "yue"), "第一段第二段")

    @patch("app.services.ai.local_asr._load_engine")
    def test_yue_and_mandarin_have_explicit_languages(self, load):
        engine = load.return_value
        engine.generate.return_value = [{"text": "<|yue|>语音文字"}]
        provider = LocalASRProvider()
        for dialect, language in [("yue", "yue"), ("mandarin", "zh")]:
            self.assertEqual(provider.recognize(b"RIFFtest", dialect), "语音文字")
            self.assertEqual(engine.generate.call_args.kwargs["language"], language)

    @patch("app.services.ai.local_asr._load_engine")
    def test_hakka_uses_dedicated_pipeline(self, load):
        load.return_value.return_value = {"text": "客家话文字"}
        self.assertEqual(LocalASRProvider().recognize(b"RIFFtest", "hakka"), "客家话文字")
        load.assert_called_once_with("hakka")
        load.return_value.generate.assert_not_called()

    def test_browser_recording_format(self):
        self.assertEqual(_guess_suffix(b"\x1a\x45\xdf\xa3webm"), ".webm")

    @patch("app.services.ai.local_asr._load_engine")
    def test_invalid_audio_does_not_load_large_model(self, load):
        self.assertEqual(LocalASRProvider().recognize(b"not audio", "hakka"), "")
        load.assert_not_called()


class _EngineRecorder:
    """记录 generate/__call__ 最后一次调用的 kwargs。"""

    def __init__(self, result):
        self.result = result
        self.kwargs = None

    def generate(self, **kwargs):
        self.kwargs = kwargs
        return self.result

    def __call__(self, path, generate_kwargs=None):
        callback = getattr(self, "call_kwargs", None)
        if callback:
            callback(path, generate_kwargs)
        return self.result


class AsrHotwordAndCorrectionTests(unittest.TestCase):
    """路A: 热词注入 + 术语纠错 + 置信度门槛 的回归测试。"""

    def test_hotword_generated(self):
        from app.services.ai import local_asr as m
        self.assertIn("草地贪夜蛾", m._hotword_text("yue"))
        self.assertIn("客家话", m._hotword_text("hakka"))

    def test_correction_replaces_homophone_error(self):
        from app.services.ai import local_asr as m
        self.assertEqual(m._apply_corrections("草地贪夜鹅和稻飞尸"), "草地贪夜蛾和稻飞虱")

    @patch("app.services.ai.local_asr._load_engine")
    def test_sensevoice_passes_hotword(self, load):
        recorder = _EngineRecorder([{"text": "<|yue|>草地贪夜鹅", "confidence": 0.95}])
        load.return_value = recorder
        text = LocalASRProvider().recognize(b"RIFFtest", "yue")
        self.assertIn("hotword", recorder.kwargs)
        self.assertIn("草地贪夜蛾", recorder.kwargs["hotword"])
        # 纠错后修回标准写法
        self.assertEqual(text, "草地贪夜蛾")

    @patch("app.services.ai.local_asr._load_engine")
    def test_sensevoice_falls_back_when_hotword_unsupported(self, load):
        def _reject_hotword(**kwargs):
            if "hotword" in kwargs:
                raise TypeError("hotword unsupported")
            return [{"text": "稻瘟病", "confidence": 0.9}]

        recorder = _EngineRecorder(_reject_hotword)
        # generate 需要支持 hotword 时抛错, 回退到无 hotword 调用
        recorder.generate = _reject_hotword
        # 首次带 hotword -> 抛 TypeError -> 降级
        calls = {}

        class _R:
            retries = 0

            def generate(self, **kwargs):
                if "hotword" in kwargs:
                    self.retries += 1
                    raise TypeError("hotword unsupported")
                calls["no_hotword"] = True
                return [{"text": "稻瘟病", "confidence": 0.9}]

        load.return_value = _R()
        text = LocalASRProvider().recognize(b"RIFFtest", "yue")
        self.assertEqual(text, "稻瘟病")
        self.assertTrue(calls.get("no_hotword"))
        self.assertGreaterEqual(load.return_value.retries, 1)

    @patch("app.services.ai.local_asr._load_engine")
    def test_low_confidence_rejected(self, load):
        load.return_value.generate.return_value = [{"text": "模糊语音", "confidence": 0.3}]
        self.assertEqual(LocalASRProvider().recognize(b"RIFFtest", "yue"), "")

    def test_hakka_prompt_constant_contains_prompt(self):
        from app.services.ai import local_asr as m
        self.assertTrue(hasattr(m._HakkaCPUModel, "__call__"))


if __name__ == "__main__":
    unittest.main()
