import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from evaluation import image_eval, qa_generation_eval as generation, system_eval


class GenerationIntegrityTests(unittest.TestCase):
    def args(self, **overrides):
        values = dict(base_url="http://model.invalid/v1", api_key="test", model="test-model",
                      mock=False, qa_path="unused", sample=2, retrieve=False, judge="keyword",
                      judge_model="", top_k=3, max_tokens=700, temperature=0.3)
        return SimpleNamespace(**(values | overrides))

    def test_local_mode_never_selects_configured_cloud_key(self):
        settings = SimpleNamespace(LOCAL_ONLY=True, ALLOW_CLOUD_API=False,
                                   OLLAMA_BASE_URL="http://localhost:11434", OLLAMA_DEFAULT_MODEL="local-model",
                                   DEEPSEEK_API_KEY="configured")
        self.assertEqual(generation._default_endpoint(settings),
                         ("http://localhost:11434/v1", "ollama", "local-model"))

    @patch.object(generation, "load_qa_pairs", return_value=[{"question": "q1", "answer": "a"},
                                                            {"question": "q2", "answer": "b"}])
    @patch.object(generation, "chat_completion", side_effect=["this is a long enough answer to pass coverage", RuntimeError("timeout")])
    def test_request_failures_remain_in_denominator_and_keyword_is_not_accuracy(self, chat, load):
        report = generation.evaluate(self.args())
        self.assertEqual(report["samples"], 2)
        self.assertEqual(report["errors"], 1)
        self.assertEqual(report["keyword_coverage"], 50)
        self.assertIsNone(report["accuracy"])
        self.assertIsNone(report["pass"])
        self.assertEqual(len(report["examples"]), 2)

    @patch.object(generation, "load_qa_pairs", return_value=[{"question": "q", "answer": "a"}])
    @patch.object(generation, "chat_completion", return_value="answer")
    @patch.object(generation, "llm_judge", side_effect=RuntimeError("judge unavailable"))
    def test_judge_failure_cannot_fall_back_to_keyword_pass(self, judge, chat, load):
        report = generation.evaluate(self.args(judge="llm"))
        self.assertEqual(report["samples"], 1)
        self.assertEqual(report["judge_errors"], 1)
        self.assertEqual(report["accuracy"], 0)
        self.assertFalse(report["pass"])
        self.assertEqual(judge.call_args.args[2], "test-model")


class ImageSplitTests(unittest.TestCase):
    def test_healthy_is_included(self):
        groups = image_eval.build_dataset([
            {"crop": "rice", "disease": "健康", "verification": 1}], min_samples=1)
        self.assertIn("rice|健康", groups)

    def test_test_source_and_duplicate_groups_cannot_leak_into_training(self):
        with tempfile.TemporaryDirectory() as root:
            rows = []
            for name, content, source, group in (
                    ("train", b"unique train", "plantvillage", "train-group"),
                    ("duplicate", b"test image", "plantvillage", "other"),
                    ("same-plant", b"different angle", "plantvillage", "held-out-plant"),
                    ("test", b"test image", "plantdoc", "held-out-plant")):
                Path(root, name).write_bytes(content)
                rows.append(dict(image_path=name, crop="rice", disease="spots", verification=1,
                                 source_dataset=source, plant_id=group))
            train, test, removed = image_eval.split_by_source(rows, "plantdoc", root)
            self.assertEqual([row["image_path"] for row in train], ["train"])
            self.assertEqual([row["image_path"] for row in test], ["test"])
            self.assertEqual(removed, 2)

    def test_missing_independent_test_source_fails_instead_of_random_split(self):
        with self.assertRaises(ValueError):
            image_eval.split_by_source([], "plantdoc")


class EndToEndEvaluationTests(unittest.TestCase):
    def test_actual_stream_contract_and_multi_turn_session_reuse(self):
        calls = []

        def serve(request):
            calls.append((request.method, request.url.path, request.content))
            if request.url.path == "/api/health/details":
                return httpx.Response(200, json={"local_only": True, "local": {"default_model": "local"},
                                                 "rag": {"index_dir": "generation/test"}})
            if request.url.path == "/api/sessions":
                return httpx.Response(200, json={"id": "test-session"})
            if request.method == "DELETE":
                return httpx.Response(200, json={"success": True})
            payload = json.loads(request.content)
            if payload["content"] == "error":
                return httpx.Response(503)
            events = [{"type": "message", "content": "知识库中暂无充分依据"}, {"type": "done"}]
            return httpx.Response(200, text="".join("data: " + json.dumps(event) + "\n\n" for event in events))

        cases = [{"id": "multi", "turns": [{"content": content, "expect": {"abstain": True}}
                                              for content in ("first", "followup")]},
                 {"id": "failed-request", "turns": [{"content": "error", "expect": {"abstain": True}}]}]
        with httpx.Client(base_url="http://test", transport=httpx.MockTransport(serve)) as client:
            report = system_eval.evaluate(client, cases, ".")
        self.assertEqual(report["samples"], 2)
        self.assertEqual(report["pass_rate"], 50)
        self.assertEqual(report["errors"], 1)
        self.assertFalse(report["semantic_accuracy_verified"])
        sent = [json.loads(body) for method, path, body in calls if path == "/api/chat/stream"]
        self.assertEqual([row["session_id"] for row in sent[:2]], ["test-session"] * 2)
        self.assertEqual(sum(method == "DELETE" for method, _, _ in calls), 2)

    def test_unknown_high_confidence_prediction_fails_rejection_contract(self):
        with tempfile.TemporaryDirectory() as root:
            Path(root, "unknown.png").write_bytes(b"test-image")
            case = {"kind": "vision", "image_path": "unknown.png", "split": "unknown",
                    "source_dataset": "field", "expect_reject": True}
            system_eval.validate_case(case)
            def serve(request):
                return httpx.Response(200, json={"success": True, "image_analysis": {
                    "provider": "local_yolo_mobilenetv3", "disease": "wrong-known-disease", "confidence": 0.99}})
            with httpx.Client(base_url="http://test", transport=httpx.MockTransport(serve)) as client:
                self.assertFalse(system_eval.vision_case(client, "s", case, root)["pass"])

    def test_unlabeled_or_unknown_assertions_cannot_pass(self):
        for expected in ({}, {"typo": True}, {"required": []}):
            with self.assertRaises(ValueError):
                system_eval.validate_case({"turns": [{"content": "test", "expect": expected}]})


if __name__ == "__main__":
    unittest.main()
