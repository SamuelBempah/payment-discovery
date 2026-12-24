import csv

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

HEADERS = ["Company", "Website", "Channel", "Category", "Payment method",
           "Confidence", "Points", "Evidence sources", "How sure", "Review priority"]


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
        rows.append([result["company"], result["website"], result.get("channel_label") or result["channel"], method["category"],
                     method["term"], method["confidence"], method["points"], sources, method.get("certainty", ""), (result.get("review") or {}).get("priority", "")])
    if not rows:
        rows.append([result["company"], result["website"], result.get("channel_label") or result["channel"], "", "(none found)",
                     "", 0, result.get("blocked_reason", ""), "", (result.get("review") or {}).get("priority", "")])
    return rows


def export_csv(result, path):
    with open(path, "w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(HEADERS)
        for row in method_rows(result):
            writer.writerow([safe_text(cell) for cell in row])
        for row in result.get("providers", []):
            sources = "; ".join(f"{label}: {url}" for url, label in row["pages"].items())
            writer.writerow([safe_text(c) for c in [result["company"], result["website"], result.get("channel_label") or result["channel"],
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


def business_rows(biz):
    """One flat table of the business profile: Section, Item, Detail, Source."""
    rows = []
    res = biz.get("residency") or {}
    rows.append(["Residency", res.get("verdict", ""), f"{res.get('confidence', '')} confidence. {res.get('note', '')}", ""])
    for label, key in (("Points to resident", "resident_signals"), ("Points to non-resident", "non_resident_signals"), ("Aimed at Ghana", "ghana_targeting")):
        for item in res.get(key, []):
            rows.append(["Residency signal", label, item["signal"], item.get("page", "")])
    for p in biz.get("people", []):
        rows.append(["Owner or director", p["name"], p["role"], p.get("page", "")])
    for l in biz.get("locations", []):
        rows.append(["Location", l.get("country") or "unknown", l["text"], l.get("page", "")])
    for n in biz.get("legal_names", []):
        rows.append(["Company name", n["name"], n.get("quote", ""), n.get("page", "")])
    for key, label in (("registration_numbers", "Registration / TIN"), ("phones", "Phone"), ("emails", "Email")):
        for value in biz.get(key, []):
            rows.append([label, value, "", ""])
    for name, url in (biz.get("socials") or {}).items():
        rows.append(["Social account", name, url, url])
    for m in biz.get("business_model", []):
        rows.append(["Business model", m["model"], ", ".join(m["signals"]), ""])
    for s in biz.get("shipping", []):
        rows.append(["Delivery", "", s["quote"], s["page"]])
    net = biz.get("network") or {}
    for s in net.get("social", []):
        rows.append(["Social page", s["platform"], " · ".join(filter(None, [s.get("title", ""), ", ".join(s.get("counts", [])), s.get("description", "")]))[:300], s["url"]])
    for person in net.get("people", []):
        for hit in person.get("hits", []):
            rows.append(["Person in public pages", person["name"], ("Mentions the business. " if hit["linked"] else "Same name only. ") + hit["title"], hit["url"]])
    for hit in (net.get("related") or {}).get("hits", []):
        rows.append(["Shares contact details", f"{hit['kind']} {hit['identifier']}", hit["title"], hit["url"]])
    for t in net.get("trackers", []):
        rows.append(["Tracking code", t["kind"], t["value"], ""])
    for m in (net.get("mentions") or {}).get("hits", []):
        rows.append(["Public mention: " + m["tag"], m["title"], m["snippet"], m["url"]])
    hist = net.get("history") or {}
    for key, label in (("former_phones", "Former phone"), ("former_emails", "Former email")):
        for v in hist.get(key, []):
            rows.append([label, v, "On an old copy of the site, not on the current one", ""])
    for p in hist.get("former_people", []):
        rows.append(["Former person", p["name"], p["role"], ""])
    for name in (net.get("subdomains") or {}).get("names", []):
        rows.append(["Subdomain", name, "", ""])
    return rows


def export_xlsx(result, path):
    workbook = Workbook()
    workbook.remove(workbook.active)

    _sheet(workbook, "Summary", HEADERS, method_rows(result), [26, 34, 12, 20, 22, 12, 8, 70, 16, 14])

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

    if result.get("business") and not result["business"].get("error"):
        _sheet(workbook, "Business profile", ["Section", "Item", "Detail", "Source"], business_rows(result["business"]), [24, 34, 80, 50])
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
BIZ_HEADERS = ["Residency indicator", "Residency confidence", "Owners and directors", "Locations", "Company names", "Business model",
               "Registration / TIN (profile)", "Pages crawled", "Social pages", "Other sites sharing its contacts", "Complaints or warnings found", "Former contacts (old site copies)"]


def biz_columns(biz):
    biz = biz or {}
    if not biz or biz.get("error"):
        return [(biz or {}).get("error", "")] + [""] * (len(BIZ_HEADERS) - 1)
    net = biz.get("network") or {}
    hist = net.get("history") or {}
    res = biz.get("residency") or {}
    return [res.get("verdict", ""), res.get("confidence", ""),
            _join(f"{p['name']} ({p['role']})" for p in biz.get("people", [])),
            _join(f"{l['text']} [{l.get('country') or '?'}]" for l in biz.get("locations", [])),
            _join(n["name"] for n in biz.get("legal_names", [])), _join(m["model"] for m in biz.get("business_model", [])),
            _join(biz.get("registration_numbers", [])), biz.get("pages_read", ""),
            _join(f"{s['platform']} {s['url']}" for s in net.get("social", [])),
            _join(s["domain"] for s in (net.get("related") or {}).get("sites", [])),
            sum(1 for m in (net.get("mentions") or {}).get("hits", []) if m.get("tag") == "Complaint or warning"),
            _join((hist.get("former_phones") or []) + (hist.get("former_emails") or []) + [p["name"] for p in hist.get("former_people", [])])]


def bulk_table(batch):
    headers = (["Name", "Website given"] + SITE_HEADERS + ["Payment channel", "Payment methods", "Payment providers", "How sure", "Review priority", "Why", "Tax numbers published", "Registrar General match", "Linked sites"] + BIZ_HEADERS)
    rows = []
    for row in batch.get("rows", []):
        pay = row.get("payments") or {}
        rows.append([row.get("name", ""), row.get("input", "")] + site_columns(row.get("info")) +
                    [pay.get("channel", ""), _join(pay.get("methods", [])), _join(pay.get("providers", [])), pay.get("certainty", ""),
                     (pay.get("review") or {}).get("priority", ""), _join((pay.get("review") or {}).get("reasons", [])),
                     _join((pay.get("tax") or {}).get("tin", []) + (pay.get("tax") or {}).get("registration", [])),
                     ((pay.get("registry") or {}).get("name") and f"{pay['registry']['name']} ({pay['registry'].get('type', '')})") or ("No close match" if pay.get("registry") and not pay["registry"].get("error") else ""),
                     _join(pay.get("related", []))] + biz_columns(row.get("business")))
    return headers, rows


def payments_table(batch):
    """The Crawler's list mode: one row per site or company name, payment findings only."""
    headers = ["Name", "Website", "Website found by", "Payment channel", "How sure", "Payment methods", "Method certainty", "Payment providers", "Listed on checkout",
               "Shop platform", "Review priority", "Why", "Tax numbers published", "Registrar General match", "Social pages", "Linked sites", "Changed since last run", "Status"]
    rows = []
    changed = {c["domain"]: c["changes"] for c in batch.get("changed", [])}
    for row in batch.get("rows", []):
        pay = row.get("payments") or {}
        registry = pay.get("registry") or {}
        found_by = ""
        if row.get("resolution"):
            found_by = "Search (check this)" if row["resolution"].get("needs_check") else "Search"
        elif row.get("input"):
            found_by = "Given in the file"
        rows.append([row.get("name", ""), row.get("domain", ""), found_by, pay.get("channel", ""), pay.get("certainty", ""), _join(pay.get("methods", [])),
                     _join(f"{k}: {v}" for k, v in (pay.get("method_certainty") or {}).items()), _join(pay.get("providers", [])), _join(pay.get("checkout_options", [])),
                     pay.get("platform", ""), (pay.get("review") or {}).get("priority", ""), _join((pay.get("review") or {}).get("reasons", [])),
                     _join((pay.get("tax") or {}).get("tin", []) + (pay.get("tax") or {}).get("registration", [])),
                     (registry.get("name") and f"{registry['name']} ({registry.get('type', '')})") or ("No close match" if registry and not registry.get("error") else ""),
                     _join(f"{s.get('platform')}: {s.get('url')}" for s in pay.get("social", [])), _join(pay.get("related", [])),
                     _join(changed.get(row.get("domain"), [])),
                     "Website not found" if row.get("unresolved") else (pay.get("status") or row.get("payments_error", ""))])
    return headers, rows


def tiktok_table(batch):
    headers = ["Handle", "TikTok page", "Name", "Followers", "Bio", "Link in bio", "Phones", "Emails", "WhatsApp", "Ghana evidence",
               "Business evidence", "Confidence", "Found by search", "Video links", "Payment mode", "Payment named", "How it takes orders", "Payment links",
               "Phone networks", "Linked pages (platform, address, match)", "New in this run"] + SITE_HEADERS
    rows = []
    for row in batch.get("rows", []):
        pay = row.get("payment") or {}
        rows.append(["@" + row.get("handle", ""), row.get("url", ""), row.get("name", ""), row.get("followers", ""), row.get("bio", ""),
                     row.get("link", ""), _join(row.get("phones", [])), _join(row.get("emails", [])), _join(row.get("whatsapp", [])),
                     _join(row.get("ghana_signals", [])), _join(row.get("business_signals", [])), row.get("confidence", ""),
                     _join(row.get("queries", [])), _join(v["url"] for v in row.get("videos", [])),
                     pay.get("channel", ""), _join(pay.get("methods", [])), _join(c["what"] for c in pay.get("cues", [])), _join(l["url"] for l in pay.get("payment_links", [])),
                     _join(f"{n} {', '.join(v)}" for n, v in (row.get("phone_networks") or {}).items()),
                     _join(f"{p.get('platform')}: {p.get('url')} ({p.get('match', '')})" for p in row.get("profiles", [])), "Yes" if row.get("new") else ""] +
                    (site_columns(row.get("site")) if row.get("site") else [""] * len(SITE_HEADERS)))
    return headers, rows


def market_table(batch):
    head = ["Platform", "Seller or shop", "Seller page", "Lead priority", "Why", "In the Registrar General's register", "Register name", "Register type", "Looked up as", "Similar names",
            "Adverts on the platform", "Member since", "Platform verification", "Sells in bulk", "Website", "Social pages", "Phones", "WhatsApp", "Emails",
            "TIN, registration or VAT shown", "Sample adverts", "Found by search", "Also appears as", "New in this run", "Website payment channel", "Website payment methods", "Goods", "Adverts add up to (GH₵, indicator)", "Change since last run", "Also seen in", "Officer status", "Officer note"]
    links = {}
    for group in batch.get("links", []):
        for member in group["sellers"]:
            links[member] = " ; ".join(s for s in group["sellers"] if s != member)
    rows = []
    for r in batch.get("rows", []):
        reg, tax, site = r.get("registry") or {}, r.get("tax") or {}, r.get("site") or {}
        found = "Not checked" if not reg.get("checked") else "Yes" if reg.get("found") else "Not searched: " + reg["error"] if reg.get("error") else "No close match"
        rows.append([r.get("platform_name", ""), r.get("name", ""), r.get("url", ""), (r.get("lead") or {}).get("priority", ""), _join((r.get("lead") or {}).get("reasons", [])),
                     found, reg.get("name", ""), reg.get("type", ""), reg.get("looked_up_as", ""), _join(reg.get("similar", [])),
                     r.get("listings_total") if r.get("listings_total") is not None else r.get("listings_seen", ""), r.get("member_since", ""), _join(r.get("verified", [])),
                     _join(r.get("wholesale", [])), r.get("website", ""), _join(f"{k}: {v}" for k, v in (r.get("socials") or {}).items()), _join(r.get("phones", [])),
                     _join(r.get("whatsapp", [])), _join(r.get("emails", [])),
                     _join((["TIN " + t for t in tax.get("tin", [])]) + tax.get("registration", []) + tax.get("vat", [])),
                     _join(f"{s['title']} ({s['price']})" if s.get("price") else s["title"] for s in r.get("samples", [])), _join(r.get("queries", [])),
                     links.get(f"{r.get('platform')}: {r.get('name')}", ""), "Yes" if r.get("new") else "", site.get("channel", ""), _join(site.get("methods", [])),
                     _join(r.get("goods", [])), r.get("indicative_value") or "",
                     (f"adverts {r['change']['listings_before']} -> {r['change']['listings_now']}" if (r.get("change") or {}).get("listings_delta") else ("seen before" if r.get("change") else "")),
                     _join(f"{a['source']}: {a['what']}" for a in r.get("also_seen", [])), (r.get("officer") or {}).get("status", ""), (r.get("officer") or {}).get("note", "")])
    return head, rows


def prospect_tables(batch):
    head = ["Entity", "Website", "Access to Ghana", "Why", "Pricing currency", "Payment methods", "Payment providers", "Apps found", "Offered in Ghana store",
            "Global revenue", "Residency indicator", "Ghana resellers", "Notes"]
    rows, resellers = [], []
    for r in batch.get("rows", []):
        ai, juris, apps = r.get("ai") or {}, r.get("jurisdiction") or {}, (r.get("apps") or {}).get("apps", [])
        rev = ai.get("global_revenue") or {}
        rows.append([r["entity"].get("name", ""), r["entity"].get("website", ""), juris.get("status", ""), juris.get("summary", ""),
                     _join((r.get("business") or {}).get("currencies", [])), _join((r.get("payments") or {}).get("methods", [])),
                     _join((r.get("payments") or {}).get("providers", [])), _join(a["name"] or a["id"] for a in apps),
                     _join(a["name"] or a["id"] for a in apps if a["in_ghana"]),
                     (f"{rev.get('amount', '')} {rev.get('currency', '')} {rev.get('year', '')}".strip() + ("" if rev.get("verified") else " (unconfirmed)")) if rev else "",
                     ((r.get("business") or {}).get("residency") or {}).get("verdict", ""), len(r.get("resellers") or []), _join(r.get("errors", []))])
        for s in r.get("resellers") or []:
            resellers.append([r["entity"].get("name", ""), s.get("name", ""), s.get("website", ""), s.get("city", ""), s.get("phone", ""), s.get("residency", ""),
                              _join(s.get("registration_numbers", [])), _join(s.get("people", [])), s.get("registry", ""), s.get("registrar", ""), s.get("registered", "")])
    return head, rows, ["Entity", "Reseller", "Website", "City", "Phone", "Residency indicator", "Registration / TIN", "Owners and directors",
                        "Registrar General match", "Domain registrar", "Domain registered"], resellers


def export_batch(batch, path, fmt):
    if batch.get("kind") == "prospect":
        head, rows, rhead, rrows = prospect_tables(batch)
        if fmt == "csv":
            with open(path, "w", newline="", encoding="utf-8-sig") as handle:
                writer = csv.writer(handle)
                writer.writerow(head)
                for row in rows:
                    writer.writerow([safe_text(c) for c in row])
            return
        workbook = Workbook()
        workbook.remove(workbook.active)
        _sheet(workbook, "Prospects", head, rows, [26, 34, 20, 50, 16, 34, 30, 34, 34, 24, 28, 10, 40])
        if rrows:
            _sheet(workbook, "Ghana resellers", rhead, rrows, [24, 28, 30, 16, 18, 26, 26, 34, 34, 22, 14])
        workbook.save(path)
        return
    headers, rows = {"tiktok": tiktok_table, "payments": payments_table, "market": market_table}.get(batch.get("kind"), bulk_table)(batch)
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
    workbook.save(path)
