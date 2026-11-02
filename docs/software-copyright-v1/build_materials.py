"""Generate local review drafts; never upload, sign, or submit an application."""
from pathlib import Path
import csv, hashlib, json, re, subprocess, math
from importlib import metadata

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent
EVIDENCE = OUT / 'evidence'
EVIDENCE.mkdir(exist_ok=True)
NAME = 'AI赋农农业病虫害智能问答与辅助诊断系统'
VERSION = 'V1.0'
DATE = '2026-09-21'

def git(*args):
    p = subprocess.run(['git', *args], cwd=ROOT, capture_output=True)
    return p.stdout if p.returncode == 0 else b''

def write_csv(name, rows, fields):
    with (EVIDENCE/name).open('w', encoding='utf-8-sig', newline='') as f:
        w=csv.DictWriter(f, fieldnames=fields); w.writeheader(); w.writerows(rows)

def main():
    paths = sorted([* (ROOT/'backend/app').rglob('*.py'),
                    *(ROOT/'frontend/src').rglob('*.vue'),
                    *(ROOT/'frontend/src').rglob('*.ts'),
                    *(ROOT/'frontend/src').rglob('*.scss')], key=lambda p:p.relative_to(ROOT).as_posix())
    # Deterministic complete application-code scope; excludes dependencies/data/builds.
    manifests=[]; source=[]; alerts=[]
    earliest=git('rev-list','--reverse','HEAD','--','backend/app/main.py').decode().splitlines()
    baseline=earliest[0] if earliest else ''
    for p in paths:
        rel=p.relative_to(ROOT).as_posix(); raw=p.read_bytes()
        text=raw.decode('utf-8-sig'); lines=text.splitlines()
        old=git('show',f'{baseline}:{rel}') if baseline else b''
        old_text=old.decode('utf-8-sig',errors='replace').replace('\r\n','\n')
        current=text.replace('\r\n','\n')
        state='基线无同路径文件' if not old else ('与基线文本相同' if current==old_text else '与基线文本不同')
        manifests.append({'path':rel,'sha256':hashlib.sha256(raw).hexdigest(),
                          'physical_lines':len(lines),'nonblank_lines':sum(bool(x.strip()) for x in lines),
                          'baseline_comparison':state,'ownership':'用户确认自研；未作外部代码相似性检索'})
        for n,line in enumerate(lines,1):
            # Output locations only, never suspicious credential values.
            if re.search(r'(?:sk-[A-Za-z0-9_-]{16,}|AIza[A-Za-z0-9_-]{20,}|-----BEGIN .*PRIVATE KEY-----)',line):
                alerts.append({'path':rel,'line':n,'kind':'疑似凭据'})
            m=re.search(r'''(?i)(?:password|secret_key|api_key|access_token)\s*(?::\s*str\s*)?=\s*["']([^"']+)["']''',line)
            if m and m.group(1) not in ('','your_key','your-secret-key-change-in-production'):
                alerts.append({'path':rel,'line':n,'kind':'需检查的硬编码配置，不代表真实凭据'})
            source.append({'path':rel,'line':n,'text':line})
    write_csv('source_manifest.csv',manifests,list(manifests[0]))
    write_csv('sensitive_locations.csv',alerts,['path','line','kind'])
    (EVIDENCE/'git_history.txt').write_bytes(git('log','--all','--format=%h %ad %an %s','--date=iso-strict'))
    summary={'date':DATE,'head':git('rev-parse','HEAD').decode().strip(),'baseline':baseline,
             'scope':['backend/app/**/*.py','frontend/src/**/*.vue','frontend/src/**/*.ts','frontend/src/**/*.scss'],
             'files':len(paths),'physical_lines':sum(x['physical_lines'] for x in manifests),
             'nonblank_lines':sum(x['nonblank_lines'] for x in manifests),
             'comparison':{k:sum(x['baseline_comparison']==k for x in manifests) for k in sorted(set(x['baseline_comparison'] for x in manifests))},
             'sensitive_location_count':len(alerts),
             'user_statement':{'name':'蔡水梅','development':'个人独立开发','backup':'agri-qa-llm-rag-master 是本人此前开发项目的备份','agreement':'用户称未签成果归属协议','applicant_type':'个人','publication':'存在内网穿透网站，其他不确定'},
             'unconfirmed':['实际开发完成日期','发表状态、首次发表日期和地点','是否涉及职务开发或其他实际贡献者','学校适用管理规定（如有）'],
             'limits':'Git作者名及日期不等于法律权属或首次发表证明；本次非全网代码查重。'}
    (EVIDENCE/'audit_summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
    # Read direct installed package metadata, without importing application or models.
    deps=[]
    pkg=json.loads((ROOT/'frontend/package.json').read_text(encoding='utf-8'))
    for kind in ('dependencies','devDependencies'):
        for name,declared in pkg[kind].items():
            f=ROOT/'frontend/node_modules'/name/'package.json'
            d=json.loads(f.read_text(encoding='utf-8')) if f.exists() else {}
            lic=d.get('license','未在本地核实')
            deps.append({'ecosystem':'npm','name':name,'declared':declared,'installed':d.get('version','未核实'),
                         'license_evidence':json.dumps(lic,ensure_ascii=False) if isinstance(lic,dict) else str(lic),
                         'evidence':str(f.relative_to(ROOT)) if f.exists() else 'frontend/package.json（仅依赖声明）'})
    site=ROOT/'backend/venv/Lib/site-packages'
    installed={re.sub(r'[-_.]+','-',d.metadata.get('Name','')).lower():d for d in metadata.distributions(path=[str(site)])}
    for line in (ROOT/'backend/requirements.txt').read_text(encoding='utf-8').splitlines():
        m=re.match(r'^([\w-]+)(?:\[[^\]]+\])?==(.+)$',line)
        if not m: continue
        name,ver=m.groups(); d=installed.get(re.sub(r'[-_.]+','-',name).lower())
        lic='未在本地核实'
        if d:
            lic=d.metadata.get('License-Expression') or d.metadata.get('License') or '; '.join(x for x in d.metadata.get_all('Classifier',[]) if x.startswith('License ::')) or lic
            lic=' '.join(lic.split())[:300]
        deps.append({'ecosystem':'python','name':name,'declared':ver,'installed':d.version if d else '未核实',
                     'license_evidence':lic,'evidence':'backend/venv/Lib/site-packages/*dist-info/METADATA' if d else 'backend/requirements.txt（仅依赖声明）'})
    write_csv('direct_dependency_licenses.csv',deps,list(deps[0]))
    print(json.dumps(summary,ensure_ascii=False,indent=2))
    if alerts:
        print('Sensitive locations require review before source export. No source export performed.')
        return
    build_documents(source,summary)

def build_documents(source,summary):
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas
    from reportlab.lib.pagesizes import A4
    from docx import Document
    from docx.shared import Pt, Mm
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    pdfmetrics.registerFont(TTFont('Song',r'C:\Windows\Fonts\simsun.ttc',subfontIndex=0))
    width,height=A4
    def wrap(text,size,max_width):
        chunks=[]; buf=''
        for ch in text.expandtabs(4):
            if buf and pdfmetrics.stringWidth(buf+ch,'Song',size)>max_width:
                chunks.append(buf); buf=''
            buf+=ch
        if buf: chunks.append(buf)
        return chunks or ['']
    def distribute(rows,minimum,maximum=None):
        count=max(1,math.ceil(len(rows)/maximum) if maximum else len(rows)//minimum); q,r=divmod(len(rows),count); pages=[]; offset=0
        for i in range(count):
            n=q+(i<r); pages.append(rows[offset:offset+n]); offset+=n
        return pages
    def output_pages(stem,pages,code=False):
        size=8.5 if code else 10.5; leading=11.2 if code else 18
        doc=Document(); sec=doc.sections[0]
        sec.page_width=Mm(210); sec.page_height=Mm(297)
        sec.top_margin=Mm(24); sec.bottom_margin=Mm(20); sec.left_margin=Mm(18); sec.right_margin=Mm(18)
        normal=doc.styles['Normal']; normal.font.name='SimSun'; normal.font.size=Pt(size)
        normal.element.rPr.rFonts.set(qn('w:eastAsia'),'宋体')
        normal.paragraph_format.space_after=Pt(0); normal.paragraph_format.space_before=Pt(0)
        normal.paragraph_format.line_spacing=Pt(leading)
        normal.paragraph_format.widow_control=False
        sec.header.paragraphs[0].text=f'{NAME} {VERSION}｜{stem}（核对稿）'
        sec.header.paragraphs[0].runs[0].font.size=Pt(8)
        footer=sec.footer.paragraphs[0]; footer.alignment=2
        footer.add_run('第 ')
        fld=OxmlElement('w:fldSimple'); fld.set(qn('w:instr'),'PAGE'); footer._p.append(fld)
        footer.add_run(' 页')
        c=canvas.Canvas(str(OUT/f'{stem}.pdf'),pagesize=A4)
        c.setTitle(f'{NAME} {VERSION} {stem}（核对稿）')
        for i,page in enumerate(pages):
            if i: doc.add_page_break()
            c.setFont('Song',8); c.drawString(51,height-35,f'{NAME} {VERSION}｜{stem}（核对稿）')
            c.setFont('Song',size)
            for j,row in enumerate(page):
                line=row['text'] if isinstance(row,dict) else row
                c.drawString(51,height-70-j*leading,line)
                doc.add_paragraph(line)
            c.setFont('Song',8); c.drawRightString(width-51,30,f'第 {i+1} 页 / 共 {len(pages)} 页')
            c.showPage()
        c.save(); doc.save(OUT/f'{stem}.docx')
        return {'pages':len(pages),'min_printed_lines':min(map(len,pages)),'max_printed_lines':max(map(len,pages))}
    # Omit only blank lines in the printout; exact original bytes remain in snapshot.
    rows=[]
    for entry in source:
        if not entry['text'].strip(): continue
        for part,line in enumerate(wrap(entry['text'],8.5,width-102),1):
            rows.append({**entry,'text':line,'continuation':part})
    pages=distribute(rows,55)
    selected=list(range(len(pages))) if len(pages)<=60 else list(range(30))+list(range(len(pages)-30,len(pages)))
    exports=[pages[i] for i in selected]
    mapping=[]
    for output_page,full_page in enumerate(selected,1):
        for printed_line,row in enumerate(pages[full_page],1):
            mapping.append({'output_page':output_page,'full_listing_page':full_page+1,'printed_line':printed_line,
                            'path':row['path'],'original_line':row['line'],'continuation':row['continuation']})
    write_csv('source_page_map.csv',mapping,list(mapping[0]))
    # Full source snapshot is local review evidence, not an extra submission.
    snapshot=EVIDENCE/'source_snapshot'; snapshot.mkdir(exist_ok=True)
    for rel in sorted(set(x['path'] for x in source)):
        dest=snapshot/rel; dest.parent.mkdir(parents=True,exist_ok=True); dest.write_bytes((ROOT/rel).read_bytes())
    checks={'source':output_pages('03_源程序鉴别材料_前后各30页',exports,True),
            'full_listing_pages':len(pages),'full_listing_first_last_selection':selected,
            'source_policy':'全应用代码按相对路径排序，打印时去除空白行，长行仅排版折行，不删非空源码。原始字节保存在快照，原行号映射另附；不将排版折行计入源程序量。'}
    content=json.loads((OUT/'document_content.json').read_text(encoding='utf-8'))
    for stem,paragraphs in content.items():
        plain=[]
        for p in paragraphs: plain.extend(wrap(p,10.5,width-102))
        chunks=distribute(plain,32,36)
        checks[stem]=output_pages(stem,chunks)
        (OUT/f'{stem}.md').write_text('\n\n'.join(paragraphs)+'\n',encoding='utf-8')
    (EVIDENCE/'layout_checks.json').write_text(json.dumps(checks,ensure_ascii=False,indent=2),encoding='utf-8')
    print('Documents generated; see evidence/layout_checks.json')

if __name__=='__main__': main()
