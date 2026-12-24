"""TillScout desktop app: a local web UI in a native window (PyWebView + Edge WebView2)."""
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from datetime import datetime, timezone
from urllib.parse import urlparse

if sys.stdout is None:
    sys.stdout = open(os.devnull, "w")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w")

from src import marketplace, casefile, find_website, account, bulk, compare, crawl, domaininfo, engine, export, fetcher, network, profile, prospect, registry, remote, report_docx, signals, social, storage, tiktok, updater
from src.extract import load_keywords
from src.paths import data_dir, resource_path
from src import windowstate
from src.settings import load_settings, save_settings

VERSION = "1.1.0"


def _safe_name(text):
    return re.sub(r"[^A-Za-z0-9._-]+", "-", text).strip("-")[:60] or "report"


class Api:
    """Everything the page can call. Names starting with _ stay private."""

    def __init__(self):
        self._tt_confirm = threading.Event()
        self._window = None
        self._stop = threading.Event()
        self._paused = threading.Event()
        self._worker = None
        self._update_info = None
        self._installing = False
        self._pending_sites = []
        self._pending_names = []
        self._cb_sites, self._cb_names = [], []
        self._pending_entities = []
        self._pending_resellers = []

    # ---- helpers -------------------------------------------------------
    def _push(self, handler, payload):
        if self._window is not None:
            self._window.evaluate_js(f"window.TS && window.TS.{handler}({json.dumps(payload)})")

    # ---- info and settings --------------------------------------------
    def app_info(self):
        return {"version": VERSION, "data_dir": data_dir()}

    def get_settings(self):
        return load_settings()

    # ---- the remote computer (for networks that block sites) ------------
    def remote_devices(self):
        """The computers in the Dwenlite account, so one (SAM, "cogni server"...) can be chosen to fetch pages."""
        if not account.status()["connected"]:
            return {"ok": False, "error": "Sign in to your Dwenlite account first (Settings, Remote computer)."}
        try:
            found = remote.devices()
        except Exception as error:
            return {"ok": False, "error": str(error)[:160]}
        saved = load_settings()
        chosen = saved["remote_device"] or (remote.pick(found) or {}).get("id", "")
        return {"ok": True, "devices": found, "chosen": chosen}

    def remote_test(self, device_id):
        started = time.time()
        relay = remote.Relay(device_id)
        if not relay.online():
            return {"ok": False, "error": relay.last_error or "The computer is not available."}
        got = relay.fetch("https://example.com/")
        if not got.get("ok"):
            return {"ok": False, "error": got.get("error", "The page could not be fetched.")}
        return {"ok": True, "seconds": round(time.time() - started, 1), "title": (re.search(r"<title>(.*?)</title>", got["html"]) or [None, ""])[1]}

    def _settings(self):
        """Settings for a run, with the remote computer switched on or off to match."""
        settings = load_settings()
        relay = None
        self._remote_problem = ""
        if settings["remote_mode"] != "off":
            if not account.status()["connected"]:
                self._remote_problem = "You are not signed in to your Dwenlite account, so the chosen computer cannot be used."
            else:
                try:
                    found = remote.devices()
                    chosen = next((d for d in found if d["id"] == settings["remote_device"]), None) or remote.pick(found)
                    if not chosen:
                        self._remote_problem = "No computer is chosen in Settings (or none is in your Dwenlite account)."
                    elif not chosen["online"]:
                        self._remote_problem = f"{chosen['name'] or 'The chosen computer'} is offline."
                    elif not chosen["gui"]:
                        self._remote_problem = f"{chosen['name'] or 'The chosen computer'} runs the Dwenlite agent without screen permission. Start it with --allow-gui so it can open a browser."
                    else:
                        relay = remote.Relay(chosen["id"], chosen["name"], visible=not bool(settings.get("remote_hidden")))
                except Exception as error:
                    self._remote_problem = "Could not list your Dwenlite computers: " + str(error)[:100]
        # a computer you chose is used for everything: its browser opens every page, search, picture and TikTok look-up
        mode = "always" if relay else "off"
        fetcher.configure_remote(relay, mode, search=remote.make_search(relay) if relay else None)
        crawl.DEFAULT_WORKERS["n"] = settings["crawl_workers"]
        fetcher.set_render_options(scroll=settings["scroll_pages"], expand=settings["expand_sections"], consent=settings["dismiss_banners"],
                                   mobile=settings["mobile_view"])
        return settings

    @staticmethod
    def reading_options(settings):
        """The engine's reading switches for the chosen depth, plus the officer's skip words and extra paths."""
        options = dict(engine.DEPTHS[settings["read_depth"]])
        options["skip_words"] = settings["skip_words"].splitlines()
        options["extra_paths"] = settings["extra_paths"].splitlines()
        options["evidence_dir"] = os.path.join(data_dir(), "evidence")
        return options

    @staticmethod
    def depth_pages(settings):
        return {"quick": min(settings["max_pages"], 15), "standard": settings["max_pages"], "thorough": min(60, int(settings["max_pages"] * 1.5))}[settings["read_depth"]]

    def update_settings(self, values):
        return save_settings(values)

    # ---- investigation --------------------------------------------------
    def search_candidates(self, name):
        name = (name or "").strip()
        if not name:
            return []
        try:
            return engine.find_candidates(name, limit=5)
        except Exception:
            return []

    def find_site(self, name):
        """Pick the official website automatically; the page only shows a list when it cannot be sure."""
        name = (name or "").strip()
        if not name:
            return {"auto": None, "candidates": [], "how": ""}
        settings = self._settings()
        return engine.pick_site(name)

    def start(self, name, url):
        name = (name or "").strip()
        url = (url or "").strip()
        if not name or not url.lower().startswith(("http://", "https://")):
            return {"ok": False, "error": "A company name and a full website address are needed."}
        if self._worker is not None and self._worker.is_alive():
            return {"ok": False, "error": "An investigation is already running."}
        self._stop.clear()
        self._paused.clear()
        self._worker = threading.Thread(target=self._run, args=(name, url), daemon=True)
        self._worker.start()
        return {"ok": True}

    def _run(self, name, url):
        settings = self._settings()
        try:
            result = engine.investigate(
                name, url,
                progress=lambda event: self._push("onProgress", event),
                should_stop=self._should_stop,
                max_pages=self.depth_pages(settings),
                use_browser=settings["use_browser"],
                delay=settings["page_delay"],
                options=self.reading_options(settings),
            )
            try:
                result["changes"] = compare.changes(compare.previous_run(result["domain"], storage.list_runs(), storage.get_run), result)
            except Exception:
                result["changes"] = None
            result["id"] = storage.save_run(result)
            self._push("onDone", result)
        except engine.Stopped:
            self._push("onStopped", {})
        except Exception as error:
            self._push("onError", {"message": str(error)[:300]})

    # ---- Dwenlite account (only used to reach a remote computer) ----------
    def account_status(self):
        return account.status()

    def account_connect(self, email, password):
        try:
            account.connect(email, password)
            return {"ok": True, **account.status()}
        except account.AccountError as error:
            return {"ok": False, "error": str(error)}

    def account_disconnect(self):
        account.forget_account()
        return {"ok": True, **account.status()}

    def _should_stop(self):
        """Checked between steps by every run: waits here while paused, and says True once Stop is pressed."""
        while self._paused.is_set() and not self._stop.is_set():
            time.sleep(0.25)
        return self._stop.is_set()

    def stop(self):
        self._stop.set()
        self._paused.clear()
        return {"ok": True}

    def pause(self):
        self._paused.set()
        return {"ok": True, "paused": True}

    def resume(self):
        self._paused.clear()
        return {"ok": True, "paused": False}

    # ---- history and export --------------------------------------------
    def history(self):
        return storage.list_runs()

    def recent_run(self, url, days=7):
        """The latest saved check of this website from the last `days` days, or None (so a site already done is not done again by accident)."""
        from datetime import datetime, timedelta, timezone
        domain = engine.domain_of(url or "")
        if not domain:
            return None
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        for item in storage.list_runs():
            if engine.domain_of(item["website"]) != domain:
                continue
            try:
                when = datetime.fromisoformat(str(item["created"]).replace("Z", "+00:00"))
                if when.tzinfo is None:
                    when = when.replace(tzinfo=timezone.utc)
            except ValueError:
                return None
            return {"id": item["id"], "company": item["company"], "when": str(item["created"])[:10]} if when >= cutoff else None
        return None

    def get_run(self, run_id):
        return storage.get_run(int(run_id))

    def delete_run(self, run_id):
        storage.delete_run(int(run_id))
        return {"ok": True}

    def export_run(self, run_id, fmt):
        result = storage.get_run(int(run_id))
        if not result:
            return {"ok": False, "error": "Report not found."}
        fmt = "xlsx" if fmt == "xlsx" else "csv"

        import webview
        dialog = getattr(getattr(webview, "FileDialog", None), "SAVE", None)
        if dialog is None:
            dialog = webview.SAVE_DIALOG
        chosen = self._window.create_file_dialog(
            dialog, save_filename=f"{_safe_name(result['company'])}-payment-methods.{fmt}")
        if not chosen:
            return {"ok": False, "cancelled": True}

        path = chosen if isinstance(chosen, str) else chosen[0]
        if not path.lower().endswith("." + fmt):
            path += "." + fmt
        (export.export_xlsx if fmt == "xlsx" else export.export_csv)(result, path)
        return {"ok": True, "path": path}

    def export_casefile(self, run_id):
        result = storage.get_run(int(run_id))
        if not result:
            return {"ok": False, "error": "Report not found."}
        chosen = self._dialog("SAVE", save_filename=f"{_safe_name(result['company'])}-case-file.docx")
        if not chosen:
            return {"ok": False, "cancelled": True}
        path = chosen if isinstance(chosen, str) else chosen[0]
        if not path.lower().endswith(".docx"):
            path += ".docx"
        casefile.build(result, path)
        return {"ok": True, "path": path}

    # ---- bulk website list and TikTok -----------------------------------------
    def _dialog(self, kind, **kwargs):
        import webview
        enum = getattr(webview, "FileDialog", None)
        mode = getattr(enum, kind, None) if enum else None
        if mode is None:
            mode = getattr(webview, kind + "_DIALOG")
        return self._window.create_file_dialog(mode, **kwargs)

    def _busy(self):
        return self._worker is not None and self._worker.is_alive()

    def _profiler(self, settings):
        """Builds the full business profile (whole-site crawl, owner, locations, residency) for one site."""
        def run(website, name, pages, payments=None, progress=None, should_stop=None):
            stop = should_stop or self._should_stop
            deep = settings.get("deep_trace", True)
            wider = (lambda prof, crawled, company, domain: network.trace(  # noqa: E731
                prof, crawled, company, domain, progress=progress, should_stop=stop)) if deep else None
            try:
                return profile.run(website, name, pages, max_pages=(min(settings["crawl_pages"], 25) if fetcher.REMOTE["relay"] else settings["crawl_pages"]), use_browser=settings["use_browser"],
                                   progress=progress, should_stop=stop, payments=payments,
                                   registry_fn=lambda n: registry.lookup(n, progress=progress),
                                   max_seconds=settings["crawl_minutes"] * 60, network_fn=wider)
            except Exception as error:
                return {"error": "The business profile could not be built: " + str(error)[:160]}
        return run

    def pick_sites_file(self, target="list"):
        chosen = self._dialog("OPEN", file_types=("Website lists (*.xlsx;*.xlsm;*.csv;*.txt)", "All files (*.*)"))
        if not chosen:
            return {"ok": False, "cancelled": True}
        path = chosen if isinstance(chosen, str) else chosen[0]
        try:
            found = bulk.read_entries(path)
        except Exception as error:
            return {"ok": False, "error": "That file could not be read: " + str(error)[:120]}
        if not found["sites"] and not found["names"]:
            return {"ok": False, "error": "No website addresses or company names were found in that file."}
        if target == "crawler":
            self._cb_sites, self._cb_names = found["sites"], found["names"]
        else:
            self._pending_sites, self._pending_names = found["sites"], found["names"]
        return {"ok": True, "file": os.path.basename(path), "count": len(found["sites"]), "names": len(found["names"]), "rows_read": found["rows_read"],
                "skipped": found["skipped"], "preview": [{"name": x["name"], "domain": x["domain"]} for x in found["sites"][:8]],
                "name_preview": [x["name"] for x in found["names"][:6]]}

    def crawler_bulk_start(self, options):
        """The Crawler's own bulk mode: every site or company name in the file gets the full payment check; no registrar or hosting look-ups."""
        options = dict(options or {})
        if not self._cb_sites and not self._cb_names:
            return {"ok": False, "error": "Choose a file first."}
        if self._busy():
            return {"ok": False, "error": "Something is already running."}
        self._stop.clear()
        self._paused.clear()
        self._worker = threading.Thread(target=self._run_bulk, args=(list(self._cb_sites) + list(self._cb_names), dict(options, payments=True)),
                                        kwargs={"channel": "CrawlBulk", "kind": "payments", "facts": False}, daemon=True)
        self._worker.start()
        return {"ok": True}

    def bulk_checkpoint(self):
        """True when an interrupted list run can be continued."""
        return os.path.exists(os.path.join(data_dir(), "bulk-checkpoint.json"))

    def bulk_start(self, options):
        options = options or {}
        if not self._pending_sites and not self._pending_names:
            return {"ok": False, "error": "Choose a file first."}
        if self._busy():
            return {"ok": False, "error": "Something is already running."}
        self._stop.clear()
        self._paused.clear()
        self._worker = threading.Thread(target=self._run_bulk, args=(list(self._pending_sites) + list(self._pending_names), options), daemon=True)
        self._worker.start()
        return {"ok": True}

    @staticmethod
    def _recent_rows(kinds, want_payments, days=30):
        """Results from earlier lists in the last `days` days, by domain, so a site that was already checked is not checked again."""
        from datetime import datetime, timedelta, timezone
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        found = {}
        try:
            for kind in kinds:
                for item in storage.list_batches(kind)[:40]:
                    try:
                        when = datetime.fromisoformat(str(item["created"]).replace("Z", "+00:00"))
                        if when.tzinfo is None:
                            when = when.replace(tzinfo=timezone.utc)
                    except ValueError:
                        continue
                    if when < cutoff:
                        continue
                    for row in (storage.get_batch(item["id"]) or {}).get("rows", []):
                        usable = row.get("payments") and not row.get("payments_error") if want_payments else (row.get("info") or {}).get("resolves")
                        if row.get("domain") and usable and not row.get("unresolved") and row["domain"] not in found:
                            found[row["domain"]] = dict(row, reused_from=str(item["created"])[:10])
        except Exception:
            pass
        return found

    def _bulk_investigator(self, settings, stop=None):
        """Every site in a list is read exactly as a single check is: same depth, pages, browser, delays and reading options."""
        options = self.reading_options(settings)
        pages = self.depth_pages(settings)
        return lambda name, url: engine.investigate(  # run_bulk summarises the result itself
            name, url, should_stop=stop or self._should_stop, max_pages=pages, use_browser=settings["use_browser"],
            delay=settings["page_delay"], options=options)

    def _run_bulk(self, sites, options, channel="Bulk", kind="bulk", facts=True):
        settings = self._settings()

        investigate = None
        if options.get("payments"):
            investigate = self._bulk_investigator(settings)
        try:
            names = [s for s in sites if not s["domain"]]
            sites = [s for s in sites if s["domain"]]
            unresolved = []
            if names:
                def pick(name):
                    found = find_website.search_websites(name)
                    ranked = find_website.rank_candidates(name, found)
                    auto = next((c for c in ranked if find_website.confident_match(name, c)), None)
                    return {"auto": auto, "candidates": ranked[:4], "how": "search"}
                resolved, unresolved = bulk.resolve_names(names, pick, progress=lambda e: self._push("on" + channel, e), should_stop=self._should_stop)
                have = {s["domain"] for s in sites}
                sites += [s for s in resolved if s["domain"] not in have]
            checkpoint = bulk.BulkCheckpoint(os.path.join(data_dir(), "bulk-checkpoint.json" if kind == "bulk" else "crawler-checkpoint.json"), bulk.list_key(sites + unresolved))
            prefilled = {}
            if options.get("reuse_recent", True):
                prefilled.update(self._recent_rows(("payments", "bulk") if facts is False else ("bulk",), bool(options.get("payments"))))
            if options.get("resume", True):
                prefilled.update(checkpoint.load())
            batch = bulk.run_bulk(
                sites, {"payments": bool(options.get("payments")), "facts": facts, "kind": kind, "crawl_workers": 1 if fetcher.REMOTE["relay"] else 3, "wayback": True, "use_browser": settings["use_browser"],
                        "profiler": None, "title": str(options.get("title") or "Website list")[:80]},
                progress=lambda event: self._push("on" + channel, event), should_stop=self._should_stop,
                investigate=investigate, prefilled=prefilled, checkpoint=checkpoint)
            try:
                earlier = [b for b in storage.list_batches(kind) if b["title"] == batch.get("title")][:1]
                if earlier:
                    batch["changed"] = bulk.diff_rows((storage.get_batch(earlier[0]["id"]) or {}).get("rows", []), batch["rows"])
            except Exception:
                pass
            batch["rows"] += [bulk.unresolved_row(u) for u in unresolved]
            batch["count"] = len(batch["rows"])
            batch["report"]["unresolved"] = len(unresolved)
            if not batch["stopped"]:
                checkpoint.clear()
            batch["id"] = storage.save_batch(batch)
            self._push("on" + channel + "Done", {"id": batch["id"], "count": batch["count"], "stopped": batch["stopped"]})
        except Exception as error:
            self._push("on" + channel + "Error", {"message": str(error)[:300]})

    # ---- prospect reports (non-resident entities) ---------------------
    def prospect_pick(self, which):
        chosen = self._dialog("OPEN", file_types=("Lists (*.xlsx;*.xlsm;*.csv;*.txt)", "All files (*.*)"))
        if not chosen:
            return {"ok": False, "cancelled": True}
        path = chosen if isinstance(chosen, str) else chosen[0]
        try:
            found = bulk.read_sites(path, limit=20000)
        except Exception as error:
            return {"ok": False, "error": "That file could not be read: " + str(error)[:120]}
        if not found["sites"]:
            return {"ok": False, "error": "No website addresses were found in that file."}
        if which == "resellers":
            self._pending_resellers = found["sites"]
        else:
            self._pending_entities = found["sites"]
        return {"ok": True, "file": os.path.basename(path), "count": len(found["sites"]),
                "preview": [{"name": x["name"], "domain": x["domain"]} for x in found["sites"][:6]]}

    def prospect_clear(self, which):
        if which == "resellers":
            self._pending_resellers = []
        else:
            self._pending_entities = []
        return {"ok": True}

    def prospect_start(self, options):
        options = options or {}
        if self._busy():
            return {"ok": False, "error": "Something is already running."}
        entities = prospect.parse_entities(options.get("text", ""))
        if self._pending_entities:
            start = max(0, int(options.get("start") or 0))
            entities += [{"name": s["name"], "input": s["input"]} for s in self._pending_entities[start:start + max(1, min(int(options.get("count") or 10), 25))]]
        if not entities:
            return {"ok": False, "error": "Type at least one company name or website, or choose a list."}
        entities = entities[:25]
        self._stop.clear()
        self._paused.clear()
        self._worker = threading.Thread(target=self._run_prospect, args=(entities, options), daemon=True)
        self._worker.start()
        return {"ok": True, "count": len(entities)}

    def _run_prospect(self, entities, options):
        settings = self._settings()
        stop = self._should_stop

        def find_site(name):
            from src.find_website import rank_candidates, search_websites
            found = rank_candidates(name, search_websites(name, max_results=8))
            if not found:
                return ""
            from urllib.parse import urlparse
            parts = urlparse(found[0]["url"])
            return f"{parts.scheme}://{parts.netloc}/" if parts.netloc else found[0]["url"]

        investigate = self._bulk_investigator(settings, stop)

        def profile_fn(url, name, payments, pages_out):
            return profile.run(url, name, [], max_pages=(min(settings["crawl_pages"], 25) if fetcher.REMOTE["relay"] else settings["crawl_pages"]), use_browser=settings["use_browser"], should_stop=stop,
                               payments=payments, registry_fn=None, max_seconds=settings["crawl_minutes"] * 60, pages_out=pages_out,
                               network_fn=(lambda prof, crawled, company, domain: network.trace(prof, crawled, company, domain, should_stop=stop)) if settings.get("deep_trace", True) else None)

        def reseller_fn(site):
            url = site.get("input") or site["domain"]
            if not url.startswith("http"):
                url = "https://" + url
            prof = profile.run(url, site.get("name", ""), [], max_pages=40, use_browser=settings["use_browser"], should_stop=stop,
                               registry_fn=lambda n: registry.lookup(n), max_seconds=150)
            prof = prof or {}
            best = (prof.get("registry") or {}).get("best") or {}
            info = prof.get("domain_info") or {}
            return {"name": site.get("name", ""), "domain": site["domain"], "website": url, "residency": (prof.get("residency") or {}).get("verdict", ""),
                    "registration_numbers": prof.get("registration_numbers", []), "people": [f"{p['name']} ({p['role']})" for p in prof.get("people", [])[:5]],
                    "phone": ", ".join(prof.get("phones", [])[:2]), "city": (prof.get("locations") or [{}])[0].get("text", "")[:80],
                    "registry": best.get("name", ""), "registrar": info.get("registrar", ""), "registered": info.get("registered", "")}

        from src.find_website import run_search
        deps = {"find_site": find_site, "investigate": investigate if options.get("payments", True) else None, "profile_fn": profile_fn,
                "search": run_search, "probe": __import__("src.access", fromlist=["x"]).http_probe,
                "reseller_fn": reseller_fn}
        resellers = list(self._pending_resellers) if options.get("resellers") else None
        try:
            batch = prospect.run_batch(entities, deps, {"title": str(options.get("title") or "Prospect batch")[:80]},
                                       progress=lambda event: self._push("onProspect", event), should_stop=stop, resellers=resellers)
            batch["id"] = storage.save_batch(batch)
            self._push("onProspectDone", {"id": batch["id"], "count": batch["count"], "stopped": batch["stopped"]})
        except Exception as error:
            self._push("onProspectError", {"message": str(error)[:300]})

    def export_prospect(self, batch_id, mode):
        """mode: 'weekly', 'all' (one Word file per entity, into a folder) or a row number for a single report."""
        batch = storage.get_batch(int(batch_id))
        if not batch:
            return {"ok": False, "error": "Not found."}
        stem = _safe_name(batch.get("title", "prospects"))
        if mode == "all":
            chosen = self._dialog("FOLDER")
            if not chosen:
                return {"ok": False, "cancelled": True}
            folder = chosen if isinstance(chosen, str) else chosen[0]
            paths = report_docx.write_all(batch, folder)
            return {"ok": True, "path": folder, "count": len(paths)}
        if mode == "weekly":
            name, make = f"weekly report - {stem}.docx", lambda p: report_docx.write_weekly(batch, p)
        else:
            row = batch["rows"][int(mode)]
            name, make = f"{_safe_name(row['entity'].get('name') or 'entity')} - prospect report.docx", lambda p: report_docx.write_report(row, p)
        chosen = self._dialog("SAVE", save_filename=name)
        if not chosen:
            return {"ok": False, "cancelled": True}
        path = chosen if isinstance(chosen, str) else chosen[0]
        if not path.lower().endswith(".docx"):
            path += ".docx"
        make(path)
        return {"ok": True, "path": path}

    def tiktok_continue(self):
        """The person says they have logged in to TikTok on the chosen computer."""
        self._tt_confirm.set()
        return {"ok": True}

    def tiktok_start(self, options):
        options = options or {}
        if self._busy():
            return {"ok": False, "error": "Something is already running."}
        self._stop.clear()
        self._paused.clear()
        self._tt_confirm.clear()
        self._worker = threading.Thread(target=self._run_tiktok, args=(options,), daemon=True)
        self._worker.start()
        return {"ok": True}

    # ---- E-commerce crawling (marketplaces) ---------------------------------
    def market_info(self):
        return {"platforms": marketplace.platform_list(), "queries": marketplace.DEFAULT_QUERIES}

    def market_start(self, options):
        options = options or {}
        if self._busy():
            return {"ok": False, "error": "Something is already running."}
        if not [p for p in options.get("platforms") or [] if p in marketplace.load_platforms()]:
            return {"ok": False, "error": "Choose at least one platform."}
        self._stop.clear()
        self._paused.clear()
        self._tt_confirm.clear()
        self._worker = threading.Thread(target=self._run_market, args=(options,), daemon=True)
        self._worker.start()
        return {"ok": True}

    def market_checkpoint(self):
        return marketplace.checkpoint_summary(os.path.join(data_dir(), "market-checkpoint.json"))

    def market_discard_checkpoint(self):
        marketplace.Checkpoint(os.path.join(data_dir(), "market-checkpoint.json"), "").clear()
        return {"ok": True}

    def open_marketplace_config(self):
        user_file = os.path.join(data_dir(), "marketplaces.yaml")
        if not os.path.exists(user_file):
            with open(resource_path("config/marketplaces.yaml"), encoding="utf-8") as source, open(user_file, "w", encoding="utf-8") as target:
                target.write(source.read())
        try:
            os.startfile(user_file)  # noqa: S606 - Windows only
        except Exception:
            return {"ok": False, "path": user_file}
        return {"ok": True, "path": user_file}

    NOTE_STATES = ("New", "To review", "Visited", "Not relevant")

    def _notes_path(self):
        return os.path.join(data_dir(), "seller-notes.json")

    def market_notes(self):
        """The officer's status and note for each seller, by seller key."""
        try:
            with open(self._notes_path(), encoding="utf-8") as handle:
                return json.load(handle)
        except Exception:
            return {}

    def market_set_status(self, key, status, note=""):
        if status not in self.NOTE_STATES:
            return {"ok": False, "error": "Unknown status."}
        notes = self.market_notes()
        notes[str(key)] = {"status": status, "note": str(note or "")[:500], "updated": datetime.now(timezone.utc).isoformat()}
        with open(self._notes_path(), "w", encoding="utf-8") as handle:
            json.dump(notes, handle)
        return {"ok": True}

    def _other_lists(self):
        """Phones and websites already seen in TikTok runs and website / Crawler lists, so a seller on a marketplace can be tied to them."""
        known = []
        try:
            for kind, source in (("tiktok", "TikTok"), ("bulk", "Website list"), ("payments", "Crawler list")):
                for item in storage.list_batches(kind)[:10]:
                    for row in (storage.get_batch(item["id"]) or {}).get("rows", []):
                        if kind == "tiktok":
                            known.append({"source": source, "label": "@" + row.get("handle", ""), "phones": row.get("phones", []) + ["+233" + str(w)[-9:] for w in row.get("whatsapp", [])],
                                          "sites": [urlparse(row.get("link") or "").netloc] if row.get("link") else []})
                        else:
                            site = (row.get("info") or {}).get("site") or {}
                            known.append({"source": source, "label": row.get("domain", ""), "phones": site.get("phones", []), "sites": [row.get("domain", "")]})
        except Exception:
            pass
        return known

    def _previous_sellers(self):
        previous = {}
        try:
            for item in reversed(storage.list_batches("market")):  # oldest first, so the newest result wins
                for row in (storage.get_batch(item["id"]) or {}).get("rows", []):
                    previous[row["key"]] = dict(row, seen_on=str(item["created"])[:10])
        except Exception:
            pass
        return previous

    def _known_sellers(self):
        known = set()
        try:
            for item in storage.list_batches("market"):
                for row in (storage.get_batch(item["id"]) or {}).get("rows", []):
                    known.add(row.get("key"))
        except Exception:
            pass
        return known

    def _run_market(self, options):
        settings = self._settings()
        queries = [q for q in str(options.get("queries") or "").splitlines() if q.strip()] or list(marketplace.DEFAULT_QUERIES)
        queries = marketplace.expand_queries(queries, options.get("breadth") or "standard")[:60]
        platforms = [p for p in options.get("platforms") or [] if p in marketplace.load_platforms()]
        say = lambda event: self._push("onMarket", event)  # noqa: E731
        reader = None
        try:
            def note(message, percent=None, row=None, login=None):
                event = {"message": message, "percent": percent, "row": row}
                if login is not None:
                    event["login"] = login
                say(event)
            relay = fetcher.REMOTE["relay"]
            if relay:
                note(f"Opening the marketplaces in the browser on {relay.name or 'the chosen computer'}.", 2)
                try:
                    if not relay.online():
                        note(f"{relay.name or 'The chosen computer'} did not answer: {relay.last_error or 'it may be offline'}. Check it is online in Dwenlite.", 2)
                except Exception:
                    pass
                reader = marketplace.RelayReader(relay, note, self._should_stop)
            else:
                if self._remote_problem:
                    note(self._remote_problem + " Using this PC's browser instead.", 2)
                reader = marketplace.MarketBrowser(data_dir(), note, self._should_stop, confirmed=self._tt_confirm, show=bool(options.get("show_window")))
            investigate = self._bulk_investigator(settings)
            site_fn = (lambda url, name: bulk.summarise_payments(investigate(name, url))) if options.get("check_sites") else None
            key = "|".join(platforms) + "#" + "|".join(queries)
            checkpoint = marketplace.Checkpoint(os.path.join(data_dir(), "market-checkpoint.json"), key)
            batch = marketplace.collect(
                reader, platforms, queries, pages_per_search=max(1, min(5, int(options.get("pages") or 2))),
                listings_per_search=max(3, min(40, int(options.get("listings") or 12))), max_sellers=max(5, min(300, int(options.get("max_sellers") or 40))),
                pace=options.get("pace") or "normal", skip_keys=(self._known_sellers() if options.get("skip_known", True) else set()) | {k for k, v in self.market_notes().items() if v.get("status") == "Not relevant"},
                previous=self._previous_sellers(), known_elsewhere=self._other_lists(), debug_dir=os.path.join(data_dir(), "market-debug"),
                registry_fn=(lambda n: registry.lookup(n)) if options.get("registry", True) else None, site_fn=site_fn,
                progress=say, should_stop=self._should_stop, checkpoint=checkpoint, resume=bool(options.get("resume")))
            if not batch["stopped"]:
                checkpoint.clear()
            batch["title"] = options.get("title") or "E-commerce sellers"
            batch["id"] = storage.save_batch(batch)
            self._push("onMarketDone", {"id": batch["id"], "count": batch["count"], "stopped": batch["stopped"], "notes": batch["notes"]})
        except Exception as error:
            self._push("onMarketError", {"message": str(error)[:300]})
        finally:
            if reader:
                reader.close()

    def tiktok_default_queries(self):
        return tiktok.DEFAULT_QUERIES

    def tiktok_checkpoint(self):
        """Summary of an unfinished TikTok run that can be continued, or None."""
        return tiktok.checkpoint_summary(os.path.join(data_dir(), "tiktok-checkpoint.json"))

    def tiktok_discard_checkpoint(self):
        try:
            os.remove(os.path.join(data_dir(), "tiktok-checkpoint.json"))
        except OSError:
            pass
        return {"ok": True}

    def _known_tiktok_handles(self):
        """Accounts already kept in earlier TikTok runs (so a new run can skip them and show only new ones)."""
        known = set()
        try:
            for item in storage.list_batches("tiktok"):
                batch = storage.get_batch(item["id"]) or {}
                known |= {r.get("handle", "").lower() for r in batch.get("rows", [])}
        except Exception:
            pass
        return known

    def _run_tiktok(self, options):
        settings = self._settings()
        queries = [q for q in str(options.get("queries") or "").splitlines() if q.strip()] or list(tiktok.DEFAULT_QUERIES)
        queries = social.expand_queries(queries, options.get("breadth") or "standard")
        common = dict(progress=lambda event: self._push("onTiktok", event), should_stop=self._should_stop,
                      lookup_site=lambda link: domaininfo.lookup(link, wayback=False, use_browser=settings["use_browser"]))
        maximum = int(options.get("max_profiles") or 40)
        scrolls = max(2, min(30, int(options.get("scrolls") or 5)))
        relay = fetcher.REMOTE["relay"]
        if relay:
            self._push("onTiktok", {"message": f"Opening TikTok in the browser on {relay.name or 'the chosen computer'}.", "percent": 2})
        elif self._remote_problem:
            self._push("onTiktok", {"message": self._remote_problem + " Using this PC's browser instead.", "percent": 2})
        try:
            base = [q for q in str(options.get("queries") or "").splitlines() if q.strip()] or list(tiktok.DEFAULT_QUERIES)
            more = [q for q in social.expand_queries(base, "wide") if q not in queries]  # wider phrases, tried only when too few NEW accounts turn up
            extra = dict(pace=options.get("pace") or "normal", resume=bool(options.get("resume")), confirmed=self._tt_confirm,
                         skip_handles=self._known_tiktok_handles() if options.get("skip_known") else (),
                         social_browser=bool(options.get("social_browser", True)), extra_queries=more)
            if relay:  # the chosen computer's browser opens TikTok
                batch = tiktok.collect_remote(relay, queries, max_profiles=maximum, scrolls=min(scrolls, 10), confirmed=self._tt_confirm,
                                              skip_handles=extra["skip_handles"], extra_queries=more, **common)
            else:
                batch = tiktok.collect(queries, max_profiles=maximum, scrolls=scrolls, data_dir_path=data_dir(), show_window=bool(options.get("show_window")), **extra, **common)
                if relay and not batch["rows"] and any("could not be reached" in n for n in batch["notes"]):
                    self._push("onTiktok", {"message": f"This network blocks TikTok. Trying again through {relay.name or 'the remote computer'}.", "percent": 5})
                    batch = tiktok.collect_remote(relay, queries, max_profiles=maximum, scrolls=min(scrolls, 10), **common)
            batch["id"] = storage.save_batch(batch)
            self._push("onTiktokDone", {"id": batch["id"], "count": batch["count"], "stopped": batch["stopped"], "notes": batch["notes"]})
        except Exception as error:
            self._push("onTiktokError", {"message": str(error)[:300]})

    def batches(self, kind):
        return storage.list_batches(kind)

    def get_batch(self, batch_id):
        return storage.get_batch(int(batch_id))

    def delete_batch(self, batch_id):
        storage.delete_batch(int(batch_id))
        return {"ok": True}

    def export_batch(self, batch_id, fmt):
        batch = storage.get_batch(int(batch_id))
        if not batch:
            return {"ok": False, "error": "Not found."}
        fmt = "xlsx" if fmt == "xlsx" else "csv"
        if batch.get("kind") == "market":
            notes = self.market_notes()
            for row in batch.get("rows", []):
                row["officer"] = notes.get(row.get("key"), {})
        chosen = self._dialog("SAVE", save_filename=f"tillscout-{batch['kind']}-{_safe_name(batch.get('title', 'list'))}.{fmt}")
        if not chosen:
            return {"ok": False, "cancelled": True}
        path = chosen if isinstance(chosen, str) else chosen[0]
        if not path.lower().endswith("." + fmt):
            path += "." + fmt
        export.export_batch(batch, path, fmt)
        return {"ok": True, "path": path}

    def open_path(self, path):
        if isinstance(path, str) and os.path.exists(path):
            self._open_path(os.path.dirname(path))
        return {"ok": True}

    # ---- updates ---------------------------------------------------------
    def check_update(self):
        info = updater.check_for_update(VERSION)
        self._update_info = info if info.get("available") else None
        return {key: value for key, value in info.items() if not key.endswith("_url")}

    def install_update(self):
        info = self._update_info
        if not info or not info.get("available"):
            return {"ok": False, "error": "Check for updates first."}
        if self._installing:
            return {"ok": False, "error": "An update is already being installed."}
        if self._worker is not None and self._worker.is_alive():
            return {"ok": False, "error": "Wait for the investigation to finish, then update."}
        self._installing = True
        threading.Thread(target=self._install, args=(info,), daemon=True).start()
        return {"ok": True}

    def _install(self, info):
        try:
            path = updater.download_update(info, progress=lambda e: self._push("onUpdateProgress", e))
            self._push("onUpdateProgress", {"stage": "restart", "message": "Restarting…", "percent": 100})
            updater.apply_update(path)
        except updater.UpdateError as error:
            self._installing = False
            self._push("onUpdateError", {"message": str(error)})
            return
        except Exception as error:
            self._installing = False
            self._push("onUpdateError", {"message": "The update failed: " + str(error)[:200]})
            return
        time.sleep(0.8)
        try:
            self._window.destroy()
        finally:
            os._exit(0)

    # ---- small conveniences ---------------------------------------------
    def open_link(self, url):
        if isinstance(url, str) and url.lower().startswith(("http://", "https://")):
            webbrowser.open(url)
        return {"ok": True}

    def _open_path(self, path):
        if sys.platform.startswith("win"):
            os.startfile(path)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])

    def open_keywords(self):
        user_file = os.path.join(data_dir(), "keywords.yaml")
        if not os.path.exists(user_file):
            with open(resource_path("config/keywords.yaml"), encoding="utf-8") as source:
                text = source.read()
            with open(user_file, "w", encoding="utf-8") as target:
                target.write(text)
        self._open_path(user_file)
        return {"ok": True}

    def registry_test(self, name="Melcom"):
        """A live test of the Registrar General's search from this PC, with the real reason if it fails."""
        started = time.time()
        got = registry.search_rgd(str(name or "Melcom"))
        if got["error"]:
            return {"ok": False, "error": got["error"]}
        if got["needs_person"]:
            return {"ok": False, "error": "The register is showing a security check. Open it in a browser once, then try again."}
        return {"ok": True, "seconds": round(time.time() - started, 1), "found": got["total"], "first": [m["name"] for m in got["rows"][:3]]}

    def open_registry_config(self):
        user_file = os.path.join(data_dir(), "registry.yaml")
        if not os.path.exists(user_file):
            with open(resource_path("config/registry.yaml"), encoding="utf-8") as source:
                text = source.read()
            with open(user_file, "w", encoding="utf-8") as target:
                target.write(text)
        self._open_path(user_file)
        return {"ok": True}

    def open_data_folder(self):
        self._open_path(data_dir())
        return {"ok": True}


