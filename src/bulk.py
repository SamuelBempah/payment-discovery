"""Bulk mode: read a list of websites from Excel, CSV or a text file, then collect public domain and site facts
for each one (and optionally a payment check and the business profile)."""
import csv
import json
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
        embedded = ""
        if not text:  # "Kofi Shop - kofishop.com": a website written inside a longer cell
            for cell in cells:
                found = None if "@" in cell else TXT_SITE.search(cell)
                if found and domaininfo.registered_domain(found.group(0)):
                    text, embedded = found.group(0), cell.replace(found.group(0), "").strip(" -–—:,;|()[]")
                    break
        domain = domaininfo.registered_domain(text)
        if not domain:
            skipped += 1
            continue
        name = cells[name_col] if name_col is not None and name_col < len(cells) else embedded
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


TXT_SITE = re.compile(r"(?:https?://)?(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}(?::\d+)?(?:/[^\s,;|]*)?", re.IGNORECASE)


def read_entries(path, limit=MAX_SITES):
    """Like read_sites, but a row with only a company name is kept too (its website is found later).
    Returns {"sites": [...], "names": [{"name","input":"","domain":"","rows"}], "rows_read", "skipped"}."""
    base = read_sites(path, limit)
    have = {s["domain"] for s in base["sites"]}
    names, seen = [], set()
    ext = os.path.splitext(path)[1].lower()
    if ext in (".xlsx", ".xlsm", ".csv"):
        rows = [r for r in _rows_from_file(path) if any(str(c).strip() for c in r)]
        name_col = None
        if rows:
            for index, cell in enumerate(rows[0]):
                if NAME_HEADER.search(str(cell)) and not _site_text(cell):
                    name_col = index
                    break
            if name_col is not None or any(URL_HEADER.search(str(c)) for c in rows[0]):
                rows = rows[1:]
        candidates = []
        for row in rows:
            cells = [str(c).strip() for c in row]
            if any(_site_text(c) or ("@" not in c and TXT_SITE.search(c) and domaininfo.registered_domain(TXT_SITE.search(c).group(0))) for c in cells):
                continue
            text = cells[name_col] if name_col is not None and name_col < len(cells) else next((c for c in cells if c and not c.replace(".", "").isdigit()), "")
            candidates.append(text)
    else:
        raw = open(path, "rb").read().decode("utf-8-sig", errors="replace")
        candidates = []
        for line in raw.splitlines():
            line = line.strip()
            found = None if "@" in line else TXT_SITE.search(line)
            if line and not (found and domaininfo.registered_domain(found.group(0))):
                candidates.append(line.strip(" ,;|\t"))
    for text in candidates:
        text = " ".join(text.split())[:120]
        key = text.lower()
        if len(text) < 2 or key in seen or LOOKS_LIKE_SITE.match(text):
            continue
        seen.add(key)
        names.append({"name": text, "input": "", "domain": "", "rows": 1})
        if len(base["sites"]) + len(names) >= limit:
            break
    return {"sites": base["sites"], "names": names, "rows_read": base["rows_read"], "skipped": base["skipped"] if not names else max(0, base["skipped"] - len(names))}


def resolve_names(names, pick_site, progress=None, should_stop=None):
    """Find each company's website. pick_site(name) -> {"auto": candidate|None, "candidates": [...], "how": str}.
    Returns (sites, unresolved): sites carry a 'resolution' note, with needs_check=True when the match is only the best guess."""
    emit = progress or (lambda event: None)
    stopped = should_stop or (lambda: False)
    sites, unresolved, taken = [], [], set()
    for number, entry in enumerate(names, start=1):
        if stopped():
            break
        emit({"phase": "resolve", "percent": int(15 * number / max(len(names), 1)), "message": f"Finding the website of {entry['name']}", "done": number, "total": len(names)})
        try:
            found = pick_site(entry["name"])
        except Exception as error:
            found = {"auto": None, "candidates": [], "how": "", "error": str(error)[:80]}
        chosen, sure = found.get("auto"), True
        if not chosen and found.get("candidates"):
            chosen, sure = found["candidates"][0], False
        if not chosen:
            unresolved.append({**entry, "error": found.get("error", "No website was found")})
            continue
        domain = domaininfo.registered_domain(chosen["url"]) or chosen.get("domain", "")
        if not domain or domain in taken:
            unresolved.append({**entry, "error": "Same website as an earlier name" if domain in taken else "No usable website"})
            continue
        taken.add(domain)
        sites.append({"name": entry["name"], "input": chosen["url"], "domain": domain, "rows": 1,
                      "resolution": {"how": found.get("how") or "search", "needs_check": not sure, "title": chosen.get("title", "")[:100],
                                     "others": [c["url"] for c in found.get("candidates", [])[:3] if c["url"] != chosen["url"]]}})
    return sites, unresolved


