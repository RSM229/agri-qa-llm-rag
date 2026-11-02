"""Derive crop cards from exact, scoped local official excerpts; preserve originals."""
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AGRI = ROOT / 'agri-wiki'
WIKI = AGRI / 'wiki'
OUT = ROOT / 'outputs/other-crops-20261012'


def extract(text, start, end):
    left = text.index(start, text.index('三、防控措施'))
    right = text.index(end, left) if end else len(text)
    return text[left:right].strip()


def main():
    specs = {
        '小麦': ('2026年小麦春季重大病虫害防控技术方案', [
            ('小麦条锈病', 'disease', [('返青拔节期', '对条锈病，要', '对小麦茎基腐病'), ('抽穗扬花期', '小麦锈病、白粉病常发区', '对小麦吸浆虫')]),
            ('小麦赤霉病', 'disease', [('抽穗扬花期', '长江中下游和黄淮南部等赤霉病', '小麦锈病、白粉病常发区')]),
            ('小麦白粉病', 'disease', [('抽穗扬花期', '小麦锈病、白粉病常发区', '对小麦吸浆虫')]),
            ('小麦纹枯病', 'disease', [('返青拔节期', '对小麦茎基腐病', '对麦蜘蛛')]),
            ('小麦茎基腐病', 'disease', [('返青拔节期', '对小麦茎基腐病', '对麦蜘蛛')]),
            ('小麦蚜虫', 'pest', [('返青拔节期', '对蚜虫，当百株蚜量', '（二）抽穗扬花期'), ('抽穗扬花期', '当田间百穗蚜量', '（三）灌浆期')]),
        ]),
        '玉米': ('2026年玉米重大病虫害防控技术方案', [
            ('玉米螟', 'pest', [('喇叭口期', '对于草地贪夜蛾、黏虫、玉米螟', '大斑病、小斑病'), ('抽雄吐丝至灌浆成熟期', '综合防控玉米螟、桃蛀螟', '四、综合防控技术'), ('卵寄生蜂防虫技术', '（六）卵寄生蜂防虫技术', None)]),
            ('玉米大斑病', 'disease', [('喇叭口期', '大斑病、小斑病', '（三）抽雄吐丝')]),
            ('玉米小斑病', 'disease', [('喇叭口期', '大斑病、小斑病', '（三）抽雄吐丝')]),
            ('玉米茎腐病', 'disease', [('播种至苗期', '对于根腐病、纹枯病、茎腐病', '（二）喇叭口期'), ('选用抗（耐）性品种', '（二）选用抗（耐）性品种', '（三）种子处理技术')]),
        ]),
        '马铃薯': ('2026年马铃薯重大病虫害防控技术方案', [
            ('马铃薯晚疫病', 'disease', [('苗期', '（二）苗期', '（三）块茎形成期'), ('块茎形成期', '针对晚疫病，根据', '疮痂病严重的地块可用'), ('块茎膨大期', '针对晚疫病，依据', '早疫病可选用'), ('关键技术', '四、关键技术', None)]),
            ('马铃薯早疫病', 'disease', [('块茎膨大期', '早疫病可选用', '疮痂病严重的地块，可使用')]),
            ('马铃薯疮痂病', 'disease', [('播种期', '对疮痂病等病害发生田', '地下害虫重发区'), ('块茎形成期', '疮痂病严重的地块可用', '如有黑胫病'), ('块茎膨大期', '疮痂病严重的地块，可使用', '黑胫病、环腐病')]),
            ('马铃薯块茎蛾', 'pest', [('块茎膨大期', '马铃薯块茎蛾发生前期', '（五）收获至贮藏期'), ('收获至贮藏期', '块茎蛾重发区', '四、关键技术')]),
        ]),
    }
    pending, manifest, proofs = [], [], []
    for crop, (scheme, cards) in specs.items():
        raw = AGRI / 'raw/植保技术方案' / (scheme + '.md')
        text = raw.read_text(encoding='utf-8')
        url = re.search(r'原文链接：(https?://[^\s]+)', text).group(1)
        summary = next((WIKI / 'sources').glob(scheme + '*_摘要.md'))
        for title, category, selections in cards:
            fragments = [(phase, extract(text, start, end)) for phase, start, end in selections]
            assert all(fragment in text for _, fragment in fragments)
            meta = {'category': category, 'crop': crop, 'pest_disease': title,
                    'url': url, 'status': 'published', 'source_year': 2026}
            content = f'# {title}\n\n本页摘录全国农技中心《{scheme}》中相关防控段落，适用于{crop}。本页不作为实时发生预报，未补写原文没有的症状或剂量。\n\n'
            content += '<!-- knowledge-meta: ' + json.dumps(meta, ensure_ascii=False) + ' -->\n\n'
            for phase, fragment in fragments:
                content += f'## 防控措施：{phase}（原文摘录）\n\n{fragment}\n\n'
            content += '涉及多种病虫的原文合并段落保持完整，各阈值和药剂以段落中对应对象、时期及区域为准。\n\n'
            content += f'相关概念：[[科学用药]]、[[生物防治]]。\n\n原文链接：{url}\n\n来源：[[sources/{summary.stem}]]\n'
            path = WIKI / 'concepts' / (title + '.md')
            if path.exists() and path.read_text(encoding='utf-8') != content:
                raise RuntimeError(f'Review existing page before replacing: {path}')
            pending.append((path, content))
            manifest.append({'path': 'concepts/' + path.name, 'title': title, 'category': category,
                             'crop': crop, 'pest_disease': title, 'source_year': 2026, 'source_url': url})
            proofs.append({'title': title, 'raw': str(raw.relative_to(AGRI)),
                           'raw_sha256': hashlib.sha256(raw.read_bytes()).hexdigest(),
                           'fragments': [{'phase': phase, 'text': fragment, 'exact_match': True} for phase, fragment in fragments]})
    # Only add URLs already present in each legacy card's cited raw/summary files.
    legacy = [('entities/稻飞虱.md', 'pest', '水稻'), ('concepts/草地贪夜蛾.md', 'pest', '玉米'),
              ('concepts/柑橘黄龙病.md', 'disease', '柑橘'), ('concepts/柑橘红蜘蛛.md', 'pest', '柑橘'),
              ('concepts/香蕉枯萎病.md', 'disease', '香蕉'), ('concepts/荔枝蒂蛀虫.md', 'pest', '荔枝')]
    gaps = []
    for rel, category, crop in legacy:
        path = WIKI / rel
        original = path.read_text(encoding='utf-8')
        links = []
        for raw_ref in re.findall(r'raw/[^\n`]+?\.md', original):
            cited = AGRI / raw_ref
            if cited.is_file():
                match = re.search(r'原文链接[：:]\s*(https?://[^\s]+)', cited.read_text(encoding='utf-8'))
                if match and match.group(1) not in [url for _, url in links]:
                    links.append((raw_ref, match.group(1)))
        for ref in re.findall(r'\[\[sources/([^\]]+)\]\]', original):
            cited = WIKI / 'sources' / (ref + '.md')
            if cited.is_file():
                marker = re.search(r'<!-- knowledge-meta: (.*?) -->', cited.read_text(encoding='utf-8'))
                url = json.loads(marker.group(1)).get('url') if marker else None
                if url and url not in [value for _, value in links]:
                    links.append(('sources/' + ref, url))
        if not links:
            gaps.append(rel)
            continue
        meta = {'category': category, 'crop': crop, 'pest_disease': path.stem,
                'url': links[0][1], 'source_urls': [url for _, url in links]}
        marker = '<!-- knowledge-meta: ' + json.dumps(meta, ensure_ascii=False) + ' -->'
        content = re.sub(r'<!-- knowledge-meta: .*? -->', marker, original) if '<!-- knowledge-meta:' in original else original.replace('\n', '\n\n' + marker + '\n', 1)
        section = '\n## 原文来源链接（已核实）\n\n主链接为来源入口；各条内容仍以原有依据来源及适用年份为准。\n\n'
        section += '\n'.join(f'- [{label}]({url})' for label, url in links) + '\n'
        content = content.split('\n## 原文来源链接（已核实）')[0] + section
        pending.append((path, content))
        manifest.append({'path': rel, 'title': original.splitlines()[0][2:].strip(), 'category': category,
                         'crop': crop, 'pest_disease': path.stem, 'source_url': links[0][1],
                         'source_urls': meta['source_urls'], 'metadata_only': True})
    OUT.mkdir(parents=True, exist_ok=True)
    backup = OUT / 'wiki-backup'
    for path, content in pending:
        if path.exists():
            target = backup / path.relative_to(WIKI)
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.exists():
                target.write_bytes(path.read_bytes())
        path.write_text(content, encoding='utf-8')
    (OUT / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    (OUT / 'excerpt-proof.json').write_text(json.dumps({'cards': proofs, 'legacy_link_gaps': gaps}, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'new_cards': len(proofs), 'legacy_updated': len(manifest)-len(proofs), 'legacy_gaps': gaps}, ensure_ascii=False))


if __name__ == '__main__':
    main()
