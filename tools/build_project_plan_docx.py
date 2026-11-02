"""将项目计划书 Markdown 排版为正式的项目计划书 DOCX。

特点：封面、项目概览、执行摘要、目录、页眉页脚、项目计划书式层级、表格和提交核验页。
用法：py -3 tools/build_project_plan_docx.py input.md output.docx [logo.png]
"""
import re
import sys
from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK, WD_LINE_SPACING
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor


GREEN = "1B6E45"
DARK = "1F2937"
LIGHT_GREEN = "EAF5EE"
LIGHT_GRAY = "F4F6F8"


def set_cell_shading(cell, fill):
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = tc_pr.find(qn("w:shd"))
    if shd is None:
        shd = OxmlElement("w:shd")
        tc_pr.append(shd)
    shd.set(qn("w:fill"), fill)


def set_cell_border(cell, **kwargs):
    tc = cell._tc
    tc_pr = tc.get_or_add_tcPr()
    borders = tc_pr.first_child_found_in("w:tcBorders")
    if borders is None:
        borders = OxmlElement("w:tcBorders")
        tc_pr.append(borders)
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        if edge in kwargs:
            tag = "w:" + edge
            element = borders.find(qn(tag))
            if element is None:
                element = OxmlElement(tag)
                borders.append(element)
            for key in ["val", "sz", "space", "color"]:
                if key in kwargs[edge]:
                    element.set(qn("w:" + key), str(kwargs[edge][key]))


def set_run_font(run, name="宋体", size=11, bold=None, color=None, italic=None):
    run.font.name = name
    run._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), name)
    run.font.size = Pt(size)
    if bold is not None:
        run.bold = bold
    if italic is not None:
        run.italic = italic
    if color:
        run.font.color.rgb = RGBColor.from_string(color)


def clean_inline(text):
    text = re.sub(r"\[([^\]]+)\]\([^\)]+\)", r"\1", text)
    text = text.replace("**", "").replace("`", "")
    return text.strip()


def add_inline(paragraph, text, size=11, color=DARK):
    parts = re.split(r"(\*\*.+?\*\*|`[^`]+`)", text)
    for part in parts:
        if not part:
            continue
        bold = part.startswith("**") and part.endswith("**")
        code = part.startswith("`") and part.endswith("`")
        value = part[2:-2] if bold else part[1:-1] if code else part
        run = paragraph.add_run(value)
        set_run_font(run, "Consolas" if code else "宋体", size - 0.5 if code else size,
                     bold=bold, color=color)


def set_paragraph(paragraph, before=0, after=6, line=1.35, first_indent=True):
    fmt = paragraph.paragraph_format
    fmt.space_before = Pt(before)
    fmt.space_after = Pt(after)
    fmt.line_spacing = line
    if first_indent:
        fmt.first_line_indent = Pt(22)


def add_field(paragraph, instruction):
    run = paragraph.add_run()
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = instruction
    separate = OxmlElement("w:fldChar")
    separate.set(qn("w:fldCharType"), "separate")
    text = OxmlElement("w:t")
    text.text = "1"
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run._r.append(begin)
    run._r.append(instr)
    run._r.append(separate)
    run._r.append(text)
    run._r.append(end)
    set_run_font(run, "宋体", 9, color="7A7A7A")


def add_table(doc, rows):
    if not rows:
        return
    table = doc.add_table(rows=1, cols=len(rows[0]))
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.style = "Table Grid"
    table.autofit = True
    for i, row in enumerate(rows):
        cells = table.rows[0].cells if i == 0 else table.add_row().cells
        for j, value in enumerate(row):
            cell = cells[j]
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            set_cell_border(cell, top={"val": "single", "sz": 4, "color": "D8DEE4"},
                            bottom={"val": "single", "sz": 4, "color": "D8DEE4"},
                            left={"val": "single", "sz": 4, "color": "D8DEE4"},
                            right={"val": "single", "sz": 4, "color": "D8DEE4"})
            if i == 0:
                set_cell_shading(cell, GREEN)
            elif i % 2 == 0:
                set_cell_shading(cell, LIGHT_GRAY)
            p = cell.paragraphs[0]
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER if i == 0 else WD_ALIGN_PARAGRAPH.LEFT
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.space_before = Pt(2)
            p.paragraph_format.line_spacing = 1.1
            add_inline(p, clean_inline(value), size=9.5,
                       color="FFFFFF" if i == 0 else DARK)
            for run in p.runs:
                run.bold = i == 0
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