class BulkCheckpoint:
    """Remembers finished sites of a list run in a small file, so an interrupted run carries on instead of starting over."""

    def __init__(self, path, key):
        self.path, self.key, self.rows, self.lock = path, key, {}, threading.Lock()

    def load(self):
        try:
            with open(self.path, encoding="utf-8") as handle:
                saved = json.load(handle)
            if saved.get("key") == self.key:
                self.rows = saved.get("rows", {})
        except Exception:
            pass
        return self.rows

    def put(self, row):
        with self.lock:
            self.rows[row["domain"]] = {k: v for k, v in row.items() if k not in ("_complete", "reused")}
            try:
                with open(self.path, "w", encoding="utf-8") as handle:
                    json.dump({"key": self.key, "rows": self.rows}, handle)
            except Exception:
                pass

    def clear(self):
        try:
            os.remove(self.path)
        except OSError:
            pass


def list_key(entries):
    import hashlib
    return hashlib.sha1("|".join(sorted(e.get("domain") or e["name"].lower() for e in entries)).encode()).hexdigest()[:16]


def unresolved_row(entry):
    return {"name": entry["name"], "input": "", "domain": "", "info": {"domain": "", "resolves": False, "flags": ["Website not found: check by hand"], "error": entry.get("error", "")},
            "payments": None, "profile": None, "unresolved": True}


def _registry_brief(register):
    if not register:
        return None
    best = register.get("best") or {}
    return {"found": bool(best), "name": best.get("name", ""), "type": best.get("type", ""), "error": register.get("error", ""),
            "similar": [m["name"] for m in (register.get("matches") or [])[:3] if m["name"] != best.get("name")]}


def summarise_payments(result):
    commerce = result.get("commerce") or {}
    return {"channel": result.get("channel_label") or result.get("channel", ""), "certainty": (result.get("channel_certainty") or {}).get("level", ""),
            "certainty_reasons": (result.get("channel_certainty") or {}).get("reasons", []), "next": (result.get("channel_certainty") or {}).get("next", ""),
            "registry": _registry_brief(result.get("registry")), "review": result.get("review"), "tax": result.get("tax"), "identifiers": result.get("identifiers"),
            "methods": [m["term"] for m in result.get("methods", [])],
            "method_certainty": {m["term"]: m.get("certainty", "") for m in result.get("methods", [])},
            "providers": [p["provider"] for p in result.get("providers", [])], "status": result.get("status", ""),
            "checkout_options": result.get("checkout_options", []), "store_facts": result.get("store_facts", []),
            "platform": commerce.get("platform", ""), "currencies": commerce.get("currencies", []),
            "social": [{"platform": s.get("platform"), "url": s.get("url"), "match": s.get("match")} for s in result.get("social", [])],
            "snapshot": result.get("snapshot") or {}, "coverage": result.get("coverage", {})}


def diff_rows(previous, rows):
    """Compare a list run with the last run of the same list: sites whose channel, methods or providers changed, and new sites. Marks each row's payments['changed']."""
    before = {r["domain"]: r.get("payments") for r in previous if r.get("domain") and r.get("payments")}
    out = []
    for row in rows:
        now, old = row.get("payments"), before.get(row.get("domain"))
        if not now:
            continue
        if old is None:
            now["changed"] = ["New in this run"] if before else []
        else:
            notes = []
            if (old.get("channel") or "").split(" (")[0] != (now.get("channel") or "").split(" (")[0]:
                notes.append(f"Channel {old.get('channel')} to {now.get('channel')}")
            for label, key in (("methods", "methods"), ("providers", "providers")):
                gained, lost = sorted(set(now.get(key, [])) - set(old.get(key, []))), sorted(set(old.get(key, [])) - set(now.get(key, [])))
                if gained:
                    notes.append(f"New {label}: " + ", ".join(gained))
                if lost:
                    notes.append(f"No longer seen {label}: " + ", ".join(lost))
            now["changed"] = notes
        if now.get("changed"):
            out.append({"domain": row["domain"], "changes": now["changed"]})
    return out


