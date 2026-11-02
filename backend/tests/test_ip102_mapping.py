"""Guard the dataset's zero-based IDs against the one-based class dictionary."""
import importlib.util
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    'train_mobilenet_mapping_test', Path(__file__).parents[1] / 'scripts/train_mobilenet.py')
trainer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(trainer)


def test_folder_mapping_includes_zero_and_last_class(tmp_path, monkeypatch):
    for index in (0, 1, 101):
        directory = tmp_path / 'test' / str(index)
        directory.mkdir(parents=True)
        (directory / 'sample.jpg').touch()
    monkeypatch.setattr(trainer, 'IP102_DIR', tmp_path)
    mapping = {1: 'first', 2: 'second', 102: 'last'}
    samples = trainer.load_ip102_split('test', mapping)
    assert {Path(path).parent.name: label for path, label in samples} == {
        '0': 'first', '1': 'second', '101': 'last'}
    assert trainer.load_ip102_split('test', mapping, legacy_mapping=True) == [
        (str(tmp_path / 'test/1/sample.jpg'), 'first')]


def test_text_split_uses_zero_based_ids(tmp_path, monkeypatch):
    (tmp_path / 'test.txt').write_text('first.jpg 0\nlast.jpg 101\n', encoding='utf-8')
    for name in ('first.jpg', 'last.jpg'):
        (tmp_path / name).touch()
    monkeypatch.setattr(trainer, 'IP102_DIR', tmp_path)
    monkeypatch.setattr(trainer, 'load_ip102_mapping', lambda: {1: 'first', 102: 'last'})
    assert [label for _, label in trainer.load_txt_split('ip102', 'test')] == ['first', 'last']