def parse_md(lines):
    title = next((re.match(r"^#\s+(.+)$", x).group(1) for x in lines if re.match(r"^#\s+", x)), "项目计划书")
    subtitle = next((re.match(r"^##\s+(.+)$", x).group(1) for x in lines if re.match(r"^##\s+", x)), "")
    metadata = []
    for line in lines:
        if line.startswith("**") and "：**" in line:
            m = re.match(r"\*\*(.+?)：\*\*(.*)$", line.strip())
            if m:
                metadata.append((m.group(1), m.group(2).strip()))
    return title, subtitle, metadata


def add_heading(doc, text, level):
    h = doc.add_paragraph()
    h.paragraph_format.keep_with_next = True
    h.paragraph_format.space_before = Pt(13 if level == 1 else 8)
    h.paragraph_format.space_after = Pt(6)
    h.paragraph_format.line_spacing = 1.1
    h.paragraph_format.first_line_indent = Pt(0)
    run = h.add_run(clean_inline(text))
    if level == 1:
        set_run_font(run, "黑体", 15, bold=True, color=GREEN)
        p_pr = h._p.get_or_add_pPr()
        p_bdr = OxmlElement("w:pBdr")
        bottom = OxmlElement("w:bottom")
        bottom.set(qn("w:val"), "single")
        bottom.set(qn("w:sz"), "8")
        bottom.set(qn("w:space"), "4")
        bottom.set(qn("w:color"), GREEN)
        p_bdr.append(bottom)
        p_pr.append(p_bdr)
    else:
        set_run_font(run, "黑体", 12, bold=True, color=DARK)
    return h


def add_body_paragraph(doc, text, quote=False):
    p = doc.add_paragraph()
    set_paragraph(p, after=5, line=1.35, first_indent=not quote)
    if quote:
        p.paragraph_format.left_indent = Pt(18)
        p.paragraph_format.right_indent = Pt(12)
        p.paragraph_format.first_line_indent = Pt(0)
        p.paragraph_format.space_before = Pt(4)
        p.paragraph_format.space_after = Pt(8)
        set_cell_shading_dummy = p._p.get_or_add_pPr()
        shd = OxmlElement("w:shd")
        shd.set(qn("w:fill"), LIGHT_GREEN)
        set_cell_shading_dummy.append(shd)
    add_inline(p, clean_inline(text[1:].strip() if quote else text), size=10.8,
               color=GREEN if quote else DARK)
    return p


def add_figure(doc, image_path, caption):
    if not image_path.exists():
        return
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.space_after = Pt(3)
    p.add_run().add_picture(str(image_path), width=Inches(6.25))
    cap = doc.add_paragraph()
    cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    cap.paragraph_format.space_after = Pt(10)
    cap.paragraph_format.first_line_indent = Pt(0)
    add_inline(cap, caption, size=9.5, color="6B7280")


def configure_document(doc):
    sec = doc.sections[0]
    sec.top_margin = Inches(0.78)
    sec.bottom_margin = Inches(0.72)
    sec.left_margin = Inches(0.85)
    sec.right_margin = Inches(0.85)
    normal = doc.styles["Normal"]
    normal.font.name = "宋体"
    normal._element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")
    normal.font.size = Pt(10.8)
    normal.paragraph_format.line_spacing = 1.35
    settings = doc.settings._element
    update = OxmlElement("w:updateFields")
    update.set(qn("w:val"), "true")
    settings.append(update)


def add_header_footer(section, project_name):
    header = section.header.paragraphs[0]
    header.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    header.paragraph_format.space_after = Pt(2)
    run = header.add_run(project_name)
    set_run_font(run, "宋体", 8.5, color="7A7A7A")
    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = footer.add_run("— ")
    set_run_font(run, "宋体", 9, color="7A7A7A")
    add_field(footer, "PAGE")
    run = footer.add_run(" —")
    set_run_font(run, "宋体", 9, color="7A7A7A")


