"use strict";

/* Website list and TikTok views. Everything from the web goes in through h() / textContent only. */
window.Tools = (() => {
  const show$ = (ids, name) => ids.forEach((id) => { $(id).hidden = id !== name; });
  const BULK = ["#bulk-idle", "#bulk-running", "#bulk-result"];
  const TT = ["#tt-idle", "#tt-running", "#tt-result"];
  const live = { bulk: [], tt: [] };

  function fact(label, value) {
    if (value == null || value === "" || (Array.isArray(value) && !value.length)) return null;
    return [h("dt", { text: label }), h("dd", {}, Array.isArray(value) ? value.join(", ") : String(value))];
  }

  function extLink(url, label) {
    return h("button", { class: "linkish mono", type: "button", title: url, onclick: () => api().open_link(url) }, label || url);
  }

  function ageText(info) {
    if (info.age_years == null || info.age_years === "") return info.registered || "unknown";
    return info.registered + " (" + info.age_years + " yr)";
  }

  /* ---------- one website's facts ---------- */
  function siteFacts(info) {
    const site = info.site || {}, host = info.hosting || {}, cert = info.certificate || {}, dns = info.dns || {};
    const socials = Object.entries(site.socials || {});
    const items = [
      fact("Registrar", info.registrar ? info.registrar + (info.registrar_iana_id ? " (IANA " + info.registrar_iana_id + ")" : "") : ""),
      fact("Registered", info.registered ? ageText(info) : ""),
      fact("Last updated", info.updated), fact("Expires", info.expires),
      fact("Registrant", info.registrant ? info.registrant + (info.registrant_country ? ", " + info.registrant_country : "") : ""),
      fact("Name servers", info.nameservers), fact("Record source", info.registration_source),
      fact("IP address", dns.a), fact("Hosted by", host.network ? host.network + (host.country ? " (" + host.country + ")" : "") : ""),
      fact("Certificate", cert.issuer ? cert.issuer + ", valid to " + cert.valid_to + (cert.trusted === false ? " (NOT TRUSTED)" : "") : ""),
      fact("First seen online", info.first_archived), fact("Server / software", [info.server, info.powered_by, ...(site.tech || [])].filter(Boolean)),
      fact("Page title", site.title), fact("Emails on site", site.emails), fact("Phones on site", site.phones),
      fact("Business / TIN numbers", site.registration_numbers), fact("Places mentioned", site.places),
      info.registration_error && !info.registrar ? fact("Registration note", info.registration_error) : null,
      info.site_error ? fact("Website", info.site_error) : null,
    ].filter(Boolean).flat();
    const kids = [h("dl", { class: "facts" }, items)];
    if (socials.length) kids.push(h("div", {}, h("div", { class: "sub-h", text: "Social accounts on the site" }),
      socials.map(([name, url]) => h("div", {}, h("span", { class: "muted", text: name + "  " }), extLink(url)))));
    return kids;
  }

  function flagChips(flags) {
    return (flags || []).length ? h("div", {}, flags.map((f) => h("span", { class: "flag", text: f }))) : null;
  }

  /* ---------- business profile (investigation result and website list) ---------- */
  function signalList(title, signals, cls) {
    if (!(signals || []).length) return null;
    return h("div", {}, h("div", { class: "sub-h", text: title }),
      signals.map((s) => h("div", { class: "signal " + cls }, "• " + s.signal, s.page ? [" ", extLink(s.page, "source")] : null)));
  }

  function businessBody(biz) {
    if (biz.error) return [h("p", { class: "muted", text: biz.error })];
    const res = biz.residency || {};
    const names = (biz.legal_names || []).map((n) => n.name);
    const people = biz.people || [];
    const kinds = Object.entries(biz.kinds || {}).map(([k, n]) => n + " " + k);
    const kids = [
      h("div", { class: "resid" },
        h("span", { class: "badge resid-" + (/^Resident|^Likely resident/.test(res.verdict || "") ? "res" : /^Non|^Possibly/.test(res.verdict || "") ? "non" : "unk"), text: res.verdict || "Unclear" }),
        h("span", { class: "muted", text: (res.confidence || "") + " confidence · " + (res.note || "") })),
      h("div", { class: "resid-cols" },
        signalList("Points to resident in Ghana", res.resident_signals, "sig-res"),
        signalList("Points to non-resident", res.non_resident_signals, "sig-non"),
        signalList("Aimed at Ghanaian customers", res.ghana_targeting, "sig-tgt")),
      h("div", { class: "sub-h", text: "The business" }),
      h("dl", { class: "facts" }, [
        fact("Trading name", biz.trading_name), fact("Legal or company names", names), fact("Registered in", (biz.registered_in || []).map((r) => r.where)),
        fact("Business model", (biz.business_model || []).map((m) => m.model + " (" + m.signals.join(", ") + ")")),
        fact("Currencies shown", Object.entries(biz.currencies || {}).map(([c, n]) => c + " ×" + n)),
        fact("Registration / TIN numbers", biz.registration_numbers), fact("Phones", biz.phones),
        fact("Phone countries", Object.entries(biz.phone_countries || {}).map(([c, n]) => c + " ×" + n)),
        fact("Emails", biz.email || biz.emails), fact("Technology", biz.technology),
      ].filter(Boolean).flat()),
    ];
    if ((biz.socials && Object.keys(biz.socials).length)) kids.push(h("div", {}, h("div", { class: "sub-h", text: "Online presence" }),
      Object.entries(biz.socials).map(([k, v]) => h("div", {}, h("span", { class: "muted", text: k + "  " }), extLink(v)))));
    kids.push(h("div", {}, h("div", { class: "sub-h", text: "Owner, directors and managers" }),
      people.length ? people.map((p) => h("div", { class: "quote" }, h("b", { text: p.name }), " — " + p.role + "  ",
        p.quote ? ["“…" + p.quote + "…” "] : null, p.page ? extLink(p.page, "source") : null))
        : h("p", { class: "muted", text: "No owner or director was named on the pages read. The Registrar General search is the next place to look." })));
    kids.push(h("div", {}, h("div", { class: "sub-h", text: "Locations" }),
      (biz.locations || []).length ? biz.locations.map((l) => h("div", { class: "quote" }, l.text, " ", h("span", { class: "muted", text: (l.country || "country unknown") + (l.gps ? " · " + l.gps : "") + "  " }),
        l.page ? extLink(l.page, "source") : null))
        : h("p", { class: "muted", text: "No address was found." }),
      (biz.map_links || []).map((m) => h("div", {}, extLink(m, "Map link")))));
    if ((biz.shipping || []).length) kids.push(h("div", {}, h("div", { class: "sub-h", text: "Delivery and shipping" }),
      biz.shipping.map((s) => h("div", { class: "quote" }, "“" + s.quote + "” ", extLink(s.page, "source")))));
    const net = biz.network;
    if (net && net.error) kids.push(h("p", { class: "muted", text: net.error }));
    else if (net) {
      const hitRow = (x, extra) => h("div", { class: "quote" }, extLink(x.url, x.title || x.url), " ", h("span", { class: "muted mono", text: x.kind || x.site_kind || "" }),
        extra || null, x.snippet ? h("div", { class: "muted", text: x.snippet }) : null);
      kids.push(h("div", {}, h("div", { class: "sub-h", text: "Public social pages" }),
        (net.social || []).length ? net.social.map((s) => h("div", { class: "quote" }, h("b", { text: s.platform + "  " }), extLink(s.url),
          s.counts && s.counts.length ? h("span", { class: "muted", text: "  " + s.counts.join(" · ") }) : null,
          s.description ? h("div", { class: "muted", text: s.description }) : (s.needs_login ? h("div", { class: "muted", text: "Needs a login to read: only the link is recorded." }) : null)))
          : h("p", { class: "muted", text: "The site links to no social pages." })));
      (net.people || []).forEach((p) => kids.push(h("div", {}, h("div", { class: "sub-h", text: "In public pages: " + p.name + (p.role ? " (" + p.role + ")" : "") }),
        p.hits.length ? p.hits.map((x) => hitRow(x, h("span", { class: "ai-tag mono", text: x.linked ? "MENTIONS THE BUSINESS" : "SAME NAME ONLY" }))) : h("p", { class: "muted", text: "Nothing public was found." }),
        h("p", { class: "muted", text: p.note }))));
      const rel = net.related || { sites: [], hits: [] };
      kids.push(h("div", {}, h("div", { class: "sub-h", text: "Other sites sharing its phone, email or registration number" }),
        rel.hits.length ? rel.hits.map((x) => hitRow(x, h("span", { class: "muted", text: "  shares " + x.kind + " " + x.identifier }))) : h("p", { class: "muted", text: "No other page was found carrying the same contact details." })));
      if ((net.trackers || []).length) kids.push(h("div", {}, h("div", { class: "sub-h", text: "Tracking codes on the site" }),
        net.trackers.map((t) => h("div", { class: "quote" }, t.kind + ": ", h("span", { class: "mono", text: t.value }))),
        h("p", { class: "muted", text: "The same code on another site usually means the same owner. A reverse-ID tool can list those sites." })));
      const m = net.mentions || { hits: [] };
      kids.push(h("div", {}, h("div", { class: "sub-h", text: "Public reviews, complaints and news" }),
        m.hits.length ? m.hits.map((x) => hitRow(x, h("span", { class: "ai-tag mono", text: x.tag.toUpperCase() }))) : h("p", { class: "muted", text: "None found." }),
        m.note ? h("p", { class: "muted", text: m.note }) : null));
      const hist = net.history || {};
      if ((hist.snapshots || []).length || hist.error) kids.push(h("div", {}, h("div", { class: "sub-h", text: "Earlier versions of the site" }),
        (hist.snapshots || []).map((s) => h("div", {}, h("span", { class: "muted", text: s.date + "  " + s.path + "  " }), extLink(s.url, "open copy"))),
        (hist.former_phones || []).length ? h("p", {}, "Phones on old copies but not now: ", h("span", { class: "mono", text: hist.former_phones.join(", ") })) : null,
        (hist.former_emails || []).length ? h("p", {}, "Emails on old copies but not now: ", h("span", { class: "mono", text: hist.former_emails.join(", ") })) : null,
        (hist.former_people || []).length ? h("p", {}, "People named on old copies but not now: " + hist.former_people.map((p) => p.name + (p.role ? " (" + p.role + ")" : "")).join(", ")) : null,
        hist.error ? h("p", { class: "muted", text: hist.error }) : null));
      const sub = net.subdomains || {};
      if ((sub.names || []).length) kids.push(h("div", {}, h("div", { class: "sub-h", text: "Subdomains in public certificate records" + (sub.first_certificate ? " (first certificate " + sub.first_certificate + ")" : "") }),
        h("p", { class: "mono", text: sub.names.join("  ") })));
    }
    const reg = biz.registry;
    if (reg) {
      const rows = (reg.matches || []).slice(0, 6);
      kids.push(h("div", {}, h("div", { class: "sub-h", text: "Registrar General's register" }),
        reg.best ? h("p", { class: "signal sig-res", text: "Close match: " + reg.best.name + (reg.best.registration_number ? " (No. " + reg.best.registration_number + ")" : "") + (reg.best.status ? ", " + reg.best.status : "") })
          : h("p", { class: "muted", text: reg.needs_person ? "The register showed a security check. Search it by hand with the button below."
            : (reg.error ? reg.error + " " : "") + "No close match was found. This does not prove the business is unregistered: check the register by hand." }),
        rows.map((m) => h("div", { class: "quote" }, h("b", { text: m.name }), "  ", [m.registration_number, m.type, m.status, m.registered_on].filter(Boolean).join(" · "),
          m.address ? h("div", { class: "muted", text: m.address }) : null,
          (m.directors || []).length ? h("div", { class: "muted", text: "Directors: " + m.directors.map((d) => d.name + (d.role ? " (" + d.role + ")" : "")).join(", ") }) : null,
          h("span", { class: "muted mono", text: " match " + Math.round(m.similarity * 100) + "%" }))),
        (reg.web_hits || []).map((w) => h("div", {}, extLink(w.url, w.title || w.url))),
        reg.search_url ? h("div", { class: "row-actions" }, h("button", { class: "btn btn-sm btn-ghost", type: "button", onclick: () => api().open_link(reg.search_url) }, "Open the Registrar General search")) : null));
    }
    if (biz.domain_info) kids.push(h("div", {}, h("div", { class: "sub-h", text: "Domain, hosting and certificate" }), siteFacts(biz.domain_info)));
    kids.push(h("p", { class: "muted", text: "Site crawl: " + (biz.pages_read || 0) + " pages read (" + kinds.join(", ") + ")" + ((biz.crawl || {}).skipped ? "; " + biz.crawl.skipped + " could not be read" : "") + "." }));
    return kids;
  }

  function businessCard(biz) {
    return h("div", { class: "card ai-card biz-card" }, h("h3", {}, "Business profile", h("span", { class: "ai-tag mono", text: "GRA E-COMMERCE" })), businessBody(biz));
  }

  /* ---------- website list ---------- */
  function bulkRow(row) {
    const info = row.info || {};
    const pay = row.payments;
    return h("details", { class: "site-row" },
      h("summary", {},
        h("div", {}, h("strong", { text: info.domain || row.domain || row.name }), row.name ? h("div", { class: "muted", text: row.name }) : null,
          row.resolution ? h("div", { class: "muted", text: (row.resolution.needs_check ? "Website guessed from search: please check" : "Website found by search") + (row.reused ? "" : "") }) : null),
        h("span", { class: "hide-sm", text: info.registrar || (info.registration_error ? "No record published" : "—") }),
        h("span", { class: "hide-sm mono", text: info.registered || "—" }),
        h("span", { class: "hide-sm", text: row.business && row.business.residency ? row.business.residency.verdict : (info.hosting && info.hosting.country ? info.hosting.country : "—") }),
        pay && pay.review ? h("span", { class: "ai-tag mono", text: pay.review.priority.toUpperCase() }) : null,
        h("span", { class: "muted", text: (info.flags || []).length ? (info.flags.length + (info.flags.length === 1 ? " flag" : " flags")) : "no flags" }),
        h("span", { class: "chev", text: "›" })),
      h("div", { class: "site-body" }, flagChips(info.flags), siteFacts(info),
        pay ? h("div", {}, h("div", { class: "sub-h", text: "Payment check" }),
          h("dl", { class: "facts" }, [fact("Channel", pay.channel), fact("Methods", pay.methods), fact("Providers", pay.providers), fact("How sure", pay.certainty), pay.checkout_options && pay.checkout_options.length ? fact("Listed on checkout", pay.checkout_options) : null, fact("Platform", pay.platform)].filter(Boolean).flat())) : null,
        pay && pay.review ? h("div", {}, h("div", { class: "sub-h", text: "Review priority: " + pay.review.priority }), pay.review.reasons.map((x) => h("div", { class: "muted", text: "• " + x }))) : null,
        row.payments_error ? h("p", { class: "muted", text: "Payment check: " + row.payments_error }) : null,
        row.business ? h("div", {}, h("div", { class: "sub-h", text: "Business profile" }), businessBody(row.business)) : null,
        row.business_error ? h("p", { class: "muted", text: "Business profile: " + row.business_error }) : null));
  }

  function exportButtons(id) {
    return h("div", {},
      h("button", { class: "btn btn-sm", type: "button", onclick: (e) => doExport(id, "xlsx", e.currentTarget) }, "Export Excel"),
      h("button", { class: "btn btn-sm btn-ghost", type: "button", onclick: (e) => doExport(id, "csv", e.currentTarget) }, "Export CSV"));
  }

  async function doExport(id, fmt, button) {
    const out = await withBusy(button, "Saving…", () => api().export_batch(id, fmt));
    if (out.ok) toast("Saved: " + out.path);
    else if (!out.cancelled) toast(out.error || "Could not save.");
  }

  /* ---------- the Crawler's own list mode (payment methods only) ---------- */
  const CB = ["#st-cbulk", "#st-cbulk-run", "#st-cbulk-result"];
  const SCAN = ["#st-idle", "#st-searching", "#st-candidates", "#st-running", "#st-loading", "#st-result"];
  const showScan = (name) => [...SCAN, ...CB].forEach((id) => { $(id).hidden = id !== name; });
  let cbPicked = null;

  function chip(text, cls) { return h("span", { class: "ai-tag mono" + (cls ? " " + cls : ""), text: String(text).toUpperCase() }); }

  function payRow(row) {
    const pay = row.payments || {};
    const review = pay.review || {};
    const registry = pay.registry || {};
    const title = row.domain || row.name;
    return h("details", { class: "site-row" },
      h("summary", {},
        h("div", {}, h("strong", { text: title }), row.name && row.name !== title ? h("div", { class: "muted", text: row.name }) : null,
          row.resolution ? h("div", { class: "muted", text: row.resolution.needs_check ? "Website guessed from search: please check" : "Website found by search" }) : null,
          row.reused_from ? h("div", { class: "muted", text: "Reused from the check on " + row.reused_from }) : null),
        h("span", { class: "hide-sm", text: row.unresolved ? "Website not found" : (pay.channel || pay.status || "—") }),
        h("span", { class: "hide-sm muted", text: (pay.methods || []).slice(0, 3).join(", ") || "no method found" }),
        review.priority ? chip(review.priority) : h("span", {}),
        h("span", { class: "chev", text: "›" })),
      h("div", { class: "site-body" },
        row.unresolved ? h("p", { class: "muted", text: "No website was found for this name. Check it by hand." }) : null,
        pay.channel ? h("dl", { class: "facts" }, [fact("Channel", pay.channel), fact("How sure", pay.certainty), fact("Methods", (pay.methods || []).map((m) => m + (pay.method_certainty && pay.method_certainty[m] ? " (" + pay.method_certainty[m].toLowerCase() + ")" : ""))),
          fact("Providers", pay.providers), fact("Listed on checkout", pay.checkout_options), fact("Platform", pay.platform),
          fact("Registrar General", registry.name ? registry.name + (registry.type ? " (" + registry.type + ")" : "") : (registry.error ? "not searched" : (pay.registry ? "no close name match" : ""))),
          fact("Social pages", (pay.social || []).map((s) => s.platform + " " + (s.match || ""))), fact("Linked sites", pay.related), fact("Changed since last run", pay.changed)].filter(Boolean).flat()) : null,
        pay.certainty_reasons && pay.certainty_reasons.length ? h("div", { class: "muted", text: "Why: " + pay.certainty_reasons.join("; ") }) : null,
        pay.next ? h("div", { class: "muted", text: "Next step: " + pay.next }) : null,
        (review.reasons || []).length ? h("div", {}, h("div", { class: "sub-h", text: "Review priority: " + (review.priority || "") }), review.reasons.map((x) => h("div", { class: "muted", text: "• " + x }))) : null,
        row.payments_error ? h("p", { class: "muted", text: "Payment check: " + row.payments_error }) : null));
  }

  function renderCrawlerList(batch) {
    const rows = batch.rows || [];
    const score = (r) => (((r.payments || {}).review || {}).score || 0);
    $("#st-cbulk-result").replaceChildren(
      h("div", { class: "tool-head" },
        h("div", {}, h("p", { class: "eyebrow mono", text: "CRAWLER · LIST MODE" }),
          h("h2", { text: rows.length + (rows.length === 1 ? " site" : " sites") + " checked for payment methods" }),
          h("p", { class: "muted", text: (batch.report ? [batch.report.unreachable + " not reachable", batch.report.unresolved ? batch.report.unresolved + " names with no website found" : "", batch.report.needs_check ? batch.report.needs_check + " guessed websites to check" : "", batch.report.reused ? batch.report.reused + " reused from an interrupted run" : "", batch.report.errors ? batch.report.errors + " with errors" : ""].filter(Boolean).join(" · ") : "") + (batch.stopped ? " · stopped early" : "") })),
        exportButtons(batch.id)),
      batch.report && batch.report.overview && batch.report.overview.checked ? overviewCard(batch.report.overview) : null,
      (batch.changed || []).length ? h("div", { class: "card" }, h("h3", { text: "Changed since the last run of this list" }), batch.changed.map((c) => h("div", {}, h("b", { text: c.domain }), h("div", { class: "muted", text: c.changes.join(" · ") })))) : null,
      (batch.links || []).length ? h("div", { class: "card" }, h("h3", { text: "Sites that appear to share an operator" }),
        batch.links.map((g) => h("div", {}, h("b", { text: g.sites.join(" · ") }), h("div", { class: "muted mono", text: g.shared.map((s) => s.kind + ": " + s.value).join(", ") })))) : null,
      h("div", { class: "card hist" }, rows.slice().sort((a, b) => score(b) - score(a)).map(payRow)),
      h("div", { class: "row-actions" }, h("button", { class: "btn btn-ghost", type: "button", onclick: () => { showScan("#st-cbulk"); loadCrawlerLists(); } }, "Back")));
    showScan("#st-cbulk-result");
  }

  async function loadCrawlerLists() {
    const box = $("#cb-recent");
    const list = await api().batches("payments");
    box.replaceChildren();
    if (!list.length) { box.append(h("p", { class: "muted", text: "Nothing yet." })); return; }
    box.append(h("div", { class: "card hist" }, list.map((b) => h("div", { class: "hist-row" },
      h("div", {}, h("div", { class: "hist-name", text: b.title }), h("div", { class: "hist-site mono", text: b.count + " sites" })),
      h("span", {}), h("span", {}), h("span", { class: "hist-date", text: formatDate(b.created) }),
      h("div", { class: "hist-actions" },
        h("button", { class: "btn btn-sm", type: "button", onclick: async () => { const batch = await api().get_batch(b.id); if (batch) renderCrawlerList(batch); else toast("That list is no longer available."); } }, "Open"),
        h("button", { class: "btn btn-sm btn-ghost btn-danger", type: "button", onclick: async () => { if (!confirm("Delete this saved list?")) return; await api().delete_batch(b.id); loadCrawlerLists(); } }, "Delete"))))));
  }

  function wireCrawlerList() {
    $("#scan-bulk").addEventListener("click", () => { showScan("#st-cbulk"); loadCrawlerLists(); });
    $("#cb-back").addEventListener("click", () => showScan("#st-idle"));
    $("#cb-pick").addEventListener("click", async (e) => {
      const out = await withBusy(e.currentTarget, "Reading…", () => api().pick_sites_file("crawler"));
      if (!out.ok) { if (!out.cancelled) toast(out.error || "Could not read that file."); return; }
      cbPicked = out;
      $("#cb-file").textContent = out.file;
      const box = $("#cb-preview");
      box.hidden = false;
      box.replaceChildren(h("div", {}, h("b", { text: out.count + " websites" + (out.names ? " and " + out.names + " company names" : "") }), " found in " + out.rows_read + " rows. First few: " +
        out.preview.map((p) => p.domain).concat(out.name_preview || []).slice(0, 8).join(", ") + "…"),
        out.names ? h("div", { class: "muted", text: "Company names with no website are searched for first. Matches it is not sure of are marked 'check'." }) : null);
      $("#cb-go").disabled = false;
    });
    $("#cb-go").addEventListener("click", async () => {
      const out = await api().crawler_bulk_start({ title: cbPicked ? cbPicked.file : "Payment list", reuse_recent: $("#cb-reuse").checked });
      if (!out.ok) { toast(out.error); return; }
      $("#cb-title").textContent = (cbPicked.count + (cbPicked.names || 0)) + " sites";
      $("#cb-live").replaceChildren();
      $("#cb-bar").style.transform = "scaleX(0.02)";
      $("#cb-note").textContent = "Starting…";
      showScan("#st-cbulk-run");
    });
    $("#cb-stop").addEventListener("click", (e) => { setBusy(e.currentTarget, true, "Stopping…"); api().stop(); setTimeout(() => setBusy(e.currentTarget, false), 4000); });
    $("#cb-pause").addEventListener("click", (e) => {
      const paused = e.currentTarget.dataset.paused === "1";
      (paused ? api().resume() : api().pause());
      e.currentTarget.dataset.paused = paused ? "0" : "1";
      e.currentTarget.textContent = paused ? "Pause" : "Resume";
    });
  }
  window.TS.onCrawlBulk = (event) => {
    progressTo("#cb", event);
    if (event.row && event.row.payments) addLive("#cb-live", (event.row.payments.channel || "") + " · " + (event.row.payments.methods || []).slice(0, 3).join(", "), event.row.domain);
    else if (event.message) addLive("#cb-live", event.message, event.phase || "");
  };
  window.TS.onCrawlBulkDone = async (info) => {
    const batch = await api().get_batch(info.id);
    renderCrawlerList(batch);
    toast(info.stopped ? "Stopped. What was done is saved." : "Done. " + info.count + " sites checked.");
  };
  window.TS.onCrawlBulkError = (info) => { toast("Something went wrong: " + info.message); showScan("#st-cbulk"); };

  function overviewCard(o) {
    const line = (label, obj) => Object.keys(obj || {}).length ? h("div", {}, h("b", { text: label + ": " }), Object.entries(obj).map(([k, v]) => k + " " + v).join(" · ")) : null;
    const pairs = (label, list) => (list || []).length ? h("div", {}, h("b", { text: label + ": " }), list.map(([k, v]) => k + " (" + v + ")").join(", ")) : null;
    return h("div", { class: "card" }, h("h3", { text: "Overview of this list" }), line("Channel", o.channels), line("How sure", o.certainty), line("Review priority", o.priority),
      pairs("Most common methods", o.methods), pairs("Most common providers", o.providers), pairs("Shop platforms", o.platforms));
  }

  function renderBulkResult(batch) {
    const root = $("#bulk-result");
    const rows = batch.rows || [];
    const flagged = rows.filter((r) => (r.info.flags || []).length).length;
    root.replaceChildren(
      h("div", { class: "tool-head" },
        h("div", {}, h("p", { class: "eyebrow mono", text: "WEBSITE LIST" }),
          h("h2", { text: rows.length + (rows.length === 1 ? " website" : " websites") }),
          h("p", { class: "muted", text: flagged + " with at least one flag" + (batch.stopped ? " · stopped early" : "") }),
          batch.report ? h("p", { class: "muted", text: [batch.report.unreachable + " not reachable", batch.report.unresolved ? batch.report.unresolved + " websites not found" : "", batch.report.needs_check ? batch.report.needs_check + " guessed websites to check" : "",
            batch.report.reused ? batch.report.reused + " reused from the interrupted run" : "", batch.report.errors ? batch.report.errors + " with errors" : ""].filter(Boolean).join(" · ") }) : null),
        exportButtons(batch.id)),
      (batch.changed || []).length ? h("div", { class: "card" }, h("h3", { text: "Changed since the last run of this list" }),
        batch.changed.map((c) => h("div", {}, h("b", { text: c.domain }), h("div", { class: "muted", text: c.changes.join(" · ") })))) : null,
      batch.report && batch.report.overview && batch.report.overview.checked ? overviewCard(batch.report.overview) : null,
      (batch.links || []).length ? h("div", { class: "card" }, h("h3", { text: "Sites that appear to share an operator" }),
        batch.links.map((g) => h("div", {}, h("b", { text: g.sites.join(" · ") }), h("div", { class: "muted mono", text: g.shared.map((s) => s.kind + ": " + s.value).join(", ") })))) : null,
      h("div", { class: "card hist" }, rows.slice().sort((a, b) => (((b.payments || {}).review || {}).score || 0) - (((a.payments || {}).review || {}).score || 0)).map(bulkRow)),
      h("div", { class: "row-actions" }, h("button", { class: "btn btn-ghost", type: "button", onclick: () => { show$(BULK, "#bulk-idle"); loadRecent("bulk"); } }, "Back")));
    show$(BULK, "#bulk-result");
  }

  /* ---------- TikTok ---------- */
  function ttRow(row) {
    return h("div", { class: "acct" },
      h("div", { class: "acct-top" }, h("strong", { text: row.name || "@" + row.handle }), extLink(row.url, "@" + row.handle),
        h("span", { class: "meter " + row.confidence }, h("i", {}, h("b"), h("b"), h("b")), row.confidence),
        h("span", { class: "muted", text: (row.followers || 0).toLocaleString() + " followers" })),
      row.bio ? h("div", { class: "acct-bio", text: row.bio }) : null,
      h("dl", { class: "facts" }, [fact("Phones", row.phones), fact("Emails", row.emails), fact("WhatsApp", (row.whatsapp || []).map((n) => "+" + n)),
        row.link ? [h("dt", { text: "Link in bio" }), h("dd", {}, extLink(row.link))] : null,
        fact("Ghana evidence", row.ghana_signals), fact("Business evidence", row.business_signals), fact("Found by", row.queries),
        row.payment ? fact("Payment mode (from the account)", row.payment.channel) : null,
        row.payment ? fact("Payment named", row.payment.methods) : null,
        row.payment ? fact("How it takes orders", (row.payment.cues || []).map((c) => c.what)) : null,
        row.payment && (row.payment.payment_links || []).length ? [h("dt", { text: "Payment links" }), h("dd", {}, row.payment.payment_links.map((l) => [extLink(l.url, l.text || l.url), " "]))] : null,
        fact("Phone networks", Object.entries(row.phone_networks || {}).map(([n, v]) => n + " " + v.join(", "))),
        row.hub && (row.hub.links || []).length ? [h("dt", { text: "Link-in-bio page" }), h("dd", {}, row.hub.links.slice(0, 8).map((l) => [h("span", { class: "muted", text: l.kind + " " }), extLink(l.url, l.text || l.url), h("br")]))] : null].filter(Boolean).flat()),
      (row.videos || []).length ? h("div", {}, h("span", { class: "muted", text: "Videos: " }), row.videos.slice(0, 3).map((v, i) => [extLink(v.url, "video " + (i + 1)), " "])) : null,
      (row.profiles || []).length ? h("div", {}, h("div", { class: "sub-h", text: "Linked pages (Instagram, Facebook and others)" }), row.profiles.map(profileBlock)) : null,
      row.site ? h("div", {}, h("div", { class: "sub-h", text: "Website in bio" }), flagChips(row.site.flags), siteFacts(row.site)) : null
    );
  }

  function profileBlock(p) {
    const counts = Object.entries(p.counts || {}).map(([k, v]) => v.toLocaleString() + " " + k);
    return h("div", { class: "quote" },
      h("b", { text: p.platform + (p.name ? " · " + p.name : "") }), " ", extLink(p.url, p.handle || p.url),
      h("span", { class: "ai-tag mono", text: (p.match || "").toUpperCase() ? "MATCH: " + p.match.toUpperCase() : p.status.toUpperCase() }),
      h("div", { class: "muted" }, [counts.join(" · "), p.status !== "ok" ? "read: " + p.status + (p.via ? " (" + p.via + ")" : "") : "", p.category, p.location].filter(Boolean).join(" · ")),
      p.bio ? h("div", { class: "muted", text: p.bio }) : null,
      (p.match_reasons || []).length ? h("div", { class: "muted", text: "Why it is the same business: " + p.match_reasons.join(", ") }) : null,
      p.payment && p.payment.methods.length ? h("div", { class: "muted", text: "Payment named: " + p.payment.methods.join(", ") }) : null,
      p.website ? h("div", {}, h("span", { class: "muted", text: "Website: " }), extLink(p.website)) : null);
  }

  function renderTiktokResult(batch) {
    const root = $("#tt-result");
    const rows = batch.rows || [];
    root.replaceChildren(...[
      h("div", { class: "tool-head" },
        h("div", {}, h("p", { class: "eyebrow mono", text: "TIKTOK" }),
          h("h2", { text: rows.length + (rows.length === 1 ? " Ghanaian business account" : " Ghanaian business accounts") }),
          h("p", { class: "muted", text: "Searched " + (batch.queries || []).length + " phrases" + (batch.stopped ? " · stopped early" : "") })),
        rows.length ? exportButtons(batch.id) : null),
      (batch.notes || []).length ? h("div", { class: "card tool-card" }, batch.notes.slice(0, 8).map((n) => h("p", { class: "muted", text: n }))) : null,
      rows.length ? h("div", { class: "card hist" }, rows.map(ttRow)) : null,
      h("div", { class: "row-actions" }, h("button", { class: "btn btn-ghost", type: "button", onclick: () => { show$(TT, "#tt-idle"); loadRecent("tiktok"); } }, "Back"))].filter(Boolean));
    show$(TT, "#tt-result");
  }

  /* ---------- recent lists ---------- */
  async function loadRecent(kind) {
    const box = kind === "bulk" ? $("#bulk-recent") : $("#tt-recent");
    const list = await api().batches(kind);
    box.replaceChildren();
    if (!list.length) { box.append(h("p", { class: "muted", text: "Nothing yet." })); return; }
    box.append(h("div", { class: "card hist" }, list.map((b) => h("div", { class: "hist-row" },
      h("div", {}, h("div", { class: "hist-name", text: b.title }), h("div", { class: "hist-site mono", text: b.count + (kind === "bulk" ? " websites" : " accounts") })),
      h("span", {}), h("span", {}), h("span", { class: "hist-date", text: formatDate(b.created) }),
      h("div", { class: "hist-actions" },
        h("button", { class: "btn btn-sm", type: "button", onclick: async () => {
          const batch = await api().get_batch(b.id);
          if (!batch) { toast("That list is no longer available."); return; }
          kind === "bulk" ? renderBulkResult(batch) : renderTiktokResult(batch);
        } }, "Open"),
        h("button", { class: "btn btn-sm btn-ghost btn-danger", type: "button", onclick: async () => {
          if (!confirm("Delete this saved list?")) return;
          await api().delete_batch(b.id); loadRecent(kind);
        } }, "Delete"))))));
  }

  /* ---------- wiring ---------- */
  function addLive(box, row, label) {
    const el = $(box);
    el.prepend(h("div", { class: "live-row" }, h("span", { class: "mono", text: label }), h("span", { class: "muted", text: row })));
    while (el.children.length > 60) el.lastChild.remove();
  }

  function progressTo(prefix, event) {
    if (event.percent != null) $(prefix + "-bar").style.transform = "scaleX(" + Math.max(0.02, event.percent / 100) + ")";
    $(prefix + "-note").textContent = event.message || "";
  }

  window.TS.onBulk = (event) => {
    progressTo("#bulk", event);
    if (event.phase === "facts" && event.row) {
      const info = event.row.info;
      addLive("#bulk-live", (info.registrar || "no registrar record") + (info.registered ? " · " + info.registered : ""), info.domain || event.row.domain);
    }
  };
  window.TS.onBulkDone = async (info) => {
    const batch = await api().get_batch(info.id);
    renderBulkResult(batch);
    toast(info.stopped ? "Stopped. What was done is saved." : "Done. " + info.count + " websites checked.");
  };
  window.TS.onBulkError = (info) => { toast("Something went wrong: " + info.message); show$(BULK, "#bulk-idle"); };
  window.TS.onTiktok = (event) => {
    if (event.login !== undefined) $("#tt-login").hidden = !event.login;
    if (event.message) progressTo("#tt", event);
    if (event.row) addLive("#tt-live", event.row.confidence + " · " + (event.row.name || ""), "@" + event.row.handle);
  };
  window.TS.onTiktokDone = async (info) => {
    $("#tt-login").hidden = true;
    const batch = await api().get_batch(info.id);
    renderTiktokResult(batch);
    toast(info.stopped ? "Stopped. What was found is saved." : "Done. " + info.count + " accounts kept.");
  };
  window.TS.onTiktokError = (info) => { toast("Something went wrong: " + info.message); show$(TT, "#tt-idle"); };

  let picked = null;
  function wire() {
    wireCrawlerList();
    $("#bulk-pick").addEventListener("click", async (e) => {
      const out = await withBusy(e.currentTarget, "Reading…", () => api().pick_sites_file());
      if (!out.ok) { if (!out.cancelled) toast(out.error || "Could not read that file."); return; }
      picked = out;
      $("#bulk-file").textContent = out.file;
      const box = $("#bulk-preview");
      box.hidden = false;
      box.replaceChildren(h("div", {}, h("b", { text: out.count + " websites" + (out.names ? " and " + out.names + " company names" : "") }), " found in " + out.rows_read + " rows" + (out.skipped ? " (" + out.skipped + " rows had no website)" : "") + ". First few: " +
        out.preview.map((p) => p.domain).join(", ") + (out.count > out.preview.length ? "…" : "")),
        out.names ? h("div", { class: "muted", text: out.names + " company names have no website in the file; TillScout will find each one's website first (" + out.name_preview.join(", ") + (out.names > out.name_preview.length ? "…" : "") + "). Matches it is not sure of are marked 'check'." }) : null);
      $("#bulk-go").disabled = false;
    });
    $("#bulk-go").addEventListener("click", async () => {
      const out = await api().bulk_start({ reuse_recent: $("#bulk-reuse").checked, payments: $("#bulk-payments").checked, title: picked ? picked.file : "Website list" });
      if (!out.ok) { toast(out.error); return; }
      $("#bulk-title").textContent = (picked.count + (picked.names || 0)) + " websites";
      $("#bulk-live").replaceChildren();
      $("#bulk-bar").style.transform = "scaleX(0.02)";
      $("#bulk-note").textContent = "Starting…";
      show$(BULK, "#bulk-running");
    });
    $("#bulk-stop").addEventListener("click", (e) => { setBusy(e.currentTarget, true, "Stopping…"); api().stop(); setTimeout(() => setBusy(e.currentTarget, false), 4000); });
    $("#tt-go").addEventListener("click", async () => {
      const out = await api().tiktok_start({ queries: $("#tt-queries").value, max_profiles: Number($("#tt-max").value), breadth: $("#tt-breadth").value, pace: $("#tt-pace").value, resume: $("#tt-resume").checked && !$("#tt-resume-wrap").hidden, skip_known: $("#tt-skipknown").checked, social_browser: $("#tt-social").checked, scrolls: Number($("#tt-scrolls").value), show_window: $("#tt-show").checked });
      if (!out.ok) { toast(out.error); return; }
      $("#tt-live").replaceChildren();
      $("#tt-bar").style.transform = "scaleX(0.02)";
      $("#tt-note").textContent = "Opening TikTok…";
      show$(TT, "#tt-running");
    });
    api().tiktok_checkpoint().then((c) => {
      if (!c) return;
      $("#tt-resume-wrap").hidden = false;
      $("#tt-resume-text").textContent = "Continue the last unfinished run (" + c.done + " of " + c.queries + " searches done, " + c.kept + " accounts kept)";
    }).catch(() => {});
    $("#tt-login").addEventListener("click", (e) => { e.currentTarget.hidden = true; api().tiktok_continue(); });
    $("#tt-stop").addEventListener("click", (e) => { setBusy(e.currentTarget, true, "Stopping…"); api().stop(); setTimeout(() => setBusy(e.currentTarget, false), 4000); });
  }

  async function show(name) {
    if (name === "bulk") loadRecent("bulk");
    if (name === "tiktok") {
      if (!$("#tt-queries").value) $("#tt-queries").value = (await api().tiktok_default_queries()).join("\n");
      loadRecent("tiktok");
    }
  }

  if (window.pywebview && window.pywebview.api) wire();
  else window.addEventListener("pywebviewready", wire);
  return { show, businessCard };
})();
