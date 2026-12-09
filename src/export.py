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
        for row in result.get("providers", []):
            sources = "; ".join(f"{label}: {url}" for url, label in row["pages"].items())
            writer.writerow([safe_text(c) for c in [result["company"], result["website"], result["channel"],
                             "Payment service provider", row["provider"], row["confidence"],
                             row["points"], sources]])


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

    provider_rows = []
    for row in result.get("providers", []):
        ways = [f'{label}: {url}' for url, label in row["pages"].items()]
        provider_rows.append([row["provider"], row["region"], row["confidence"], row["points"], "; ".join(ways)])
    _sheet(workbook, "Providers", ["Provider", "Region", "Confidence", "Points", "Evidence sources"],
           provider_rows, [26, 12, 12, 8, 90])
    provider_evidence = [[e["provider"], e["how"], e["label"], e["page"], e["detail"]]
                         for e in result.get("provider_evidence", [])]
    _sheet(workbook, "Provider evidence", ["Provider", "Found in", "Source", "Page", "Detail"],
           provider_evidence, [26, 12, 28, 50, 90])

    source_rows = [[s["source"], s["url"], ""] for s in result["sources"]]
    source_rows += [["skipped", s["url"], s["error"]] for s in result["skipped"]]
    if result["status"] == "blocked":
        source_rows.insert(0, ["blocked", result["website"], result["blocked_reason"]])
    _sheet(workbook, "Sources", ["Type", "Address", "Note"], source_rows, [18, 80, 50])

    workbook.save(path)


# ---------------------------------------------------------------- bulk websites and TikTok lists
def _join(values, sep="; "):
    return sep.join(str(v) for v in values if v)


def site_columns(info):
    """The domain facts that both the bulk list and a TikTok bio link share, in one fixed column order."""
    info = info or {}
    dns = info.get("dns") or {}
    host = info.get("hosting") or {}
    cert = info.get("certificate") or {}
    site = info.get("site") or {}
    return [info.get("domain", ""), info.get("registrar", ""), info.get("registered", ""), info.get("age_years", ""),
            info.get("expires", ""), info.get("updated", ""), info.get("registrant", ""), info.get("registration_source", ""),
            _join(info.get("nameservers", [])), _join(dns.get("a", [])), host.get("network", ""), host.get("country", ""),
            cert.get("issuer", ""), cert.get("valid_to", ""), info.get("first_archived", ""), info.get("server", ""),
            _join(site.get("tech", [])), _join(site.get("emails", [])), _join(site.get("phones", [])),
            _join(f"{k}: {v}" for k, v in (site.get("socials") or {}).items()), _join(site.get("registration_numbers", [])),
            _join(site.get("places", [])), _join(info.get("flags", [])),
            info.get("site_error") or info.get("registration_error") or info.get("error", "")]


SITE_HEADERS = ["Domain", "Registrar", "Registered", "Age (years)", "Expires", "Last updated", "Registrant", "Record source",
                "Name servers", "IP address", "Hosting network", "Hosting country", "Certificate issuer", "Certificate valid to",
                "First seen online", "Server", "Technology", "Emails on site", "Phones on site", "Social accounts",
                "Registration / TIN numbers", "Places mentioned", "Flags", "Notes"]
AI_HEADERS = ["Cogni: business name", "Cogni: operator", "Cogni: location", "Cogni: sector", "Cogni: summary", "Cogni: payment methods"]


def _ai_columns(profile):
    profile = (profile or {}).get("profile") or {}
    return [profile.get("business_name", ""), profile.get("operator", "") or profile.get("legal_name", ""), profile.get("location", ""),
            profile.get("sector", ""), profile.get("description", ""), _join(profile.get("payment_methods", []))]


def bulk_table(batch):
    headers = ["Name", "Website given"] + SITE_HEADERS + ["Payment channel", "Payment methods", "Payment providers"] + AI_HEADERS
    rows = []
    for row in batch.get("rows", []):
        pay = row.get("payments") or {}
        rows.append([row.get("name", ""), row.get("input", "")] + site_columns(row.get("info")) +
                    [pay.get("channel", ""), _join(pay.get("methods", [])), _join(pay.get("providers", []))] + _ai_columns(row.get("profile")))
    return headers, rows


def tiktok_table(batch):
    headers = ["Handle", "TikTok page", "Name", "Followers", "Bio", "Link in bio", "Phones", "Emails", "WhatsApp", "Ghana evidence",
               "Business evidence", "Confidence", "Found by search", "Video links"] + SITE_HEADERS + AI_HEADERS
    rows = []
    for row in batch.get("rows", []):
        rows.append(["@" + row.get("handle", ""), row.get("url", ""), row.get("name", ""), row.get("followers", ""), row.get("bio", ""),
                     row.get("link", ""), _join(row.get("phones", [])), _join(row.get("emails", [])), _join(row.get("whatsapp", [])),
                     _join(row.get("ghana_signals", [])), _join(row.get("business_signals", [])), row.get("confidence", ""),
                     _join(row.get("queries", [])), _join(v["url"] for v in row.get("videos", []))] +
                    (site_columns(row.get("site")) if row.get("site") else [""] * len(SITE_HEADERS)) + _ai_columns(row.get("profile_ai")))
    return headers, rows


def export_batch(batch, path, fmt):
    headers, rows = (tiktok_table if batch.get("kind") == "tiktok" else bulk_table)(batch)
    if fmt == "csv":
        with open(path, "w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.writer(handle)
            writer.writerow(headers)
            for row in rows:
                writer.writerow([safe_text(c) for c in row])
        return
    workbook = Workbook()
    workbook.remove(workbook.active)
    _sheet(workbook, "TikTok accounts" if batch.get("kind") == "tiktok" else "Websites", headers, rows, [24] * len(headers))
    evidence = []
    for row in batch.get("rows", []):
        profile = row.get("profile") or row.get("profile_ai") or {}
        who = row.get("domain") or "@" + row.get("handle", "")
        for item in profile.get("evidence", []):
            evidence.append([who, "checked", item["claim"], item["quote"], item["page"]])
        for item in profile.get("unconfirmed", []):
            evidence.append([who, "unconfirmed", item["claim"], item["quote"], item["page"]])
    if evidence:
        _sheet(workbook, "Cogni evidence", ["Subject", "Status", "Claim", "Quote", "Page"], evidence, [26, 14, 50, 70, 50])
    workbook.save(path)
