"""Read an extracted reviewed-image export without mixing held-out images into training."""
import hashlib
import json
from pathlib import Path


def load_reviewed_images(directory):
    root = Path(directory).resolve()
    splits = {'train': [], 'val': [], 'test': []}
    seen = {}
    for line in (root / 'manifest.jsonl').read_text(encoding='utf-8').splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if not all(row.get(key) is True for key in ('reviewed', 'consent', 'privacy_checked')):
            raise ValueError('Only reviewed, consented and privacy-checked images are accepted')
        split = row.get('split')
        if split not in splits:
            raise ValueError('Invalid reviewed dataset split')
        path = (root / row['image_path']).resolve()
        if root not in path.parents or not path.is_file():
            raise ValueError('Reviewed image escapes the dataset or is missing')
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != row.get('sha256'):
            raise ValueError('Reviewed image content changed after export')
        label = row.get('label', '')
        if label != f"{row.get('crop', '')}|{row.get('disease', '')}" or not all(label.split('|')) or label.count('|') != 1:
            raise ValueError('Invalid reviewed class label')
        if digest in seen:
            if seen[digest] != (split, label):
                raise ValueError('Duplicate image crosses splits or has conflicting labels')
            continue
        seen[digest] = (split, label)
        splits[split].append((str(path), label))
    return splits


def reject_reference_test_leakage(splits, reference_samples):
    candidates = {hashlib.sha256(Path(path).read_bytes()).hexdigest()
                  for path, _ in splits['train'] + splits['val']}
    if not candidates:
        return
    for path, _ in reference_samples:
        if hashlib.sha256(Path(path).read_bytes()).hexdigest() in candidates:
            raise ValueError('Reviewed training/validation contains an original held-out test image')