def selftest(report_path):
    """Used by the build to prove the packaged exe has everything it needs."""
    lines, ok = [], True

    def check(name, action):
        nonlocal ok
        try:
            action()
            lines.append(f"PASS {name}")
        except Exception as error:
            ok = False
            lines.append(f"FAIL {name}: {error!r}")

    def provider_list():
        from src.providers import load_providers
        assert "Paystack" in load_providers()

    def ui_files():
        for name in ("index.html", "style.css", "app.js", "tools.js", "prospect.js", "market.js", "splash.js"):
            assert os.path.exists(resource_path(f"ui/{name}")), name
        assert os.path.exists(report_docx.template_path()), "prospect template"

    def keywords():
        assert "Cards" in load_keywords()
        assert registry.load_config()["search_pages"], "registry.yaml missing"

    def history():
        os.environ["TILLSCOUT_HOME"] = tempfile.mkdtemp()
        sample = {"company": "Test", "website": "https://t.example", "status": "ok",
                  "channel": "Online", "methods": [], "created": "2026-01-01T00:00:00+00:00"}
        run_id = storage.save_run(sample)
        assert storage.get_run(run_id)["company"] == "Test"

    def window_toolkit():
        import webview  # noqa: F401

    def browser_driver():
        from playwright.sync_api import sync_playwright  # noqa: F401

    def update_source():
        assert updater.update_repo(), "update_source.json missing or invalid"
        assert updater.parse_version(VERSION), VERSION

    def search_library():
        from ddgs import DDGS  # noqa: F401

    def domain_parsing():
        import tldextract
        assert tldextract.extract("https://shop.example.com/x").top_domain_under_public_suffix == "example.com"

    def web_client():
        import httpx  # noqa: F401
        from src import fetcher  # noqa: F401

    def extraction():
        from src.extract import find_payment_terms
        found = find_payment_terms("<p>We accept Visa and Apple Pay.</p>", "https://t.example", load_keywords())
        assert {f["term"] for f in found} >= {"Visa", "Apple Pay"}

    def icon_file():
        path = resource_path("assets/tillscout.ico")
        with open(path, "rb") as handle:
            assert handle.read(4) == b"\x00\x00\x01\x00", "not an .ico file"

    def new_modules():
        import dns.resolver  # noqa: F401
        assert domaininfo.registered_domain("https://shop.example.com.gh/x") == "example.com.gh"
        assert tiktok.ghana_signals("Accra delivery")

    check("domain lookup and TikTok modules", new_modules)
    check("app icon bundled", icon_file)
    check("ui files bundled", ui_files)
    check("keyword list bundled", keywords)
    check("payment provider list bundled", provider_list)
    def picture_reading():
        from io import BytesIO

        from PIL import Image, ImageDraw
        from src import ocr
        assert ocr.available(), "OCR engine missing from the build"
        image = Image.new("RGB", (600, 100), "white")
        ImageDraw.Draw(image).text((20, 30), "PAY WITH MOMO", fill="black")
        buffer = BytesIO()
        image.save(buffer, "PNG")
        ocr.read_bytes(buffer.getvalue())  # must run without raising; the default font is too small to rely on the words

    check("picture reading", picture_reading)

    def signals_module():
        assert signals.analyse([{"url": "u", "html": "<p>Pay with MTN MoMo</p>", "source": "company website"}])["evidence"] is not None

    check("page signal module", signals_module)
    check("history database", history)
    check("window toolkit", window_toolkit)
    check("browser driver", browser_driver)
    check("update source readable", update_source)
    check("search library", search_library)
    check("domain parsing", domain_parsing)
    check("web client and fetcher", web_client)
    check("payment term extraction", extraction)

    with open(report_path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + ("\nALL OK\n" if ok else "\nFAILED\n"))
    return 0 if ok else 1


