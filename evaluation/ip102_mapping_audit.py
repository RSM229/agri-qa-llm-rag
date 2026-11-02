"""Export zero-based folder versus official one-based taxonomy evidence."""
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    data = json.loads((ROOT / 'datasets/images/scripts/ip102_classes_cn.json').read_text(encoding='utf-8'))
    rows = []
    for folder_id in range(102):
        official = data['classes'][str(folder_id + 1)]
        legacy = data['classes'].get(str(folder_id), {})
        row = {'folder_id': folder_id, 'official_id': folder_id + 1,
               'official_english': official['en'], 'correct_chinese': official['cn'],
               'legacy_chinese': legacy.get('cn', 'SKIPPED')}
        for split in ('train', 'val', 'test'):
            directory = ROOT / 'datasets/images/sources/ip102/classification' / split / str(folder_id)
            row[split] = sum(1 for pattern in ('*.jpg', '*.png') for _ in directory.glob(pattern))
        rows.append(row)
    out = ROOT / 'outputs/quality-baseline-20261030'
    out.mkdir(parents=True, exist_ok=True)
    with (out / 'ip102_mapping_audit.csv').open('w', encoding='utf-8-sig', newline='') as output:
        writer = csv.DictWriter(output, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(json.dumps({'classes': len(rows), 'previously_skipped_class0': rows[0],
                      'split_counts': {split: sum(row[split] for row in rows) for split in ('train', 'val', 'test')}}, ensure_ascii=False))


if __name__ == '__main__':
    main()
