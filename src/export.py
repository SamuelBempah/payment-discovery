import csv

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

HEADERS = ["Company", "Website", "Channel", "Category", "Payment method",
           "Confidence", "Points", "Evidence sources"]


def safe_text(value):
    """Web text must never become a spreadsheet formula."""
    text = "" if value is None else str(value)
    if text[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def method_rows(result):
    rows = []
    for method in result["methods"]:
        sources = "; ".join(f"{label}: {url}" for url, label in method["pages"].items())
        rows.append([result["company"], result["website"], result["channel"], method["category"],
                     method["term"], method["confidence"], method["points"], sources])
    if not rows:
        rows.append([result["company"], result["website"], result["channel"], "", "(none found)",
                     "", 0, result.get("blocked_reason", "")])
    return rows


def export_csv(result, path):
    with open(path, "w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(HEADERS)
        for row in method_rows(result):
            writer.writerow([safe_text(cell) for cell in row])


def _sheet(workbook, title, headers, rows, widths):
    sheet = workbook.create_sheet(title)
    sheet.append(headers)
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="16222E")
    for row in rows:
        sheet.append([safe_text(cell) if isinstance(cell, str) else cell for cell in row])
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    for line in sheet.iter_rows(min_row=2):
        for cell in line:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions


def export_xlsx(result, path):
    workbook = Workbook()
    workbook.remove(workbook.active)

    _sheet(workbook, "Summary", HEADERS, method_rows(result), [26, 34, 12, 20, 22, 12, 8, 70])

    evidence_rows = [
        [e["category"], e["term"], e["source"], e["page"], e["quote"]]
        for e in result["evidence"]
    ]
    _sheet(workbook, "Evidence", ["Category", "Payment method", "Source", "Page", "Quote"],
           evidence_rows, [20, 22, 18, 50, 90])

    source_rows = [[s["source"], s["url"], ""] for s in result["sources"]]
    source_rows += [["skipped", s["url"], s["error"]] for s in result["skipped"]]
    if result["status"] == "blocked":
        source_rows.insert(0, ["blocked", result["website"], result["blocked_reason"]])
    _sheet(workbook, "Sources", ["Type", "Address", "Note"], source_rows, [18, 80, 50])

    workbook.save(path)
