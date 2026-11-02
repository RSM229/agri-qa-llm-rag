"""将 Markdown 技术报告转换为 Word (.docx) 文档。

用法: python -m tools.md2docx <input.md> <output.docx>
依赖: python-docx
"""
import re
import sys

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor, Inches


def set_cn_font(run, name="宋体", size=None, bold=None, color=None, mono=False):
    """设置中文字体(需同时设置 w:eastAsia)。"""
    if mono:
        run.font.name = "Consolas"
        r = run._element.rPr.rFonts if run._element.rPr is not None else None
        rPr = run._element.get_or_add_rPr()
        rFonts = rPr.find(qn("w:rFonts"))
        if rFonts is None:
            rFonts = rPr.makeelement(qn("w:rFonts"), {})
            rPr.append(rFonts)
        rFonts.set(qn("w:eastAsia"), name)
    else:
        run.font.name = name
        r = run._element.rPr
        if r is not None:
            rFonts = r.find(qn("w:rFonts"))
            if rFonts is not None:
                rFonts.set(qn("w:eastAsia"), name)
    if size:
        run.font.size = Pt(size)
    if bold is not None:
        run.font.bold = bold
    if color:
        run.font.color.rgb = RGBColor(*color)


def add_runs_with_markdown(paragraph, text, base_size):
    """解析 inline markdown(**bold** / `code` / _italic_) 并分段添加 runs。"""
    # 先处理 bold + code,用占位符
    tokens = re.split(r"(\*\*.+?\*\*|`[^`]+`)", text)
    for tok in tokens:
        if not tok:
            continue
        if tok.startswith("**") and tok.endswith("**"):
            run = paragraph.add_run(tok[2:-2])
            set_cn_font(run, size=base_size, bold=True)
        elif tok.startswith("`") and tok.endswith("`"):
            run = paragraph.add_run(tok[1:-1])
            set_cn_font(run, mono=True, size=base_size - 1)
        else:
            run = paragraph.add_run(tok)
            set_cn_font(run, size=base_size)


def style_table(table):
    try:
        table.style = "Table Grid"
    except Exception:
        pass


def add_table(doc, rows):
    """rows: list of list of str (含分隔行,需过滤)。"""
    # 过滤 markdown 分隔行 (| --- |)
    header = None
    body = []
    for r in rows:
        cells = [c.strip() for c in r]
        if all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
            continue
        if header is None:
            header = cells
        else:
            body.append(cells)
    n_cols = len(header) if header else max((len(r) for r in body), default=1)
    table = doc.add_table(rows=1, cols=n_cols)
    style_table(table)
    if header:
        hdr = table.rows[0].cells
        for j, txt in enumerate(header):
            p = hdr[j].paragraphs[0]
            add_runs_with_markdown(p, txt, 10)
            for run in p.runs:
                run.font.bold = True
    for row in body:
        cells = table.add_row().cells
        for j in range(n_cols):
            txt = row[j] if j < len(row) else ""
            add_runs_with_markdown(cells[j].paragraphs[0], txt, 10.5)


def convert(md_path, out_path):
    with open(md_path, encoding="utf-8") as f:
        lines = f.read().splitlines()

    doc = Document()
    # 设置默认字体
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style._element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")

    in_code = False
    code_buf = []
    table_rows = []
    in_table = False
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        stripped = line.strip()

        # 代码块
        if stripped.startswith("```"):
            if not in_code:
                in_code = True
                code_buf = []
            else:
                # 结束代码块
                para = doc.add_paragraph()
                para.paragraph_format.keep_together = True
                run = para.add_run("\n".join(code_buf))
                set_cn_font(run, name="宋体", size=9, mono=True)
                # 给代码加浅灰底
                pPr = para._p.get_or_add_pPr()
                shd = pPr.makeelement(qn("w:shd"), {qn("w:val"): "clear",
                                                    qn("w:fill"): "F2F2F2"})
                pPr.append(shd)
                in_code = False
            i += 1
            continue
        if in_code:
            code_buf.append(line)
            i += 1
            continue

        # 表格侦测:行以 | 开头/结尾
        is_table_line = stripped.startswith("|") and stripped.endswith("|") and "|" in stripped[1:-1]
        if is_table_line:
            if not in_table:
                table_rows = []
                in_table = True
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            table_rows.append(cells)
            i += 1
            continue
        elif in_table:
            add_table(doc, table_rows)
            in_table = False
            table_rows = []

        # 标题
        m = re.match(r"^(#{1,6})\s+(.*)$", line)
        if m:
            level = len(m.group(1))
            title = re.sub(r"`([^`]+)`", r"\1", m.group(2).strip())
            h = doc.add_heading("", level=min(level, 4))
            h.alignment = WD_ALIGN_PARAGRAPH.CENTER if level == 1 else WD_ALIGN_PARAGRAPH.LEFT
            run = h.add_run(title)
            set_cn_font(run, size={1: 18, 2: 14, 3: 12, 4: 11}.get(level, 11),
                        bold=True, color=(0x1F, 0x3B, 0x5B) if level <= 3 else (0, 0, 0))
            i += 1
            continue

        # 水平线
        if re.fullmatch(r"-{3,}|\*{3,}|_{3,}", stripped):
            para = doc.add_paragraph()
            para.add_run("")
            i += 1
            continue

        # 有序/无序列表
        m_ul = re.match(r"^\s*[-*]\s+(.*)$", line)
        m_ol = re.match(r"^\s*(\d+)\.\s+(.*)$", line)
        if m_ul or m_ol:
            content = (m_ul.group(1) if m_ul else m_ol.group(2)).strip()
            para = doc.add_paragraph(style="List Bullet" if m_ul else "List Number")
            add_runs_with_markdown(para, content, 11)
            i += 1
            continue

        # 普通段落
        if stripped == "":
            i += 1
            continue
        para = doc.add_paragraph()
        add_runs_with_markdown(para, line, 11)
        # 斜体整行(尾注)
        if line.startswith("*") and line.endswith("*") and not line.startswith("**"):
            for run in para.runs:
                run.font.italic = True
        i += 1

    # 收尾表格
    if in_table:
        add_table(doc, table_rows)

    doc.save(out_path)
    print(f"[done] 已生成: {out_path}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("用法: python -m tools.md2docx <input.md> <output.docx>")
        sys.exit(1)
    convert(sys.argv[1], sys.argv[2])
