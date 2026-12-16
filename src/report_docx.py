"""Word reports for the E-Commerce Unit: one filled copy of the Taxpayer Prospect (pre-identification) Report template per entity,
and a weekly report that gathers a batch."""
import copy
import os
import re

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Pt

from .paths import resource_path

FONT = "Times New Roman"
TEMPLATE_ROWS = {"Basic Information": 2, "Financial Overview": 4, "Website Analysis": 6, "Jurisdiction-based prohibition clauses": 8,
                 "Recommendations": 10, "References, links and documents": 12}
NUMBERED = ("Recommendations",)


def template_path():
    return resource_path("config/prospect_template.docx")


def _style_run(run, bold=False, size=12):
    run.font.name = FONT
    run._element.rPr.rFonts.set(qn("w:eastAsia"), FONT)
    run.font.size = Pt(size)
    run.bold = bold


def _add_item(container, label, text, numbered=False, index=0):
    paragraph = container.add_paragraph()
    paragraph.paragraph_format.space_after = Pt(4)
    paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
    if numbered:
        _style_run(paragraph.add_run(f"{index}. "), bold=True)
        _style_run(paragraph.add_run(text))
    else:
        if label:
            _style_run(paragraph.add_run(label + ": "), bold=True)
        _style_run(paragraph.add_run(text))
    return paragraph


def _fill_cell(cell, title, items):
    for paragraph in cell.paragraphs[1:]:
        paragraph._element.getparent().remove(paragraph._element)
    first = cell.paragraphs[0]
    for child in list(first._element):
        first._element.remove(child)
    first.alignment = WD_ALIGN_PARAGRAPH.LEFT
    first.paragraph_format.space_after = Pt(4)
    first_used = False
    numbered = title in NUMBERED
    for number, item in enumerate(items, 1):
        if not first_used:
            first_used = True
            paragraph = first
            if numbered:
                _style_run(paragraph.add_run(f"{number}. "), bold=True)
            elif item["label"]:
                _style_run(paragraph.add_run(item["label"] + ": "), bold=True)
            _style_run(paragraph.add_run(item["text"]))
        else:
            _add_item(cell, item["label"], item["text"], numbered, number)
    if not items:
        _style_run(first.add_run("Nothing was found."))
    tcPr = cell._tc.get_or_add_tcPr()
    for tag in tcPr.findall(qn("w:vAlign")):
        tcPr.remove(tag)


def _clear_row_height(row):
    trPr = row._tr.trPr
    if trPr is not None:
        for tag in trPr.findall(qn("w:trHeight")):
            trPr.remove(tag)


def _safe(text, limit=60):
    return re.sub(r"[^\w\- ]+", "", text or "report").strip()[:limit] or "report"


def write_report(report, path, template=None):
    template = template or template_path()
    if os.path.exists(template):
        doc = Document(template)
    else:
        doc = Document()
        doc.add_paragraph("E – Commerce Unit")
        doc.add_paragraph("Taxpayer Prospect (pre-identification) Report")
        doc.add_paragraph("")
    entity = report["entity"]
    line = doc.paragraphs[2] if len(doc.paragraphs) > 2 else doc.add_paragraph()
    for run in list(line.runs):
        run._element.getparent().remove(run._element)
    for label, value in (("Entity", entity.get("name") or entity.get("website", "")), ("Website", entity.get("website", "")),
                         ("Date", (report.get("generated") or "")[:10])):
        if value:
            _style_run(line.add_run(label + ": "), bold=True)
            _style_run(line.add_run(str(value) + "      "))
    extra = []
    if doc.tables and len(doc.tables[0].rows) >= 13:
        table = doc.tables[0]
        for section in report["sections"]:
            row_index = TEMPLATE_ROWS.get(section["title"])
            if row_index is None:
                extra.append(section)
                continue
            row = table.rows[row_index]
            _clear_row_height(row)
            _fill_cell(row.cells[1], section["title"], section["items"])
    else:
        extra = report["sections"]
    for section in extra:
        doc.add_paragraph()
        _style_run(doc.add_paragraph().add_run(section["title"]), bold=True, size=13)
        for number, item in enumerate(section["items"], 1):
            _add_item(doc, item["label"], item["text"])
    if report.get("errors"):
        doc.add_paragraph()
        _style_run(doc.add_paragraph().add_run("Notes from the system: " + " ".join(report["errors"])), size=10)
    doc.save(path)
    return path


def write_weekly(batch, path, title=None):
    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = FONT
    style.font.size = Pt(12)
    for text, size in (("E – Commerce Unit", 14), (title or "Weekly Report on Prospective E-Commerce Entities", 14)):
        paragraph = doc.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        _style_run(paragraph.add_run(text), bold=True, size=size)
    _add_item(doc, "Period", f"batch run {(batch.get('created') or '')[:10]}; {batch.get('count', 0)} entit{'y' if batch.get('count') == 1 else 'ies'}")
    table = doc.add_table(rows=1, cols=6)
    table.style = "Table Grid"
    for cell, text in zip(table.rows[0].cells, ("Entity", "Website", "Access to Ghana", "Pricing currency", "Payment methods", "Ghana resellers")):
        cell.text = ""
        _style_run(cell.paragraphs[0].add_run(text), bold=True, size=10)
    for report in batch.get("rows", []):
        cells = table.add_row().cells
        values = (report["entity"].get("name") or "", report["entity"].get("website", ""), (report.get("jurisdiction") or {}).get("status", ""),
                  ", ".join((report.get("business") or {}).get("currencies", [])), ", ".join((report.get("payments") or {}).get("methods", [])[:5]),
                  str(len(report.get("resellers") or [])) if report.get("resellers") is not None else "")
        for cell, text in zip(cells, values):
            cell.text = ""
            _style_run(cell.paragraphs[0].add_run(text), size=10)
    for number, report in enumerate(batch.get("rows", []), 1):
        doc.add_page_break()
        _style_run(doc.add_paragraph().add_run(f"{number}. {report['entity'].get('name') or report['entity'].get('website', '')}"), bold=True, size=13)
        for section in report["sections"]:
            _style_run(doc.add_paragraph().add_run(section["title"]), bold=True)
            for index, item in enumerate(section["items"], 1):
                _add_item(doc, item["label"], item["text"], numbered=section["title"] in NUMBERED, index=index)
    doc.save(path)
    return path


def write_all(batch, folder):
    os.makedirs(folder, exist_ok=True)
    paths = []
    for number, report in enumerate(batch.get("rows", []), 1):
        name = _safe(report["entity"].get("name") or report["entity"].get("website", ""))
        paths.append(write_report(report, os.path.join(folder, f"{number:02d} {name} - prospect report.docx")))
    return paths
