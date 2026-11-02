import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location('reviewed_data', Path(__file__).parents[1] / 'scripts/reviewed_data.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def dataset(tmp_path, **changes):
    (tmp_path / 'sample.jpg').write_bytes(b'content')
    row = {'reviewed': True, 'consent': True, 'privacy_checked': True,
           'split': 'test', 'image_path': 'sample.jpg',
           'sha256': hashlib.sha256(b'content').hexdigest(),
           'crop': '水稻', 'disease': '病害', 'label': '水稻|病害', **changes}
    (tmp_path / 'manifest.jsonl').write_text(json.dumps(row), encoding='utf-8')
    return row


def test_reviewed_test_images_never_enter_train(tmp_path):
    dataset(tmp_path)
    splits = module.load_reviewed_images(tmp_path)
    assert splits['train'] == [] and splits['val'] == []
    assert len(splits['test']) == 1


@pytest.mark.parametrize('changes', [{'consent': False}, {'reviewed': False},
    {'privacy_checked': False}, {'sha256': 'changed'}, {'split': 'invalid'}, {'image_path': '../outside.jpg'}])
def test_unreviewed_tampered_or_escaping_data_is_rejected(tmp_path, changes):
    dataset(tmp_path, **changes)
    with pytest.raises(ValueError):
        module.load_reviewed_images(tmp_path)


def test_identical_images_cannot_cross_splits(tmp_path):
    row = dataset(tmp_path)
    other = {**row, 'split': 'train'}
    (tmp_path / 'manifest.jsonl').write_text(json.dumps(row) + '\n' + json.dumps(other), encoding='utf-8')
    with pytest.raises(ValueError, match='crosses splits'):
        module.load_reviewed_images(tmp_path)


def test_original_test_images_cannot_be_reintroduced_as_reviewed_training(tmp_path):
    dataset(tmp_path, split='train')
    original_test = tmp_path / 'original-test.jpg'
    original_test.write_bytes(b'content')
    with pytest.raises(ValueError, match='held-out test image'):
        module.reject_reference_test_leakage(module.load_reviewed_images(tmp_path), [(str(original_test), 'class')])
