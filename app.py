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

if sys.stdout is None:
    sys.stdout = open(os.devnull, "w")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w")

from src import bulk, crawl, gemini, domaininfo, engine, export, fetcher, network, profile, prospect, registry, remote, report_docx, storage, tiktok, updater
from src.extract import load_keywords
from src.paths import data_dir, resource_path
from src import cogni, windowstate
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
        self._worker = None
        self._update_info = None
        self._installing = False
        self._pending_sites = []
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
        """The computers in the Cogni account, so one (SAM, "cogni server"...) can be chosen to fetch pages."""
        if not cogni.status()["connected"]:
            return {"ok": False, "error": "Connect Cogni first (Settings, AI review)."}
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
        cogni.set_provider(settings["ai_provider"])
        gemini.set_models(settings["gemini_model"], settings["gemini_fast_model"])
        relay = None
        self._remote_problem = ""
        if settings["remote_mode"] != "off":
            if not cogni.status()["connected"]:
                self._remote_problem = "Cogni is not connected, so the chosen computer cannot be used."
            else:
                try:
                    found = remote.devices()
                    chosen = next((d for d in found if d["id"] == settings["remote_device"]), None) or remote.pick(found)
                    if not chosen:
                        self._remote_problem = "No computer is chosen in Settings (or none is in your Cogni account)."
                    elif not chosen["online"]:
                        self._remote_problem = f"{chosen['name'] or 'The chosen computer'} is offline."
                    elif not chosen["gui"]:
                        self._remote_problem = f"{chosen['name'] or 'The chosen computer'} runs the Cogni agent without screen permission. Start it with --allow-gui so it can open a browser."
                    else:
                        relay = remote.Relay(chosen["id"], chosen["name"])
                        cogni.set_device(chosen["name"])
                except Exception as error:
                    self._remote_problem = "Could not list your Cogni computers: " + str(error)[:100]
        if relay is None:
            cogni.set_device("")
        # a computer you chose is used for everything: its browser opens every page, search, picture and TikTok look-up
        mode = "always" if relay else "off"
        fetcher.configure_remote(relay, mode, search=remote.make_search(relay) if relay else None)
        crawl.DEFAULT_WORKERS["n"] = settings["crawl_workers"]
        return settings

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
        finder = None
        if settings.get("ai_review") and cogni.status()["connected"]:
            finder = lambda n: cogni.find_websites(n, progress=lambda m: self._push("onFind", {"message": m}))  # noqa: E731
        return engine.pick_site(name, finder=finder)

    def start(self, name, url):
        name = (name or "").strip()
        url = (url or "").strip()
        if not name or not url.lower().startswith(("http://", "https://")):
            return {"ok": False, "error": "A company name and a full website address are needed."}
        if self._worker is not None and self._worker.is_alive():
            return {"ok": False, "error": "An investigation is already running."}
        self._stop.clear()
        self._worker = threading.Thread(target=self._run, args=(name, url), daemon=True)
        self._worker.start()
        return {"ok": True}

    def _run(self, name, url):
        settings = self._settings()
        try:
            result = engine.investigate(
                name, url,
                progress=lambda event: self._push("onProgress", event),
                should_stop=self._stop.is_set,
                max_pages=settings["max_pages"],
                use_browser=settings["use_browser"],
                ai=(lambda *a, **k: cogni.deep_review(*a, minutes=settings["ai_minutes"], **k))
                if settings.get("ai_review") and cogni.status()["connected"] else None,
                see=self._see(settings),
            )
            result["id"] = storage.save_run(result)
            self._push("onDone", result)
        except engine.Stopped:
            self._push("onStopped", {})
        except Exception as error:
            self._push("onError", {"message": str(error)[:300]})

    # ---- Cogni AI review -------------------------------------------------
    def cogni_status(self):
        settings = load_settings()
        cogni.set_provider(settings["ai_provider"])
        gemini.set_models(settings["gemini_model"], settings["gemini_fast_model"])
        return cogni.status()

    def cogni_connect(self, email, password):
        try:
            cogni.connect(email, password)
            return {"ok": True, **cogni.status()}
        except cogni.CogniError as error:
            return {"ok": False, "error": str(error)}

    def gemini_connect(self, key):
        """Check a Google AI Studio key with Google and save it (protected for this Windows user)."""
        try:
            found = gemini.connect(key)
            return {"ok": True, "models": found["models"], **cogni.status()}
        except cogni.CogniError as error:
            return {"ok": False, "error": str(error)}

    def gemini_forget(self):
        gemini.forget()
        return {"ok": True, **cogni.status()}

    def gemini_usage(self):
        return {**gemini.status(), "date": gemini.usage()["date"], "searches": gemini.usage()["searches"]}

    def cogni_disconnect(self):
        cogni.forget_account()
        return {"ok": True, **cogni.status()}

    def stop(self):
        self._stop.set()
        return {"ok": True}

    # ---- history and export --------------------------------------------
    def history(self):
        return storage.list_runs()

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

    def _cogni_ready(self, settings):
        return bool(settings.get("ai_review") and cogni.status()["connected"])

    def _see(self, settings):
        """The picture reader (Cogni's image model) when Cogni is connected and picture reading is on."""
        return cogni.see if self._cogni_ready(settings) and settings.get("ai_images", True) else None

    def _profiler(self, settings):
        """Builds the full business profile (whole-site crawl, owner, locations, residency) for one site."""
        if not settings.get("full_profile", True):
            return None
        see = self._see(settings)
        use_ai = self._cogni_ready(settings)

        def run(website, name, pages, payments=None, progress=None, should_stop=None):
            stop = should_stop or self._stop.is_set
            review = None
            if use_ai:
                review = lambda known: cogni.profile_review(  # noqa: E731
                    f"{name} ({website})", known, minutes=settings["ai_minutes"], progress=progress, should_stop=stop)
            deep = settings.get("deep_trace", True)
            person = None
            if use_ai and deep:
                person = lambda who, role, company, known: cogni.person_review(  # noqa: E731
                    who, role, company, known, minutes=max(2, settings["ai_minutes"] // 2), progress=progress, should_stop=stop)
            wider = (lambda prof, crawled, company, domain: network.trace(  # noqa: E731
                prof, crawled, company, domain, progress=progress, should_stop=stop)) if deep else None
            try:
                return profile.run(website, name, pages, max_pages=settings["crawl_pages"], use_browser=settings["use_browser"],
                                   progress=progress, should_stop=stop, see=see, cogni_review=review, payments=payments,
                                   registry_fn=lambda n: registry.lookup(n, see=see, progress=progress),
                                   max_seconds=settings["crawl_minutes"] * 60, network_fn=wider, person_fn=person)
            except Exception as error:
                return {"error": "The business profile could not be built: " + str(error)[:160]}
        return run

    def pick_sites_file(self):
        chosen = self._dialog("OPEN", file_types=("Website lists (*.xlsx;*.xlsm;*.csv;*.txt)", "All files (*.*)"))
        if not chosen:
            return {"ok": False, "cancelled": True}
        path = chosen if isinstance(chosen, str) else chosen[0]
        try:
            found = bulk.read_sites(path)
        except Exception as error:
            return {"ok": False, "error": "That file could not be read: " + str(error)[:120]}
        if not found["sites"]:
            return {"ok": False, "error": "No website addresses were found in that file."}
        self._pending_sites = found["sites"]
        return {"ok": True, "file": os.path.basename(path), "count": len(found["sites"]), "rows_read": found["rows_read"],
                "skipped": found["skipped"], "preview": [{"name": x["name"], "domain": x["domain"]} for x in found["sites"][:8]]}

    def bulk_start(self, options):
        options = options or {}
        if not self._pending_sites:
            return {"ok": False, "error": "Choose a file first."}
        if self._busy():
            return {"ok": False, "error": "Something is already running."}
        self._stop.clear()
        self._worker = threading.Thread(target=self._run_bulk, args=(list(self._pending_sites), options), daemon=True)
        self._worker.start()
        return {"ok": True}

    def _run_bulk(self, sites, options):
        settings = self._settings()
        use_ai = bool(options.get("cogni")) and self._cogni_ready(settings)

        def profile(subject, url, row):
            info = row["info"]
            site = info.get("site") or {}
            known = (f"domain {info.get('domain')}, registered {info.get('registered') or 'unknown'}, registrar {info.get('registrar') or 'unknown'}. "
                     f"TillScout read the site and found: title '{site.get('title', '')}'; emails {site.get('emails') or 'none'}; "
                     f"phones {site.get('phones') or 'none'}; social {list((site.get('socials') or {}).keys()) or 'none'}; "
                     f"registration numbers {site.get('registration_numbers') or 'none'}; places {site.get('places') or 'none'}. "
                     f"Text of the home page: {site.get('excerpt') or '(nothing readable: the site draws itself with JavaScript, so rely on searches and social pages)'}")
            return cogni.profile_review(f"{subject} ({url})", known, minutes=settings["ai_minutes"], should_stop=self._stop.is_set)

        investigate = None
        if options.get("payments"):
            investigate = lambda name, url: engine.investigate(  # noqa: E731
                name, url, should_stop=self._stop.is_set, max_pages=min(settings["max_pages"], 10), use_browser=False, ai=None)
        try:
            batch = bulk.run_bulk(
                sites, {"payments": bool(options.get("payments")), "cogni": use_ai, "wayback": True, "use_browser": settings["use_browser"], "see": self._see(settings), "business": bool(options.get("business")),
                        "profiler": None, "title": str(options.get("title") or "Website list")[:80]},
                progress=lambda event: self._push("onBulk", event), should_stop=self._stop.is_set,
                investigate=investigate, profile=profile if use_ai else None)
            batch["id"] = storage.save_batch(batch)
            self._push("onBulkDone", {"id": batch["id"], "count": batch["count"], "stopped": batch["stopped"]})
        except Exception as error:
            self._push("onBulkError", {"message": str(error)[:300]})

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
        self._worker = threading.Thread(target=self._run_prospect, args=(entities, options), daemon=True)
        self._worker.start()
        return {"ok": True, "count": len(entities)}

    def _run_prospect(self, entities, options):
        settings = self._settings()
        stop = self._stop.is_set
        see = self._see(settings)
        use_ai = bool(options.get("cogni", True)) and self._cogni_ready(settings)

        def find_site(name):
            from src.find_website import rank_candidates, search_websites
            found = rank_candidates(name, search_websites(name, max_results=8))
            if not found:
                return ""
            from urllib.parse import urlparse
            parts = urlparse(found[0]["url"])
            return f"{parts.scheme}://{parts.netloc}/" if parts.netloc else found[0]["url"]

        def investigate(name, url):
            return bulk.summarise_payments(engine.investigate(name, url, should_stop=stop, max_pages=min(settings["max_pages"], 10), use_browser=False, ai=None))

        def profile_fn(url, name, payments, pages_out):
            return profile.run(url, name, [], max_pages=settings["crawl_pages"], use_browser=settings["use_browser"], should_stop=stop, see=see,
                               payments=payments, registry_fn=None, max_seconds=settings["crawl_minutes"] * 60, pages_out=pages_out,
                               network_fn=(lambda prof, crawled, company, domain: network.trace(prof, crawled, company, domain, should_stop=stop)) if settings.get("deep_trace", True) else None)

        def review(name, url, known):
            return cogni.prospect_review(name, url, known, minutes=settings["ai_minutes"], should_stop=stop)

        def reseller_fn(site):
            url = site.get("input") or site["domain"]
            if not url.startswith("http"):
                url = "https://" + url
            prof = profile.run(url, site.get("name", ""), [], max_pages=40, use_browser=settings["use_browser"], should_stop=stop, see=see,
                               registry_fn=lambda n: registry.lookup(n, see=see), max_seconds=150)
            prof = prof or {}
            best = (prof.get("registry") or {}).get("best") or {}
            info = prof.get("domain_info") or {}
            return {"name": site.get("name", ""), "domain": site["domain"], "website": url, "residency": (prof.get("residency") or {}).get("verdict", ""),
                    "registration_numbers": prof.get("registration_numbers", []), "people": [f"{p['name']} ({p['role']})" for p in prof.get("people", [])[:5]],
                    "phone": ", ".join(prof.get("phones", [])[:2]), "city": (prof.get("locations") or [{}])[0].get("text", "")[:80],
                    "registry": best.get("name", ""), "registrar": info.get("registrar", ""), "registered": info.get("registered", "")}

        from src.find_website import run_search
        deps = {"find_site": find_site, "investigate": investigate if options.get("payments", True) else None, "profile_fn": profile_fn,
                "review": review if use_ai else None, "search": run_search, "probe": __import__("src.access", fromlist=["x"]).http_probe,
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
        self._tt_confirm.clear()
        self._worker = threading.Thread(target=self._run_tiktok, args=(options,), daemon=True)
        self._worker.start()
        return {"ok": True}

    def tiktok_default_queries(self):
        return tiktok.DEFAULT_QUERIES

    def _run_tiktok(self, options):
        settings = self._settings()
        use_ai = bool(options.get("cogni")) and self._cogni_ready(settings)
        queries = [q for q in str(options.get("queries") or "").splitlines() if q.strip()] or None

        def profile_ai(row):
            known = f"TikTok bio: {row['bio']}; link in bio: {row['link'] or 'none'}; phones: {', '.join(row['phones']) or 'none'}"
            return cogni.profile_review(f"TikTok account @{row['handle']} ({row['name']}) {row['url']}", known,
                                        minutes=settings["ai_minutes"], should_stop=self._stop.is_set)
        common = dict(progress=lambda event: self._push("onTiktok", event), should_stop=self._stop.is_set,
                      lookup_site=lambda link: domaininfo.lookup(link, wayback=False, use_browser=settings["use_browser"], see=self._see(settings)),
                      profile_ai=profile_ai if use_ai else None, see=self._see(settings))
        maximum = int(options.get("max_profiles") or 40)
        relay = fetcher.REMOTE["relay"]
        if relay:
            self._push("onTiktok", {"message": f"Opening TikTok in the browser on {relay.name or 'the chosen computer'}.", "percent": 2})
        elif self._remote_problem:
            self._push("onTiktok", {"message": self._remote_problem + " Using this PC's browser instead.", "percent": 2})
        try:
            if relay:  # the chosen computer's browser opens TikTok
                batch = tiktok.collect_remote(relay, queries, max_profiles=maximum, confirmed=self._tt_confirm, **common)
            else:
                batch = tiktok.collect(queries, max_profiles=maximum, data_dir_path=data_dir(), show_window=bool(options.get("show_window")), **common)
                if relay and not batch["rows"] and any("could not be reached" in n for n in batch["notes"]):
                    self._push("onTiktok", {"message": f"This network blocks TikTok. Trying again through {relay.name or 'the remote computer'}.", "percent": 5})
                    batch = tiktok.collect_remote(relay, queries, max_profiles=maximum, **common)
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
        for name in ("index.html", "style.css", "app.js", "tools.js", "prospect.js", "splash.js"):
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
        from src import vision  # noqa: F401

    check("domain lookup and TikTok modules", new_modules)
    check("app icon bundled", icon_file)
    check("ui files bundled", ui_files)
    check("keyword list bundled", keywords)
    check("payment provider list bundled", provider_list)
    def ai_module():
        assert cogni.build_prompt("A", "u", [], ["Cards"]) is None

    check("AI review module", ai_module)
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