def build(md_path, out_path, logo_path=None):
    lines = Path(md_path).read_text(encoding="utf-8").splitlines()
    title, subtitle, metadata = parse_md(lines)
    doc = Document()
    configure_document(doc)
    add_header_footer(doc.sections[0], "AI赋农｜项目计划书")

    # Cover
    if logo_path and Path(logo_path).exists():
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_before = Pt(28)
        p.paragraph_format.space_after = Pt(20)
        p.add_run().add_picture(str(logo_path), width=Inches(1.25))
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(24)
    p.paragraph_format.space_after = Pt(8)
    run = p.add_run("项目计划书")
    set_run_font(run, "黑体", 20, bold=True, color=GREEN)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_after = Pt(8)
    run = p.add_run("参赛提交版")
    set_run_font(run, "宋体", 11, color="7A7A7A")
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(12)
    p.paragraph_format.space_after = Pt(28)
    run = p.add_run(clean_inline(subtitle))
    set_run_font(run, "黑体", 16, bold=True, color=DARK)

    table = doc.add_table(rows=0, cols=2)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.style = "Table Grid"
    cover_fields = metadata + [("编制时间", "2026年9月")]
    for key, value in cover_fields:
        cells = table.add_row().cells
        cells[0].text = key
        cells[1].text = clean_inline(value)
        set_cell_shading(cells[0], LIGHT_GREEN)
        for c in cells:
            c.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            set_cell_border(c, top={"val": "single", "sz": 4, "color": "D8DEE4"},
                            bottom={"val": "single", "sz": 4, "color": "D8DEE4"},
                            left={"val": "single", "sz": 4, "color": "D8DEE4"},
                            right={"val": "single", "sz": 4, "color": "D8DEE4"})
            for run in c.paragraphs[0].runs:
                set_run_font(run, "宋体", 10.5, bold=c is cells[0], color=DARK)
    doc.add_paragraph().paragraph_format.space_after = Pt(8)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(30)
    add_inline(p, "本计划书用于项目申报、评审和路演准备", size=9.5, color="7A7A7A")
    doc.add_page_break()

    # Contents page
    h = add_heading(doc, "目录", 1)
    h.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p = doc.add_paragraph()
    p.paragraph_format.first_line_indent = Pt(0)
    p.paragraph_format.space_before = Pt(14)
    add_field(p, 'TOC \\o "1-3" \\h \\z \\u')
    p = doc.add_paragraph()
    p.paragraph_format.first_line_indent = Pt(0)
    p.paragraph_format.space_before = Pt(18)
    add_inline(p, "提示：在 Word 中打开后，右键目录并选择“更新域”，即可刷新页码。", size=9.5, color="7A7A7A")
    doc.add_page_break()

    # Body parser
    asset_dir = Path(md_path).parent / "project_plan_assets"
    # Override legacy mojibake keys with the current UTF-8 section names.
    section_figures = {
        "摘要": [("web_login.png", "图1  AI赋农 Web 端登录与品牌入口")],
        "一、执行摘要": [("web_login.png", "图1  AI赋农 Web 端登录与品牌入口")],
        "二、产品与服务": [("web_chat.png", "图2  AI赋农智能问答工作台"), ("web_diagnosis.png", "图3  AI赋农智能病虫害诊断页面")],
        "三、技术方案与阶段成果": [("web_knowledge.png", "图4  农业垂直知识库检索与管理页面")],
    }
    section_figures = {
        "一、执行摘要": [("web_login.png", "图1  AI赋农 Web 端登录与品牌入口")],
        "二、产品与服务": [
            ("web_chat.png", "图2  AI赋农智能问答工作台"),
            ("web_diagnosis.png", "图3  AI赋农智能病虫害诊断页面"),
        ],
        "三、技术方案与阶段成果": [("web_knowledge.png", "图4  农业垂直知识库检索与管理页面")],
    }
    # 统一使用 UTF-8 中文键，兼容旧版本脚本中遗留的错误编码字典。
    section_figures = {
        "一、执行摘要": [("web_login.png", "图1  AI赋农 Web 端登录与品牌入口")],
        "二、产品与服务": [
            ("web_chat.png", "图2  AI赋农智能问答工作台"),
            ("web_diagnosis.png", "图3  AI赋农智能病虫害诊断页面"),
        ],
        "三、技术方案与阶段成果": [("web_knowledge.png", "图4  农业垂直知识库检索与管理页面")],
    }
    i = 0
    summary_done = False
    while i < len(lines):
        line = lines[i]
        if not line.strip() or line.startswith("# ") or line.startswith("**") or line.startswith("> 本版本"):
            i += 1
            continue
        m = re.match(r"^##\s+(.+)$", line)
        if m:
            heading = m.group(1).strip()
            if heading == "摘要":
                heading = "一、执行摘要"
            if heading == "摘要":
                heading = "一、执行摘要"
                summary_done = True
            doc.add_page_break()
            add_heading(doc, heading, 1)
            for filename, caption in section_figures.get(heading, []):
                add_figure(doc, asset_dir / filename, caption)
            i += 1
            continue
        m = re.match(r"^###\s+(.+)$", line)
        if m:
            add_heading(doc, m.group(1).strip(), 2)
            i += 1
            continue
        if line.strip().startswith("```"):
            code = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code.append(lines[i])
                i += 1
            i += 1
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Pt(18)
            p.paragraph_format.right_indent = Pt(18)
            p.paragraph_format.space_after = Pt(7)
            p.paragraph_format.line_spacing = 1.1
            add_inline(p, "\n".join(code), size=9, color="315B45")
            continue
        if line.strip().startswith("|") and line.strip().endswith("|"):
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|") and lines[i].strip().endswith("|"):
                cells = [x.strip() for x in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-{2,}:?", x) for x in cells):
                    rows.append(cells)
                i += 1
            add_table(doc, rows)
            continue
        if re.match(r"^\s*(\d+\.|[-*])\s+", line):
            m_list = re.match(r"^\s*(\d+\.|[-*])\s+(.*)$", line)
            p = doc.add_paragraph(style="List Number" if m_list.group(1)[0].isdigit() else "List Bullet")
            p.paragraph_format.left_indent = Pt(18)
            p.paragraph_format.first_line_indent = Pt(0)
            p.paragraph_format.space_after = Pt(3)
            add_inline(p, m_list.group(2), size=10.6)
            i += 1
            continue
        if line.strip().startswith(">"):
            add_body_paragraph(doc, line.strip(), quote=True)
            i += 1
            continue
        if line.strip().startswith("**"):
            i += 1
            continue
        add_body_paragraph(doc, line.strip())
        i += 1

    # Final attachment page for project-plan evidence.
    doc.add_page_break()
    add_heading(doc, "十一、参赛附件清单", 1)
    add_body_paragraph(doc, "建议随计划书一并准备以下支撑材料，材料名称和数据口径应与计划书保持一致：")
    for item in [
        "系统演示地址或现场演示环境、主要功能截图和操作视频。",
        "农业知识库构建说明、来源登记、数据许可和版本记录。",
        "RAG 检索测试集、评测脚本、运行日志和结果报告。",
        "图像分类数据集说明、训练配置、独立测试结果和错误案例。",
        "主动问诊流程案例，以及后续不追问、固定追问、主动问诊对比实验方案。",
        "团队成员实际分工、指导教师信息、软件著作权或其他合法知识产权材料。",
        "用户试用、农技人员意见、合作意向或试点记录；没有真实材料时不作既有成果表述。",
    ]:
        p = doc.add_paragraph(style="List Bullet")
        p.paragraph_format.left_indent = Pt(18)
        p.paragraph_format.first_line_indent = Pt(0)
        p.paragraph_format.space_after = Pt(4)
        add_inline(p, item, size=10.6)

    doc.save(out_path)
    print(f"[done] 已生成: {out_path}")


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4):
        print("用法: py -3 tools/build_project_plan_docx.py input.md output.docx [logo.png]")
        raise SystemExit(1)
    build(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) == 4 else None)
