import asyncio
import io
import unittest
from unittest.mock import Mock, patch

from fastapi import HTTPException, UploadFile
from app.services.rag.references import ReferenceFilter, format_references, reference_footer
from app.services.ai.local_asr import LocalASRProvider, _guess_suffix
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


if __name__ == "__main__":
    unittest.main()