def overview(rows):
    """Counts across a finished list: channels, certainty, review priority, most common methods and providers."""
    from collections import Counter
    paid = [r["payments"] for r in rows if r.get("payments")]
    top = lambda key: Counter(x for p in paid for x in p.get(key, [])).most_common(8)  # noqa: E731
    return {"checked": len(paid), "channels": dict(Counter(p["channel"].split(" (")[0] or "Undetermined" for p in paid)),
            "certainty": dict(Counter(p.get("certainty") or "n/a" for p in paid)),
            "priority": dict(Counter((p.get("review") or {}).get("priority", "n/a") for p in paid)),
            "methods": top("methods"), "providers": top("providers"),
            "platforms": Counter(p["platform"] for p in paid if p.get("platform")).most_common(6)}


def run_bulk(sites, options=None, progress=None, should_stop=None, lookup=None, investigate=None, prefilled=None, checkpoint=None):
    """Look up every site. progress(event) gets {"done","total","percent","message","row"} after each site.
    investigate(name, url) is supplied by the app when those options are on."""
    options = options or {}
    emit = progress or (lambda event: None)
    stopped = should_stop or (lambda: False)
    lookup = lookup or domaininfo.lookup
    total = len(sites)
    rows = [None] * total
    lock = threading.Lock()
    counter = {"done": 0}

    prefilled = prefilled or {}

    def work(index):
        if stopped():
            return
        site = sites[index]
        if site["domain"] in prefilled:  # finished earlier (an interrupted run, or checked recently): reuse it
            row = dict(prefilled[site["domain"]], name=site["name"] or prefilled[site["domain"]].get("name", ""), reused=True)
            rows[index] = row
            with lock:
                counter["done"] += 1
                emit({"done": counter["done"], "total": total, "phase": "facts", "percent": int(70 * counter["done"] / max(total, 1)),
                      "message": f"Reused earlier result for {site['domain']}", "row": row})
            return
        if options.get("facts", True):
            info = lookup(site["input"] or site["domain"], progress=None, wayback=options.get("wayback", True), use_browser=options.get("use_browser", True))
        else:  # payment crawl only: no registrar, DNS or certificate look-ups
            given = (site.get("input") or "").strip()
            info = {"domain": site["domain"], "resolves": True, "flags": [], "final_url": given if given.startswith("http") else ("https://" + given if given and "/" in given or "." in given else "")}
            if not info["final_url"]:
                info.pop("final_url")
        row = {"name": site["name"], "input": site["input"], "domain": site["domain"], "info": info,
               "payments": None, "profile": None}
        if site.get("resolution"):
            row["resolution"] = site["resolution"]
        rows[index] = row
        with lock:
            counter["done"] += 1
            emit({"done": counter["done"], "total": total, "phase": "facts",
                  "percent": int(70 * counter["done"] / max(total, 1)) if options.get("deep") else int(100 * counter["done"] / max(total, 1)),
                  "message": f"Checked {site['domain']}", "row": row})

    with ThreadPoolExecutor(max_workers=max(1, min(int(options.get("workers", 6)), 12))) as pool:
        list(pool.map(work, range(total)))

    finished = [r for r in rows if r]
    deep = [r for r in finished if r["info"].get("resolves") and not r["info"].get("error") and not r.get("_complete") and not r.get("reused")]
    steps = []
    if options.get("payments") and investigate:
        steps.append("payments")
    if options.get("business") and options.get("profiler"):
        steps.append("business")
    progress_state = {"n": 0}

    def run_steps(row):
        errors = []
        for step in steps:
            if stopped():
                return errors
            url = row["info"].get("final_url") or "https://" + row["domain"] + "/"
            emit({"done": counter["done"], "total": total, "phase": step, "percent": 70 + int(30 * progress_state["n"] / max(len(deep), 1)),
                  "message": {"payments": "Payment check: ", "business": "Business profile: "}.get(step, "") + row["domain"]})
            row.pop(step + "_error", None)
            try:
                if step == "payments":
                    row["payments"] = summarise_payments(investigate(row["name"] or row["domain"], url))
                elif step == "business":
                    row["business"] = options["profiler"](url, row["name"] or row["domain"], [], payments=row.get("payments"),
                                                          progress=None, should_stop=stopped)
            except Exception as error:
                row[step + "_error"] = str(error)[:200]
                errors.append(step)
        return errors

    def finish_row(row, errors):
        with lock:
            progress_state["n"] += 1
            if not errors and not stopped():
                row["_complete"] = True
                if checkpoint:
                    checkpoint.put(row)
        emit({"done": counter["done"], "total": total, "phase": "row", "percent": 70 + int(30 * progress_state["n"] / max(len(deep), 1)),
              "message": f"Finished {row['domain']}", "row": row})

    if steps and deep:
        def job(row):
            if stopped():
                return row, ["stopped"]
            return row, run_steps(row)
        with ThreadPoolExecutor(max_workers=max(1, min(int(options.get("crawl_workers", 3)), 6))) as pool:
            outcomes = list(pool.map(job, deep))
        failed = [row for row, errors in outcomes if errors and errors != ["stopped"]]
        for row, errors in outcomes:
            if not errors:
                finish_row(row, errors)
        if failed and not stopped():  # one more go at the ones that failed, a little later, one at a time
            emit({"done": counter["done"], "total": total, "phase": "retry", "percent": 95, "message": f"Trying {len(failed)} sites again that failed the first time"})
            for row in failed:
                if stopped():
                    break
                finish_row(row, run_steps(row))
    for row in finished:  # sites that cannot be crawled (unreachable, unresolved) are complete as they are
        if not steps or row not in deep:
            row["_complete"] = True
            if checkpoint and not row.get("reused"):
                checkpoint.put(row)
    done_rows = [r for r in finished]
    report = {"total": total, "reused": sum(1 for r in done_rows if r.get("reused")),
              "unreachable": sum(1 for r in done_rows if not r["info"].get("resolves")),
              "checked": sum(1 for r in done_rows if r.get("payments")),
              "errors": sum(1 for r in done_rows if r.get("payments_error") or r.get("business_error")),
              "needs_check": sum(1 for r in done_rows if (r.get("resolution") or {}).get("needs_check")),
              "blocked": sum(1 for r in done_rows if (r.get("payments") or {}).get("status") == "blocked")}
    from . import compliance
    def shaped_ids(r):
        ids = dict((r.get("payments") or {}).get("identifiers") or {})
        who = (r.get("info") or {}).get("registrant") or ""
        if who and not re.search(r"redacted|privacy|proxy|whoisguard|withheld|not disclosed|data protected", who, re.I):
            ids["Registrant"] = [who.strip().lower()]
        return ids
    shaped = [{"domain": r["domain"], "identifiers": shaped_ids(r)} for r in done_rows if r.get("payments")]
    groups = compliance.related(shaped)
    for row in done_rows:
        group = next((g for g in groups if row["domain"] in g["sites"]), None)
        if group and row.get("payments"):
            row["payments"]["related"] = [d for d in group["sites"] if d != row["domain"]]
            if row["payments"].get("review"):
                row["payments"]["review"]["reasons"].append("shares identifiers with: " + ", ".join(row["payments"]["related"]))
                row["payments"]["review"]["score"] += 1
                s = row["payments"]["review"]["score"]
                row["payments"]["review"]["priority"] = "High" if s >= 5 else "Medium" if s >= 3 else "Low"
    report["linked_groups"] = len(groups)
    report["overview"] = overview(done_rows)
    return {"kind": options.get("kind", "bulk"), "title": options.get("title", "Website list"), "created": datetime.now(timezone.utc).isoformat(), "links": groups,
            "options": {k: options.get(k) for k in ("payments", "business")},
            "count": len(finished), "stopped": stopped(), "rows": finished, "report": report}
