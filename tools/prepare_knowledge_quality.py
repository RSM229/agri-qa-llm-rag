"""Incrementally derive rice cards from exact local official-source excerpts."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / 'agri-wiki/raw/植保技术方案/2026年水稻重大病虫害防控技术方案.md'
WIKI = ROOT / 'agri-wiki/wiki'
OUT = ROOT / 'outputs/knowledge-quality-20261012'

def main():
    text = RAW.read_text(encoding='utf-8')
    url = re.search(r'原文链接：(https?://[^\s]+)', text).group(1)
    summary = next((WIKI / 'sources').glob('2026年水稻重大病虫害防控技术方案*_摘要.md'))
    notes = text[text.index('四、注意事项'):].strip()
    objects = [('二化螟', 1, 'pest'), ('稻纵卷叶螟', 3, 'pest'),
               ('三化螟', 4, 'pest'), ('水稻纹枯病', 6, 'disease'),
               ('稻曲病和穗腐病', 7, 'disease'), ('水稻立枯病', 8, 'disease'),
               ('福寿螺', 11, 'pest')]
    records = []
    for title, number, category in objects:
        start = text.index(f'（{number}）', text.index('4. 综合施药'))
        end = text.index(f'（{number + 1}）', start) if number < 11 else text.index('四、注意事项', start)
        excerpt = text[start:end].strip()
        assert excerpt and excerpt in text
        metadata = {'category': category, 'crop': '水稻', 'pest_disease': title,
                    'url': url, 'status': 'published'}
        content = (f'# {title}\n\n本页摘录全国农技中心《2026年水稻重大病虫害防控技术方案》，'
                   '适用于水稻防控，不作为实时发生预报。\n\n'
                   f'<!-- knowledge-meta: {json.dumps(metadata, ensure_ascii=False)} -->\n\n'
                   f'## 防控措施（原文摘录）\n\n{excerpt}\n\n'
                   f'## 适用条件与注意事项（原文摘录）\n\n{notes}\n\n'
                   f'相关概念：[[水稻]]、[[科学用药]]、[[生物防治]]。\n\n'
                   f'原文链接：{url}\n\n来源：[[sources/{summary.stem}]]\n')
        path = WIKI / 'concepts' / f'{title}.md'
        if path.exists() and path.read_text(encoding='utf-8') != content:
            raise RuntimeError(f'Review existing page before replacing: {path}')
        path.write_text(content, encoding='utf-8')
        records.append({'path': 'concepts/' + path.name, 'title': title,
                        'category': category, 'source_url': url,
                        'excerpt_verified': True})
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'manifest.json').write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'cards': len(records), 'exact_source_excerpts': True}, ensure_ascii=False))

if __name__ == '__main__':
    main()
