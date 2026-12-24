"use strict";

/* E-commerce crawling: sellers found on marketplaces, ranked by where to look first. Everything from the web goes in through h() / textContent only. */
window.Market = (() => {
  const ST = ["#mk-idle", "#mk-running", "#mk-result"];
  const stage = (name) => ST.forEach((id) => { $(id).hidden = id !== name; });
  const ext = (url, label) => h("button", { class: "linkish mono", type: "button", title: url, onclick: () => api().open_link(url) }, label || url);
  let platforms = [], current = null;

  function fact(label, value) {
    if (value == null || value === "" || (Array.isArray(value) && !value.length)) return null;
    return [h("dt", { text: label }), h("dd", {}, Array.isArray(value) ? value.join(", ") : String(value))];
  }

  function registerText(reg) {
    if (!reg || !reg.checked) return "Not checked";
    if (reg.error) return "Not searched: " + reg.error;
    return reg.found ? "Found: " + reg.name + (reg.type ? " (" + reg.type + ")" : "") : "No close match in the register";
  }

  let notes = {};

  function statusBox(r) {
    const saved = notes[r.key] || {};
    const select = h("select", { class: "input input-sm" }, ["New", "To review", "Visited", "Not relevant"].map((s) => h("option", { value: s, text: s, selected: (saved.status || "New") === s })));
    const note = h("input", { class: "input input-sm", placeholder: "Note (kept on this PC)", value: saved.note || "" });
    const save = async () => {
      const out = await api().market_set_status(r.key, select.value, note.value);
      if (out.ok) { notes[r.key] = { status: select.value, note: note.value }; toast("Saved."); } else toast(out.error || "Could not save.");
    };
    select.addEventListener("change", save);
    note.addEventListener("change", save);
    return h("div", { class: "tool-row" }, h("span", { class: "muted", text: "Your status" }), select, note);
  }

  function sellerRow(r) {
    const lead = r.lead || {};
    const tin = r.tax ? [].concat((r.tax.tin || []).map((t) => "TIN " + t), r.tax.registration || [], r.tax.vat || []) : [];
    const body = h("div", { class: "tool-body" },
      h("dl", { class: "facts" }, [
        fact("Register", registerText(r.registry)), fact("Looked up as", r.registry && r.registry.looked_up_as),
        fact("Similar names", r.registry && r.registry.similar), fact("Adverts on the platform", r.listings_total != null ? r.listings_total : r.listings_seen),
        fact("Member", r.member_since), fact("Platform verification", r.verified), fact("Sells in bulk", r.wholesale),
        fact("Phones", r.phones), fact("WhatsApp", r.whatsapp), fact("Emails", r.emails), fact("Published tax or registration", tin),
        fact("Goods", r.goods), fact("Adverts add up to", r.indicative_value ? "about GH₵ " + r.indicative_value.toLocaleString() + " (a size indicator only)" : ""),
        fact("Since the last run", r.change ? (r.change.listings_delta ? "adverts " + r.change.listings_before + " → " + r.change.listings_now : "seen before, " + r.change.since) : ""),
        fact("Also seen in", (r.also_seen || []).map((a) => a.source + ": " + a.what)),
        fact("Found by", r.queries)].filter(Boolean).flat()),
      statusBox(r),
      r.url ? h("div", {}, h("span", { class: "muted", text: "Seller page: " }), ext(r.url)) : null,
      r.website ? h("div", {}, h("span", { class: "muted", text: "Website: " }), ext(r.website)) : null,
      Object.keys(r.socials || {}).length ? h("div", {}, Object.entries(r.socials).map(([k, v]) => [h("span", { class: "muted", text: k + " " }), ext(v), " "]).flat()) : null,
      r.site ? h("div", { class: "quote" }, h("b", { text: "Website payment check: " }), (r.site.channel || "") + (r.site.certainty ? " · " + r.site.certainty : ""), h("div", { class: "muted", text: (r.site.methods || []).join(", ") })) : null,
      (r.samples || []).length ? h("div", {}, h("div", { class: "sub-h", text: "Sample adverts" }), r.samples.map((s) => h("div", {}, ext(s.url, s.title || s.url), s.price ? h("span", { class: "muted", text: "  GH₵ " + s.price.toLocaleString() }) : null))) : null,
      h("div", {}, h("div", { class: "sub-h", text: "Why this priority" }), (lead.reasons || []).map((t) => h("div", { class: "muted", text: t }))),
      h("p", { class: "muted", text: lead.note || "" }));
    return h("details", { class: "site-row", "data-key": r.key, "data-platform": r.platform, "data-priority": lead.priority || "", "data-reg": r.registry && r.registry.checked ? (r.registry.found ? "yes" : "no") : "na", "data-status": (notes[r.key] || {}).status || "New", "data-text": (r.name + " " + (r.phones || []).join(" ")).toLowerCase() },
      h("summary", {},
        h("div", {}, h("strong", { text: r.name }), " ", h("span", { class: "muted", text: r.platform_name }), r.new ? h("span", { class: "flag", text: "new" }) : null,
          (r.also_seen || []).length ? h("span", { class: "flag", text: "also on " + [...new Set(r.also_seen.map((a) => a.source))].join(", ") }) : null,
          r.change && r.change.listings_delta ? h("span", { class: "flag", text: "adverts " + (r.change.listings_delta > 0 ? "+" : "") + r.change.listings_delta }) : null,
          h("div", { class: "muted", text: registerText(r.registry) })),
        h("span", { class: "ai-tag mono", text: (lead.priority || "").toUpperCase() + (lead.score != null ? " " + lead.score : "") })),
      body);
  }

  function applyFilters() {
    const f = { st: $("#mk-f-status").value, p: $("#mk-f-platform").value, pr: $("#mk-f-priority").value, rg: $("#mk-f-reg").value, t: $("#mk-f-text").value.trim().toLowerCase() };
    let shown = 0;
    document.querySelectorAll("#mk-rows details").forEach((d) => {
      const ok = (!f.st || (notes[d.dataset.key] || {}).status === f.st || (f.st === "New" && !notes[d.dataset.key])) && (!f.p || d.dataset.platform === f.p) && (!f.pr || d.dataset.priority === f.pr) && (!f.rg || d.dataset.reg === f.rg) && (!f.t || d.dataset.text.includes(f.t));
      d.hidden = !ok;
      if (ok) shown++;
    });
    $("#mk-shown").textContent = shown + " shown";
  }

  async function render(batch) {
    current = batch;
    try { notes = await api().market_notes(); } catch (e) { notes = {}; }
    const rows = batch.rows || [], rep = batch.report || {};
    const opt = (v, t) => h("option", { value: v, text: t });
    const root = $("#mk-result");
    root.replaceChildren(...[
      h("div", { class: "tool-head" },
        h("div", {}, h("p", { class: "eyebrow mono", text: "E-COMMERCE" }),
          h("h2", { text: rows.length + (rows.length === 1 ? " seller" : " sellers") }),
          h("p", { class: "muted", text: [(rep.high || 0) + " high priority", (rep.medium || 0) + " medium", (rep.not_in_register || 0) + " not found in the register", (rep.in_register || 0) + " found in it",
            rep.skipped_known ? rep.skipped_known + " seen in earlier runs and skipped" : "", rep.cross_listed ? rep.cross_listed + " also found in your TikTok or website lists" : "", rep.changed ? rep.changed + " with a changed number of adverts" : "", batch.stopped ? "stopped early" : ""].filter(Boolean).join(" · ") })),
        rows.length ? h("div", {},
          h("button", { class: "btn btn-sm", type: "button", onclick: (e) => doExport(batch.id, "xlsx", e.currentTarget) }, "Export Excel"),
          h("button", { class: "btn btn-sm btn-ghost", type: "button", onclick: (e) => doExport(batch.id, "csv", e.currentTarget) }, "Export CSV")) : null),
      (batch.notes || []).length ? h("div", { class: "card tool-card" }, batch.notes.slice(0, 8).map((n) => h("p", { class: "muted", text: n }))) : null,
      (batch.links || []).length ? h("div", { class: "card tool-card" }, h("h3", { text: "Sellers that appear to be the same operator" }),
        batch.links.map((g) => h("div", {}, h("b", { text: g.sellers.join(" · ") }), h("div", { class: "muted mono", text: g.shared.map((s) => s.kind + ": " + s.value).join(", ") })))) : null,
      rows.length ? h("div", { class: "card tool-card" },
        h("div", { class: "tool-row" },
          h("select", { id: "mk-f-platform", class: "input input-sm", onchange: applyFilters }, opt("", "All platforms"), Object.keys(rep.by_platform || {}).map((p) => opt(p, p))),
          h("select", { id: "mk-f-priority", class: "input input-sm", onchange: applyFilters }, opt("", "Any priority"), opt("High", "High"), opt("Medium", "Medium"), opt("Low", "Low")),
          h("select", { id: "mk-f-reg", class: "input input-sm", onchange: applyFilters }, opt("", "Register: any"), opt("no", "Not found in the register"), opt("yes", "Found in the register"), opt("na", "Not checked")),
          h("select", { id: "mk-f-status", class: "input input-sm", onchange: applyFilters }, opt("", "Any status"), opt("New", "New"), opt("To review", "To review"), opt("Visited", "Visited"), opt("Not relevant", "Not relevant")),
          h("input", { id: "mk-f-text", class: "input input-sm", placeholder: "Search name or phone", oninput: applyFilters }),
          h("span", { id: "mk-shown", class: "muted mono" }))) : null,
      rows.length ? h("div", { id: "mk-rows", class: "card hist" }, rows.map(sellerRow)) : null,
      h("div", { class: "row-actions" }, h("button", { class: "btn btn-ghost", type: "button", onclick: () => { stage("#mk-idle"); loadRecent(); } }, "Back"))].filter(Boolean));
    stage("#mk-result");
    if (rows.length) applyFilters();
  }

  async function doExport(id, fmt, button) {
    const out = await withBusy(button, "Saving…", () => api().export_batch(id, fmt));
    if (out.ok) toast("Saved: " + out.path);
    else if (!out.cancelled) toast(out.error || "Could not save.");
  }

  async function loadRecent() {
    const box = $("#mk-recent");
    const list = await api().batches("market");
    box.replaceChildren();
    if (!list.length) { box.append(h("p", { class: "muted", text: "Nothing yet." })); return; }
    box.append(h("div", { class: "card hist" }, list.map((b) => h("div", { class: "hist-row" },
      h("div", {}, h("div", { class: "hist-name", text: b.title }), h("div", { class: "hist-site mono", text: b.count + " sellers" })),
      h("span", {}), h("span", {}), h("span", { class: "hist-date", text: formatDate(b.created) }),
      h("div", { class: "hist-actions" },
        h("button", { class: "btn btn-sm", type: "button", onclick: async () => { const batch = await api().get_batch(b.id); if (batch) render(batch); else toast("That list is no longer available."); } }, "Open"),
        h("button", { class: "btn btn-sm btn-ghost btn-danger", type: "button", onclick: async () => { if (!confirm("Delete this saved list?")) return; await api().delete_batch(b.id); loadRecent(); } }, "Delete"))))));
  }

  function progress(event) {
    if (event.login !== undefined) $("#mk-login").hidden = !event.login;
    if (event.percent != null) $("#mk-bar").style.transform = "scaleX(" + Math.max(0.02, event.percent / 100) + ")";
    if (event.message) {
      $("#mk-note").textContent = event.message;
      if (/Opening |read \d+ characters|Could not|did not|refused|check/i.test(event.message)) {  // a running log of what each computer was asked to do
        const live = $("#mk-live");
        live.prepend(h("div", { class: "live-row" }, h("span", { class: "mono", text: "·" }), h("span", { class: "muted", text: event.message })));
        while (live.children.length > 60) live.lastChild.remove();
      }
    }
    if (event.row) {
      const live = $("#mk-live");
      live.prepend(h("div", { class: "live-row" }, h("span", { class: "mono", text: (event.row.lead || {}).priority || "" }), h("span", { class: "muted", text: event.row.name + " · " + event.row.platform_name })));
      while (live.children.length > 60) live.lastChild.remove();
    }
  }

  window.TS.onMarket = progress;
  window.TS.onMarketDone = async (info) => {
    $("#mk-login").hidden = true;
    const batch = await api().get_batch(info.id);
    render(batch);
    toast(info.stopped ? "Stopped. What was found is saved." : "Done. " + info.count + " sellers kept.");
  };
  window.TS.onMarketError = (info) => { toast("Something went wrong: " + info.message); stage("#mk-idle"); };

  let wired = false;
  async function show() {
    if (!wired) {
      wired = true;
      const info = await api().market_info();
      platforms = info.platforms;
      $("#mk-platforms").replaceChildren(...platforms.map((p) => h("label", { class: "check" }, h("input", { type: "checkbox", "data-platform": p.id, checked: true }), h("span", { text: p.name + (p.host ? "  (" + p.host + ")" : "") }))));
      $("#mk-queries").value = info.queries.join("\n");
      $("#mk-config").addEventListener("click", async () => { const out = await api().open_marketplace_config(); if (!out.ok) toast("Edit this file: " + out.path); });
      $("#mk-go").addEventListener("click", async () => {
        const chosen = [...document.querySelectorAll("#mk-platforms input")].filter((i) => i.checked).map((i) => i.dataset.platform);
        const out = await api().market_start({ platforms: chosen, queries: $("#mk-queries").value, breadth: $("#mk-breadth").value, pages: Number($("#mk-pages").value),
          listings: Number($("#mk-listings").value), max_sellers: Number($("#mk-max").value), pace: $("#mk-pace").value, skip_known: $("#mk-skip").checked,
          registry: $("#mk-registry").checked, check_sites: $("#mk-sites").checked, show_window: $("#mk-show").checked, resume: $("#mk-resume").checked && !$("#mk-resume-wrap").hidden });
        if (!out.ok) { toast(out.error); return; }
        $("#mk-live").replaceChildren();
        $("#mk-bar").style.transform = "scaleX(0.02)";
        $("#mk-note").textContent = "Opening the marketplaces…";
        stage("#mk-running");
      });
      $("#mk-login").addEventListener("click", (e) => { e.currentTarget.hidden = true; api().tiktok_continue(); });
      $("#mk-stop").addEventListener("click", (e) => { setBusy(e.currentTarget, true, "Stopping…"); api().stop(); setTimeout(() => setBusy(e.currentTarget, false), 4000); });
      $("#mk-pause").addEventListener("click", (e) => {
        const paused = e.currentTarget.dataset.paused === "1";
        (paused ? api().resume() : api().pause());
        e.currentTarget.dataset.paused = paused ? "0" : "1";
        e.currentTarget.textContent = paused ? "Pause" : "Resume";
      });
    }
    api().market_checkpoint().then((c) => {
      if (!c) { $("#mk-resume-wrap").hidden = true; return; }
      $("#mk-resume-wrap").hidden = false;
      $("#mk-resume-text").textContent = "Continue the last unfinished run (" + c.done + " searches done, " + c.sellers + " sellers found, " + c.kept + " kept)";
    }).catch(() => {});
    loadRecent();
  }

  if (window.pywebview && window.pywebview.api) { /* wired on first show */ }
  return { show };
})();
