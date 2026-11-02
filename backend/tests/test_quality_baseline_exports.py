"""Prevent diagnostics exports and retrieval heuristics from overstating results."""
import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from evaluation.image_deployed_eval import export_diagnostics
from evaluation.rag_production_eval import keyword_coverage, metrics, review_category, same_directory


class QualityBaselineTests(unittest.TestCase):
    def test_index_identity_normalizes_relative_and_absolute_paths(self):
        relative = Path('backend/data/vector_store/generations/example')
        self.assertTrue(same_directory(relative, relative.resolve()))
        self.assertFalse(same_directory(relative, relative.parent / 'different-generation'))

    def test_empty_fragment_never_falls_back_to_full_page(self):
        self.assertFalse(keyword_coverage([{'source': 'page-containing-answer', 'text': ''}], ['药剂', '剂量'], 1))

    def test_answer_keywords_must_share_one_visible_fragment(self):
        docs = [{'text': '甲药'}, {'text': '乙药'}]
        self.assertFalse(keyword_coverage(docs, ['甲药', '乙药'], 3))
        self.assertTrue(keyword_coverage([{'text': '甲药和乙药'}], ['甲药', '乙药'], 1))

    def test_rank_metrics_and_abstention_review_are_separate(self):
        docs = [{'source': 'wrong.md', 'text': '甲药和乙药'}, {'source': 'right.md', 'text': '甲药'}]
        result = metrics(docs, {'right'}, ['甲药', '乙药'], (1, 3))
        self.assertFalse(result['hit@1'])
        self.assertTrue(result['hit@3'])
        self.assertTrue(result['keyword@1'])
        self.assertEqual(review_category({'keyword@5': True}, result, '不足拒答', True),
                         'evidence_policy_or_annotation_review')

    def test_confusions_count_errors_and_heldout_images_stay_review_only(self):
        def row(true, predicted):
            return {'image_path': 'test/a.jpg', 'true_class': true, 'predicted_class': predicted,
                    'correct': true == predicted, 'confidence': .9, 'true_class_probability': .1,
                    'top3_classes': json.dumps([predicted]), 'split': 'test',
                    'usage': 'heldout_review_only_not_training'}
        with tempfile.TemporaryDirectory() as directory:
            paths = export_diagnostics([row('a', 'b'), row('a', 'b'), row('c', 'c')], directory)
            def read(path):
                with open(path, encoding='utf-8-sig', newline='') as source:
                    return list(csv.DictReader(source))
            self.assertEqual(len(read(paths['predictions'])), 3)
            errors = read(paths['errors'])
            self.assertEqual(len(errors), 2)
            self.assertEqual({record['usage'] for record in errors}, {'heldout_review_only_not_training'})
            self.assertEqual(read(paths['confusions']), [{'true_class': 'a', 'predicted_class': 'b', 'errors': '2'}])


if __name__ == '__main__':
    unittest.main()
