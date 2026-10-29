import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.routers.chat import continue_diagnosis, MultiTurnRequest
from app.services.ai import diagnosis as diagnosis_service
from app.services.ai.local_asr import _HakkaCPUModel


class PerformancePathTests(unittest.TestCase):
    @patch("app.routers.chat.generate_diagnosis", return_value="初步判断：依据不足，建议进一步核实。\n防治建议：加强田间监测。\n预防措施：保持合理栽培。")
    @patch("app.routers.chat.assess_diagnosis")
    @patch("app.routers.chat._rag_retrieve", return_value=(None, [], []))
    @patch("app.routers.chat.StorageService")
    def test_skip_finishes_inconclusive_without_model(self, storage, retrieve, assess, generate):
        storage.return_value.get_diagnosis.return_value = SimpleNamespace(
            user_id="user", session_id="session", crop="水稻", symptoms=["叶片发黄"],
            candidate_diseases=[], confidence=0.4, expert_reviewed=False, status="in_progress",
        )
        response = continue_diagnosis("diagnosis", MultiTurnRequest(skip=True), {"id": "user"}, Mock(info={}))
        assess.assert_not_called()
        generate.assert_not_called()
        self.assertEqual(response["status"], "inconclusive")
        self.assertEqual(response["confidence"], 0.4)

    @patch("app.routers.chat.settings.DIAGNOSIS_MAX_ROUNDS", 5)
    @patch("app.routers.chat.generate_diagnosis")
    @patch("app.routers.chat.assess_diagnosis", return_value={"sufficient": False, "questions": ["请补充症状"]})
    @patch("app.routers.chat._rag_retrieve", return_value=(None, [], []))
    @patch("app.routers.chat.StorageService")
    def test_normal_followup_still_checks_sufficiency(self, storage, retrieve, assess, generate):
        storage.return_value.get_diagnosis.return_value = SimpleNamespace(
            user_id="user", session_id="session", crop="水稻", symptoms=["叶片发黄"],
            candidate_diseases=[], confidence=0.4, expert_reviewed=False, status="in_progress",
        )
        response = continue_diagnosis("diagnosis", MultiTurnRequest(user_response="有斑点"), {"id": "user"}, Mock(info={}))
        assess.assert_called_once()
        generate.assert_not_called()
        self.assertEqual(response["status"], "need_more_info")

    @patch.object(diagnosis_service.settings, "LOCAL_ONLY", True)
    @patch("app.services.ai.diagnosis._call_llm", return_value='{"sufficient": false,"questions": ["更多症状？"]}')
    def test_local_assessment_preserves_user_details(self, call):
        diagnosis_service.assess_diagnosis("水稻", ["叶片发黄"], conditions="连续降雨", medications="尚未用药")
        self.assertIn("连续降雨", call.call_args.args[0][0]["content"])
        self.assertIn("尚未用药", call.call_args.args[0][0]["content"])
        self.assertLess(call.call_args.kwargs["max_tokens"], 1200)

    def test_int8_is_offline_and_silence_returns_no_words(self):
        whisper = Mock()
        whisper.return_value.transcribe.return_value = (iter([]), Mock())
        with patch.dict("sys.modules", {"faster_whisper": SimpleNamespace(WhisperModel=whisper)}):
            engine = _HakkaCPUModel("local-model")
        self.assertTrue(whisper.call_args.kwargs["local_files_only"])
        self.assertEqual(whisper.call_args.kwargs["compute_type"], "int8")
        self.assertEqual(engine("silent.wav"), {"text": ""})
        self.assertTrue(whisper.return_value.transcribe.call_args.kwargs["vad_filter"])

    def test_int8_consumes_segments_in_order(self):
        whisper = Mock()
        whisper.return_value.transcribe.return_value = (iter([SimpleNamespace(text=" 第一段"), SimpleNamespace(text="第二段")]), Mock())
        with patch.dict("sys.modules", {"faster_whisper": SimpleNamespace(WhisperModel=whisper)}):
            engine = _HakkaCPUModel("local-model")
        self.assertEqual(engine("voice.wav", {"max_new_tokens": 64}), {"text": "第一段第二段"})
        self.assertEqual(whisper.return_value.transcribe.call_args.kwargs["max_new_tokens"], 64)


if __name__ == "__main__":
    unittest.main()
