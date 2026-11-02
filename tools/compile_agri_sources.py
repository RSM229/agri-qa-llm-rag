"""Compile attributable local source text; never rewrite raw files or invent facts."""
from __future__ import annotations

import hashlib
import html
import json
import re
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / 'agri-wiki/raw'
WIKI = ROOT / 'agri-wiki/wiki'


def digest(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def policy(title, path=''):
    if re.search(r'交易会|交流会|研讨会|培训班|公示|征集|招聘|招标|会议通知|评审|名单|通报|座谈会|建议的答复|提案.*答复|召开|举办|成立.*委员会', title):
        return 'archive'
    if re.search(r'预报|预警|发生趋势|发生动态|发生情况|虫情|周报|月报|快报|监测信息', title) or '气象预警' in path:
        return 'historical'
    return 'technical'


def parse_source(path):
    text = path.read_text(encoding='utf-8-sig')
    title = next((s[2:].strip() for s in text.splitlines() if s.startswith('# ')), path.stem)
    urls = re.findall(r'https?://[^\s<>\]\)）`"]+', text[:2500])
    source_lines = [s for s in text.splitlines()[:25] if re.search(r'原文|链接|网址|URL', s, re.I)]
    article_urls = re.findall(r'https?://[^\s<>\]\)）`"]+', '\n'.join(source_lines))
    url = next((u for u in article_urls + urls if urlsplit(u).path not in ('', '/')), '')
    if url:
        parts = urlsplit(url)
        url = urlunsplit((parts.scheme, parts.netloc.lower(), parts.path, parts.query, ''))
    date_match = re.search(r'(?:发布日期|发布时间|日期|时间)[^\n\d]{0,15}(\d{4}[-年./]\d{1,2}[-月./]\d{1,2}日?)', text[:2500])
    date = date_match.group(1) if date_match else ''
    body = text.split('\n---', 1)[1] if '\n---' in text else text
    body = re.sub(r'<!--.*?-->', '', body, flags=re.S)
    body = re.sub(r'<(?:script|style)\b[^>]*>.*?</(?:script|style)>', '', body, flags=re.S|re.I)
    body = re.sub(r'<[^>]+>', '', body)
    body = html.unescape(body)
    lines = []
    for line in body.splitlines():
        if re.match(r'^\s*(?:>|-)?\s*(?:\*\*)?(?:来源|原文|发布|栏目|抓取|文件|附件下载|图片链接|网址)', line):
            continue
        if re.search(r'联系电话|联系人[：:]|电子邮[件箱]|电子信箱|传真[：:]|邮编[：:]', line):
            continue
        if line.strip().startswith(('# '+title, '![')) or line.strip() in ('---', ''):
            continue
        lines.append(line.rstrip())
    body = '\n\n'.join(lines).strip()
    body = re.sub(r'!\[[^\]]*\]\([^)]*\)', '', body)
    for attachment in path.parent.glob('*_extracted.txt'):
        attachment_title = attachment.stem.removesuffix('_extracted')
        if attachment_title in title:
            extracted = attachment.read_text(encoding='utf-8').replace('\x00', '')
            body += f'\n\n## 附件正文：{attachment_title}\n\n原始提取文件：{attachment.name}\n\n' + extracted
    reason = ''
    if not url:
        reason = '缺少可追溯的原文链接'
    elif re.search(r'正文无文字|正文以图片|暂无正文|提取失败|仅.*图片', body) or len(re.sub(r'\s', '', body)) < 120:
        reason = '正文不足或仅有图片，需人工核读'
    elif '\ufffd' in body:
        reason = '正文含解码异常'
    return dict(title=title, url=url, date=date, body=body, reason=reason,
                policy=policy(title, path.as_posix()))


def compile_sources():
    report = {'published': [], 'review': [], 'duplicates': [], 'excluded': [], 'existing': [], 'attachments': []}
    existing = list((WIKI / 'sources').glob('*.md'))
    manual = {p: p.read_text(encoding='utf-8') for p in existing
              if '<!-- compiled-source:' not in p.read_text(encoding='utf-8')}
    concepts = list((WIKI / 'concepts').glob('*.md')) + list((WIKI / 'entities').glob('*.md'))
    seen = {}
    # Shortest path first prefers original collection over copies in deeper folders.
    paths = sorted(RAW.rglob('*.md'), key=lambda p: (len(p.parts), p.as_posix()))
    for path in paths:
        rel = path.relative_to(ROOT / 'agri-wiki').as_posix()
        if path.name.lower() in ('readme.md', '_index.md', '专利.md') or 'training_data' in path.parts:
            report['excluded'].append({'path': rel, 'reason': '抓取清单、索引或衍生训练数据'})
            continue
        try:
            item = parse_source(path)
        except (UnicodeError, OSError) as exc:
            report['review'].append({'path': rel, 'reason': str(exc)})
            continue
        key = digest(re.sub(r'\s|[*#`]', '', item['body']))
        # Same URL with different content is a conflict, never silently overwrite.
        if item['url'] and item['url'] in seen and seen[item['url']][1] != key:
            item['reason'] = '同一来源有不同正文版本，需人工比较'
        if key in seen:
            report['duplicates'].append({'path': rel, 'canonical': seen[key][0]})
            continue
        if not item['reason']:
            seen[key] = (rel, key)
            if item['url']:
                seen[item['url']] = (rel, key)
        matched = next((p for p, t in manual.items() if rel in t or
                        (path.name in t and item['title'].replace(' ', '') in t.replace(' ', ''))), None)
        if matched and not any(a.stem.removesuffix('_extracted') in item['title'] for a in path.parent.glob('*_extracted.txt')):
            report['existing'].append({'path': rel, 'page': matched.relative_to(WIKI).as_posix()})
            continue
        page = WIKI / 'sources' / (re.sub(r'[\\/:*?"<>|]', '_', item['title'])[:85] + '_' + digest(rel)[:10] + '_摘要.md')
        links = [f'[[{p.relative_to(WIKI).with_suffix("").as_posix()}]]' for p in concepts
                 if p.stem in item['title'] + item['body']]
        sentences = [s.strip(' *#\t') for s in re.split(r'(?<=[。！？])|\n+', item['body']) if len(s.strip()) >= 25]
        points = sentences[:5]
        if len(points) < 3 and not item['reason']:
            item['reason'] = '可提取完整关键句不足3条，需人工核读'
        status = 'draft' if item['reason'] else 'published'
        meta = {'status': status, 'policy': item['policy'], 'date': item['date'], 'url': item['url'], 'raw': rel}
        note = {'technical': '技术资料；保留原文适用范围及发布日期。',
                'historical': '历史预报资料，仅用于历史问题，不代表当前虫情或气象。',
                'archive': '归档通知，仅供资料查阅，不参与农业问答。'}[item['policy']]
        content = f'# {item["title"]}\n\n<!-- compiled-source: {digest(rel)} -->\n<!-- knowledge-meta: {json.dumps(meta, ensure_ascii=False)} -->\n\n'
        if status == 'draft' or item['policy'] == 'archive':
            content += '<!-- rag:exclude -->\n\n'
        content += f'{note}\n\n- 原始文件：`{rel}`\n- 原文链接：{item["url"] or "待核实"}\n- 发布日期：{item["date"] or "原文未标明"}\n'
        if item['reason']:
            content += f'- 待审核原因：{item["reason"]}\n'
        content += '\n## 核心观点（原文摘录）\n\n' + '\n'.join('- '+s for s in points)
        content += '\n\n## 主要概念和实体\n\n' + ('、'.join(links) or '未匹配到现有概念页；以原文为准。')
        content += '\n\n## 整理正文（保留原文数值）\n\n' + item['body']
        content += f'\n\n## 依据来源\n\n来源：`{rel}`；{item["url"]}\n'
        if not page.exists() or page.read_text(encoding='utf-8') != content:
            page.write_text(content, encoding='utf-8')
        report['review' if item['reason'] else 'published'].append(
            {'path': rel, 'page': page.relative_to(WIKI).as_posix(), 'policy': item['policy'], 'reason': item['reason']})
    for path in sorted(RAW.rglob('*')):
        if path.suffix.lower() in ('.pdf', '.jpg', '.png'):
            report['attachments'].append({'path': path.relative_to(ROOT / 'agri-wiki').as_posix(),
                'reason': '已存在对应Markdown或TXT提取正文' if path.suffix.lower() == '.pdf' else '图片正文待人工核读，不自动发布OCR结果'})
    # Preserve hand-curated directory; regenerate only this compiler's section.
    index = ROOT / 'agri-wiki/index.md'
    current = index.read_text(encoding='utf-8').split('\n<!-- compiled-index -->')[0].rstrip()
    pages = sorted(p for p in (WIKI / 'sources').glob('*.md') if '<!-- compiled-source:' in p.read_text(encoding='utf-8'))
    block = '\n\n<!-- compiled-index -->\n## 补充来源资料（含待审核）\n\n'
    block += '\n'.join(f'- [[sources/{p.stem}]]' for p in pages) + '\n'
    index.write_text(current + block, encoding='utf-8')
    for concept in concepts:
        additions = [r['page'] for r in report['published']
                     if concept.stem in Path(r['path']).stem and r['policy'] == 'technical']
        text = concept.read_text(encoding='utf-8').split('\n<!-- compiled-backlinks -->')[0].rstrip()
        if additions:
            text += '\n\n<!-- compiled-backlinks -->\n## 新增来源（各自适用范围见原文）\n\n'
            text += '\n'.join('来源：[[' + str(Path(p).with_suffix('')).replace('\\', '/') + ']]' for p in additions)
        text += '\n'
        if concept.read_text(encoding='utf-8') != text:
            concept.write_text(text, encoding='utf-8')
    return report


if __name__ == '__main__':
    result = compile_sources()
    print(json.dumps({k: len(v) for k, v in result.items()}, ensure_ascii=False))
