"""A case file for one site: a Word document an officer can attach to a file. It brings together the verdict and how sure it is, every method with its
evidence quote and page, providers, published tax and registration numbers, review reasons, the saved checkout picture with its fingerprint, and
the pages that were read, each with the time of the check. Nothing is added that the check did not find."""
import os

from docx import Document
from docx.shared import Inches, Pt


def _table(doc, headers, rows, widths=None):
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Light Grid Accent 1"
    for i, head in enumerate(headers):
        table.rows[0].cells[i].text = head
        for run in table.rows[0].cells[i].paragraphs[0].runs:
            run.bold = True
    for row in rows:
        cells = table.add_row().cells
        for i, value in enumerate(row):
            cells[i].text = str(value if value is not None else "")
    doc.add_paragraph()


def build(result, path, evidence_note=True):
    doc = Document()
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(10.5)
    doc.add_heading("Payment discovery case file", 0)
    doc.add_paragraph(f"{result.get('company', '')}  |  {result.get('website', '')}")
    doc.add_paragraph(f"Checked: {result.get('created', '')}  |  Site status: {result.get('status', '')}")

    certainty = result.get("channel_certainty") or {}
    review = result.get("review") or {}
    doc.add_heading("1. Summary", 1)
    _table(doc, ["Item", "Finding"], [
        ["How the business is paid", result.get("channel_label") or result.get("channel", "")],
        ["How sure", certainty.get("level", "")],
        ["Why", "; ".join(certainty.get("reasons", []))],
        ["What would settle it", certainty.get("next", "") or "Nothing further needed for this finding"],
        ["Review priority", review.get("priority", "")],
        ["Payment methods", ", ".join(m["term"] for m in result.get("methods", [])) or "None found"],
        ["Payment providers", ", ".join(p["provider"] for p in result.get("providers", [])) or "None found"]])
    if review.get("reasons"):
        doc.add_paragraph("Reasons for the review priority:")
        for reason in review["reasons"]:
            doc.add_paragraph(reason, style="List Bullet")

    doc.add_heading("2. Payment methods and their evidence", 1)
    evidence = result.get("evidence", [])
    rows = []
    for method in result.get("methods", []):
        for url, label in method["pages"].items():
            quote = next((e.get("quote", "") for e in evidence if e["term"] == method["term"] and e["category"] == method["category"] and e["page"] == url), "")
            rows.append([method["term"], method.get("certainty", ""), method["confidence"], label, url, quote])
    _table(doc, ["Method", "Certainty", "Confidence", "Source type", "Page", "Quote"], rows or [["(none found)", "", "", "", "", ""]])

    if result.get("providers"):
        doc.add_heading("3. Payment providers", 1)
        _table(doc, ["Provider", "Confidence", "Pages"], [[p["provider"], p.get("confidence", ""), ", ".join(list(p.get("pages", {}))[:4])] for p in result["providers"]])

    doc.add_heading("4. Tax and registration facts the site publishes", 1)
    tax = result.get("tax") or {}
    _table(doc, ["Item", "Value"], [["TIN", ", ".join(tax.get("tin", [])) or "Not shown"], ["Registration number", ", ".join(tax.get("registration", [])) or "Not shown"],
                                     ["VAT wording", ", ".join(tax.get("vat", [])) or "Not shown"], ["Ghana Post GPS", ", ".join(tax.get("gps", [])) or "Not shown"]])
    doc.add_paragraph("A published TIN is recorded as shown on the site. It has not been verified with GRA.")

    options = result.get("checkout_options") or []
    facts = result.get("store_facts") or []
    if options or facts:
        doc.add_heading("5. Live shop checks", 1)
        for fact in facts:
            doc.add_paragraph(f"{fact['what']}: {fact.get('quote', '')}", style="List Bullet")
        if options:
            doc.add_paragraph("Payment options listed on the live checkout: " + ", ".join(options))

    snap = result.get("snapshot") or {}
    if snap.get("file") and os.path.exists(snap["file"]):
        doc.add_heading("6. Evidence picture", 1)
        doc.add_picture(snap["file"], width=Inches(6))
        doc.add_paragraph(f"Taken {snap.get('taken', '')} from {snap.get('url', '')}\nSHA-256: {snap.get('sha256', '')}")

    register = result.get("registry")
    if register:
        doc.add_heading("6a. Registrar General's register", 1)
        best = register.get("best") or {}
        if register.get("error"):
            doc.add_paragraph("The register could not be searched: " + register["error"])
        elif best:
            doc.add_paragraph(f"Name found: {best['name']} ({best.get('type') or 'type not shown'}).")
        else:
            doc.add_paragraph("No entry with a near-identical name was found.")
        if register.get("matches"):
            _table(doc, ["Name in the register", "Business type", "Name similarity"], [[m["name"], m.get("type", ""), m.get("similarity", "")] for m in register["matches"][:10]])
        doc.add_paragraph("The register's name search shows only the name and the business type. A name match shows that the name is registered; it does not show who owns it. Searched at " + (register.get("search_url") or "") + ".")

    ids = result.get("identifiers") or {}
    if ids:
        doc.add_heading("7. Identifiers that can tie this site to others", 1)
        _table(doc, ["Kind", "Values"], [[k, ", ".join(v)] for k, v in ids.items()])

    doc.add_heading("8. Pages read", 1)
    _table(doc, ["Source", "Address"], [[s["source"], s["url"]] for s in result.get("sources", [])[:80]])

    if evidence_note:
        doc.add_heading("Notes", 1)
        doc.add_paragraph("Prepared from public information. Findings are leads for an officer to check, not legal findings. "
                          "Quotes and pages are exactly as found at the time of the check; pages may have changed since.")
    doc.save(path)
    return path
