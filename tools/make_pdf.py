"""把 docs/RUNBOOK.md 渲染为可打印 A4 PDF（中文字体、表格自动换行、页脚页码），并用 PyMuPDF 校验页数。"""

import os
import re
import sys

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (KeepTogether, PageBreak, Paragraph, Preformatted, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FONT_CANDIDATES = [
    ("YaHei", "C:/Windows/Fonts/msyh.ttc", 0),
    ("YaHei", "C:/Windows/Fonts/msyh.ttf", 0),
    ("SimSun", "C:/Windows/Fonts/simsun.ttc", 0),
]


def register_font() -> str:
    for name, path, index in FONT_CANDIDATES:
        if not os.path.exists(path):
            continue
        try:
            pdfmetrics.registerFont(TTFont(name, path, subfontIndex=index))
            return name
        except Exception:
            continue
    raise SystemExit("no Chinese TTF font found (tried msyh/simsun)")


def inline(text: str) -> str:
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"`(.+?)`", r"<font name='Courier'>\1</font>", text)
    return text


def display_width(text: str) -> int:
    return sum(2 if ord(char) > 127 else 1 for char in text)


def build_styles(font: str):
    base = dict(fontName=font, wordWrap="CJK")
    return {
        "title": ParagraphStyle("title", fontSize=20, leading=26, spaceAfter=10, alignment=0, **base),
        "h1": ParagraphStyle("h1", fontSize=14, leading=18, spaceBefore=12, spaceAfter=6, **base),
        "h2": ParagraphStyle("h2", fontSize=11.5, leading=15, spaceBefore=8, spaceAfter=4, **base),
        "body": ParagraphStyle("body", fontSize=9, leading=13, spaceAfter=4, alignment=TA_LEFT, **base),
        "bullet": ParagraphStyle("bullet", fontSize=9, leading=13, leftIndent=12, bulletIndent=2, spaceAfter=2, **base),
        "quote": ParagraphStyle("quote", fontSize=8.8, leading=13, leftIndent=14, textColor=colors.HexColor("#444444"), **base),
        "cell": ParagraphStyle("cell", fontSize=6.6, leading=8.4, **base),
        "cell_head": ParagraphStyle("cell_head", fontSize=6.8, leading=8.6, textColor=colors.white, **base),
        "code": ParagraphStyle("code", fontSize=7.2, leading=9, fontName="Courier", textColor=colors.HexColor("#222222")),
    }


def parse_table(lines, styles):
    rows = []
    for line in lines:
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if cells and all(re.fullmatch(r":?-{2,}:?", cell) for cell in cells if cell):
            continue
        rows.append(cells)
    if not rows:
        return None
    columns = max(len(row) for row in rows)
    for row in rows:
        while len(row) < columns:
            row.append("")
    widths = [0] * columns
    for row in rows:
        for index, cell in enumerate(row):
            widths[index] = max(widths[index], min(28, display_width(cell)))
    total = 17.4 * cm
    minimum = 1.1 * cm
    time_headers = ("计划时段", "实际时间", "计划时间", "实际开始", "实际结束")
    time_columns = {index for index, cell in enumerate(rows[0]) if cell.strip() in time_headers}
    weights = [max(width, 3) for width in widths]
    raw = [total * weight / sum(weights) for weight in weights]
    scaled = [max(1.75 * cm if index in time_columns else minimum, value) for index, value in enumerate(raw)]
    overflow = sum(scaled) - total
    if overflow > 0:
        flexible = [index for index, value in enumerate(scaled)
                    if value > (1.75 * cm if index in time_columns else minimum)]
        for index in flexible:
            scaled[index] -= overflow / len(flexible)
    data = []
    for row_index, row in enumerate(rows):
        style = styles["cell_head"] if row_index == 0 else styles["cell"]
        data.append([Paragraph(inline(cell), style) for cell in row])
    table = Table(data, colWidths=scaled, repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#3B5B7A")),
        ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#AAAAAA")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 2),
        ("RIGHTPADDING", (0, 0), (-1, -1), 2),
        ("TOPPADDING", (0, 0), (-1, -1), 1.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F4F7FA")]),
    ]))
    return table


def footer(canvas, document):
    canvas.saveState()
    canvas.setFont("Helvetica", 7)
    canvas.setFillColor(colors.HexColor("#777777"))
    canvas.drawString(1.5 * cm, 0.9 * cm, "ClawForge · 生产切换 Runbook · S4-GO-012")
    canvas.drawRightString(19.5 * cm, 0.9 * cm, "第 %d 页" % document.page)
    canvas.restoreState()


def build(markdown: str, out_path: str, font: str) -> int:
    styles = build_styles(font)
    document = SimpleDocTemplate(out_path, pagesize=A4, leftMargin=1.5 * cm, rightMargin=1.5 * cm,
                                 topMargin=1.4 * cm, bottomMargin=1.4 * cm,
                                 title="生产切换 Runbook · S4-GO-012", author="ClawForge")
    story = []
    lines = markdown.splitlines()
    index = 0
    in_code = False
    code_lines = []
    fence = chr(96) * 3
    while index < len(lines):
        line = lines[index]
        stripped = line.strip()
        if stripped.startswith(fence):
            if in_code:
                story.append(Preformatted("\n".join(code_lines)[:4000], styles["code"]))
                story.append(Spacer(1, 4))
                code_lines = []
                in_code = False
            else:
                in_code = True
            index += 1
            continue
        if in_code:
            code_lines.append(line[:160])
            index += 1
            continue
        if stripped.startswith("|"):
            block = []
            while index < len(lines) and lines[index].strip().startswith("|"):
                block.append(lines[index])
                index += 1
            table = parse_table(block, styles)
            if table is not None:
                story.append(KeepTogether([table, Spacer(1, 6)]))
            continue
        if stripped.startswith("# "):
            story.append(Paragraph(inline(stripped[2:]), styles["title"]))
            story.append(Spacer(1, 6))
        elif stripped.startswith("## "):
            if len(story) > 3:
                story.append(PageBreak())
            story.append(Paragraph(inline(stripped[3:]), styles["h1"]))
        elif stripped.startswith("### "):
            story.append(Paragraph(inline(stripped[4:]), styles["h2"]))
        elif stripped.startswith(">"):
            story.append(Paragraph(inline(stripped.lstrip("> ")), styles["quote"]))
        elif re.match(r"^[-*] ", stripped):
            story.append(Paragraph(inline(stripped[2:]), styles["bullet"], bulletText="•"))
        elif re.match(r"^\d+\. ", stripped):
            story.append(Paragraph(inline(stripped), styles["bullet"]))
        elif stripped == "":
            story.append(Spacer(1, 3))
        else:
            story.append(Paragraph(inline(stripped), styles["body"]))
        index += 1

    document.build(story, onFirstPage=footer, onLaterPages=footer)

    import fitz

    with fitz.open(out_path) as pdf_doc:
        pages = pdf_doc.page_count
        text = "".join(page.get_text() for page in pdf_doc)
    print("pdf=%s pages=%d bytes=%d" % (out_path, pages, os.path.getsize(out_path)))
    for marker in ("回滚", "Go", "冒烟", "决策"):
        print("  contains %s: %s" % (marker, marker in text))
    return pages


def main() -> int:
    font = register_font()
    with open(os.path.join(ROOT, "docs", "RUNBOOK.md"), encoding="utf-8") as handle:
        markdown = handle.read()
    out_path = os.path.join(ROOT, "docs", "RUNBOOK.pdf")
    pages = build(markdown, out_path, font)
    return 0 if pages >= 5 else 1


if __name__ == "__main__":
    raise SystemExit(main())
