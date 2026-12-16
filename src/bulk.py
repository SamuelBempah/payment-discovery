"""Bulk mode: read a list of websites from Excel, CSV or a text file, then collect public domain and site facts
for each one (and optionally a payment check and a Cogni profile)."""
import csv
import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from . import domaininfo

MAX_SITES = 3000
LOOKS_LIKE_SITE = re.compile(r"^(?:https?://)?(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}(?::\d+)?(?:[/?#].*)?$", re.IGNORECASE)
URL_HEADER = re.compile(r"web|url|site|domain|link|address|http", re.IGNORECASE)
NAME_HEADER = re.compile(r"name|company|business|organi[sz]ation|entity|taxpayer|trad", re.IGNORECASE)


def _site_text(cell):
    value = str(cell or "").replace("\u00a0", " ").strip().strip("<>\"'").rstrip(",;.")
    value = re.sub(r"(?i)^(https?://)?www\.\s+", r"\1www.", value)
    if not value or "@" in value or " " in value:
        return ""
    return value if LOOKS_LIKE_SITE.match(value) else ""


def _rows_from_file(path):
    ext = os.path.splitext(path)[1].lower()
    if ext in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook
        workbook = load_workbook(path, read_only=True, data_only=True)
        for sheet in workbook.worksheets:
            for row in sheet.iter_rows(values_only=True):
                yield [("" if c is None else str(c)) for c in row]
        workbook.close()
    elif ext == ".csv":
        raw = open(path, "rb").read().decode("utf-8-sig", errors="replace")
        try:
            dialect = csv.Sniffer().sniff(raw[:4096], delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        yield from csv.reader(raw.splitlines(), dialect)
    else:  # plain text: one site per line, optionally "name, site"
        raw = open(path, "rb").read().decode("utf-8-sig", errors="replace")
        for line in raw.splitlines():
            parts = [p for p in re.split(r"[,;\t|]+|\s{2,}", line.strip()) if p.strip()]
            yield parts or [line]


def read_sites(path, limit=MAX_SITES):
    """Returns {"sites": [{"name","input","domain","rows"}], "rows_read", "skipped"}. Rows without a website are skipped."""
    rows = [r for r in _rows_from_file(path) if any(str(c).strip() for c in r)]
    url_col = name_col = None
    if rows:
        for index, cell in enumerate(rows[0]):
            if url_col is None and URL_HEADER.search(str(cell)) and not _site_text(cell):
                url_col = index
            elif name_col is None and NAME_HEADER.search(str(cell)) and not _site_text(cell):
                name_col = index
        if url_col is not None or name_col is not None:
            rows = rows[1:]
    sites, seen, skipped = [], {}, 0
    for row in rows:
        cells = [str(c).strip() for c in row]
        text = _site_text(cells[url_col]) if url_col is not None and url_col < len(cells) else ""
        if not text:
            text = next((_site_text(c) for c in cells if _site_text(c)), "")
        domain = domaininfo.registered_domain(text)
        if not domain:
            skipped += 1
            continue
        name = cells[name_col] if name_col is not None and name_col < len(cells) else ""
        if not name:
            name = next((c for c in cells if c and not _site_text(c)), "")
        if domain in seen:
            seen[domain]["rows"] += 1
            continue
        seen[domain] = {"name": name[:120], "input": text[:200], "domain": domain, "rows": 1}
        sites.append(seen[domain])
        if len(sites) >= limit:
            break
    return {"sites": sites, "rows_read": len(rows), "skipped": skipped}


def summarise_payments(result):
    return {"channel": result.get("channel", ""), "methods": [m["term"] for m in result.get("methods", [])],
            "providers": [p["provider"] for p in result.get("providers", [])], "status": result.get("status", "")}


def run_bulk(sites, options=None, progress=None, should_stop=None, lookup=None, investigate=None, profile=None):
    """Look up every site. progress(event) gets {"done","total","percent","message","row"} after each site.
    investigate(name, url) and profile(subject, known) are supplied by the app when those options are on."""
    options = options or {}
    emit = progress or (lambda event: None)
    stopped = should_stop or (lambda: False)
    lookup = lookup or domaininfo.lookup
    total = len(sites)
    rows = [None] * total
    lock = threading.Lock()
    counter = {"done": 0}

    def work(index):
        if stopped():
            return
        site = sites[index]
        info = lookup(site["input"] or site["domain"], progress=None, wayback=options.get("wayback", True),
                      use_browser=options.get("use_browser", True), see=options.get("see"))
        row = {"name": site["name"], "input": site["input"], "domain": site["domain"], "info": info,
               "payments": None, "profile": None}
        rows[index] = row
        with lock:
            counter["done"] += 1
            emit({"done": counter["done"], "total": total, "phase": "facts",
                  "percent": int(70 * counter["done"] / max(total, 1)) if options.get("deep") else int(100 * counter["done"] / max(total, 1)),
                  "message": f"Checked {site['domain']}", "row": row})

    with ThreadPoolExecutor(max_workers=max(1, min(int(options.get("workers", 6)), 12))) as pool:
        list(pool.map(work, range(total)))

    finished = [r for r in rows if r]
    deep = [r for r in finished if r["info"].get("resolves") and not r["info"].get("error")]
    steps = []
    if options.get("payments") and investigate:
        steps.append("payments")
    if options.get("cogni") and profile:
        steps.append("cogni")
    if options.get("business") and options.get("profiler"):
        steps.append("business")
    if "business" in steps and "cogni" in steps:
        steps.remove("cogni")  # the business profile already includes Cogni's deep dive
    for number, row in enumerate(deep, start=1):
        if stopped():
            break
        for step in steps:
            if stopped():
                break
            url = row["info"].get("final_url") or "https://" + row["domain"] + "/"
            emit({"done": counter["done"], "total": total, "phase": step, "percent": 70 + int(30 * (number - 1) / max(len(deep), 1)),
                  "message": {"payments": "Payment check: ", "business": "Business profile: "}.get(step, "Cogni deep dive: ") + row["domain"]})
            try:
                if step == "payments":
                    row["payments"] = summarise_payments(investigate(row["name"] or row["domain"], url))
                elif step == "business":
                    row["business"] = options["profiler"](url, row["name"] or row["domain"], [], payments=row.get("payments"),
                                                          progress=None, should_stop=stopped)
                else:
                    row["profile"] = profile(row["name"] or row["domain"], url, row)
            except Exception as error:
                row[step + "_error"] = str(error)[:200]
        emit({"done": counter["done"], "total": total, "phase": "row", "percent": 70 + int(30 * number / max(len(deep), 1)),
              "message": f"Finished {row['domain']}", "row": row})
    return {"kind": "bulk", "title": options.get("title", "Website list"), "created": datetime.now(timezone.utc).isoformat(),
            "options": {k: options.get(k) for k in ("payments", "cogni", "business")},
            "count": len(finished), "stopped": stopped(), "rows": finished}
