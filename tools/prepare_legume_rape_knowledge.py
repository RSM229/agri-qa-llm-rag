"""Build a second scoped crop batch using unchanged local official excerpts."""
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AGRI = ROOT / 'agri-wiki'
WIKI = AGRI / 'wiki'
OUT = ROOT / 'outputs/other-crops-20261013'


def main():
    schemes = {
        '大豆': ('2026年大豆病虫害防控技术方案', [
            ('大豆根腐病', 'disease', [('播种期', '针对大豆根腐病、胞囊线虫病', '（二）苗期至开花初期')], ['种子处理剂']),
            ('大豆胞囊线虫病', 'disease', [('播种期', '针对大豆根腐病、胞囊线虫病', '（二）苗期至开花初期')], ['种子处理剂']),
            ('大豆食心虫', 'pest', [('开花盛期至鼓粒期', '虫害重点防控点蜂缘蝽', '（四）收获期')], ['初孵幼虫']),
            ('大豆锈病', 'disease', [('开花盛期至鼓粒期', '病害发生初期，可喷施', '虫害重点防控')], ['病害发生初期']),
            ('大豆炭疽病', 'disease', [('开花盛期至鼓粒期', '病害发生初期，可喷施', '虫害重点防控')], ['病害发生初期']),
        ]),
        '花生': ('2026年花生病虫害防控技术方案', [
            ('花生叶斑病', 'disease', [('开花下针至饱果成熟期', '在叶斑病、网斑病、锈病', '花生封垄前')], ['发生初期']),
            ('花生白绢病', 'disease', [('播种期', '根据土传病害、地下害虫', '选用芸苔素内酯'), ('开花下针至饱果成熟期', '花生封垄前', '在盛花末期')], ['封垄前']),
            ('花生根腐病', 'disease', [('苗期', '茎腐病、根腐病、冠腐病', '对蚜虫'), ('开花下针至饱果成熟期', '花生封垄前', '在盛花末期')], ['发病初期']),
            ('花生地下害虫', 'pest', [('播种期', '播种时可沟施', '2．苗期'), ('苗期', '蛴螬可选用', '选用芸苔素内酯'), ('开花下针期', '田间地下害虫发生严重时', '四、注意事项')], ['开花下针期']),
            ('花生棉铃虫', 'pest', [('开花下针至饱果成熟期', '在甜菜夜蛾、棉铃虫、斜纹夜蛾', '田间地下害虫发生严重时')], ['低龄幼虫期']),
        ]),
        '油菜': ('2026年冬油菜春季病虫害防控技术方案', [
            ('油菜菌核病', 'disease', [('蕾薹期', '菌核病常年重发区', '霜霉病重发田块'), ('花期', '菌核病重发区全面落实', '（三）油菜青角期')], ['80%', '50%']),
            ('油菜霜霉病', 'disease', [('蕾薹期', '霜霉病重发田块', '同时，可喷施'), ('青角期', '油菜霜霉病病株率', '四、注意事项')], ['20%', '1—2次']),
            ('油菜蚜虫', 'pest', [('蕾薹期', '当田间明显可见蚜虫危害时', '菌核病常年重发区'), ('青角期', '当田间有蚜枝率', '田间白粉病')], ['10%']),
            ('油菜白粉病', 'disease', [('青角期', '田间白粉病、黑斑病发病株率', '油菜霜霉病')], ['20%']),
        ]),
    }
    pending, manifest, proofs = [], [], []
    for crop, (scheme, cards) in schemes.items():
        path = AGRI / 'raw/植保技术方案' / (scheme + '.md')
        raw = path.read_bytes()
        text = raw.decode('utf-8')
        url = re.search(r'原文链接：(https?://[^\s]+)', text).group(1)
        summary = next((WIKI / 'sources').glob(scheme + '*_摘要.md'))
        notes = text[text.index('四、注意事项'):].strip()
        for title, category, selectors, conditions in cards:
            fragments = []
            for phase, begin, end in selectors:
                start = text.index(begin, text.index('三、防控措施'))
                stop = text.index(end, start)
                fragment = text[start:stop].strip()
                assert fragment in text
                fragments.append((phase, fragment))
            metadata = {'status': 'published', 'category': category, 'crop': crop,
                        'pest_disease': title, 'source_year': 2026, 'url': url}
            scope = '仅适用于冬油菜春季方案所列区域和时期。' if crop == '油菜' else f'适用于{crop}方案所列区域和时期。'
            content = f'# {title}\n\n本页摘录全国农技中心《{scheme}》相关防控段落。{scope}不作为实时发生预报，不补写原文没有的症状或剂量。\n\n'
            content += '<!-- knowledge-meta: ' + json.dumps(metadata, ensure_ascii=False) + ' -->\n\n'
            for phase, fragment in fragments:
                content += f'## 防控措施：{phase}（原文摘录）\n\n{fragment}\n\n'
            content += f'## 适用条件与注意事项（原文摘录）\n\n{notes}\n\n'
            content += '涉及多种病虫的合并段落保留原貌，防控对象、药剂、时期与条件须对应阅读。\n\n'
            content += f'相关概念：[[科学用药]]、[[生物防治]]。\n\n原文链接：{url}\n\n来源：[[sources/{summary.stem}]]\n'
            target = WIKI / 'concepts' / (title + '.md')
            if target.exists() and target.read_text(encoding='utf-8') != content:
                raise RuntimeError(f'Review existing page: {target}')
            pending.append((target, content))
            manifest.append({'path': 'concepts/' + target.name, 'title': title, 'category': category,
                             'crop': crop, 'pest_disease': title, 'source_year': 2026,
                             'source_url': url, 'expected_conditions': conditions})
            proofs.append({'title': title, 'raw': str(path.relative_to(AGRI)),
                           'raw_sha256': hashlib.sha256(raw).hexdigest(),
                           'fragments': [{'phase': phase, 'text': fragment} for phase, fragment in fragments],
                           'notes': notes, 'exact_source_match': True})
    OUT.mkdir(parents=True, exist_ok=True)
    for target, content in pending:
        target.write_text(content, encoding='utf-8')
    (OUT / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    (OUT / 'excerpt-proof.json').write_text(json.dumps(proofs, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'new_cards': len(manifest), 'crops': list(schemes)}, ensure_ascii=False))


if __name__ == '__main__':
    main()