def main():
    if "--selftest" in sys.argv:
        target = sys.argv[sys.argv.index("--selftest") + 1]
        sys.exit(selftest(target))

    try:  # own taskbar identity so Windows uses TillScout's icon, not a cached one
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("GRA.TillScout")
    except Exception:
        pass

    import webview

    api = Api()
    saved = windowstate.load()
    try:
        screens = list(webview.screens)
    except Exception:
        screens = []
    if saved and not windowstate.on_screen(saved, screens):
        saved = None
    # First run (or the saved spot is gone): open maximized so it never lands half off-screen.
    options = {"maximized": True} if not saved else {
        "maximized": saved["maximized"], "x": saved["x"], "y": saved["y"],
        "width": saved["width"], "height": saved["height"]}
    if "width" not in options:
        options.update(width=1240, height=820)
    window = webview.create_window(
        "TillScout",
        url=resource_path("ui/index.html"),
        js_api=api,
        min_size=(windowstate.MIN_W, windowstate.MIN_H),
        background_color="#090E13",
        **options,
    )
    api._window = window

    def remember():
        try:
            maximized = "Maximized" in str(window.native.WindowState)
        except Exception:
            maximized = False
        keep = dict(saved) if saved else {"x": 80, "y": 60, "width": 1240, "height": 820}
        if not maximized and window.width >= windowstate.MIN_W and window.height >= windowstate.MIN_H:
            keep = {"x": int(window.x), "y": int(window.y),
                    "width": int(window.width), "height": int(window.height)}
        keep["maximized"] = maximized
        windowstate.save(keep)

    window.events.closing += remember
    # Keep painting on the GPU and scrolling smooth; the page draws at the monitor's refresh rate.
    os.environ.setdefault("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS",
                          "--enable-gpu-rasterization --enable-zero-copy --enable-smooth-scrolling")
    webview.start(debug="--debug" in sys.argv, icon=resource_path("assets/tillscout.ico"))


if __name__ == "__main__":
    main()
