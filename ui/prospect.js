"use strict";

/* Taxpayer prospect reports. Everything from the web goes in through h() / textContent only. */
window.Prospect = (() => {
  const VIEWS = ["#pr-idle", "#pr-running", "#pr-result"];
  const show$ = (name) => VIEWS.forEach((id) => { $(id).hidden = id !== name; });
  let hasList = false, hasResellers = false, current = null;

  function extLink(url, label) {
    return h("button", { class: "linkish mono", type: "button", title: url, onclick: () => api().open_link(url) }, label || url);
  }

  function statusBadge(status) {
    const cls = status === "Available to Ghana" ? "ok" : status === "Restricted for Ghana" ? "bad" : "warn";
    return h("span", { class: "ai-tag mono pr-status pr-" + cls, text: (status || "Not determined").toUpperCase() });
  }

  function itemRow(item) {
    const text = item.text || "";
    const isUrl = /^https?:\/\/\S+$/.test(text);
    return h("div", { class: "quote" }, item.label ? h("b", { text: item.label + ": " }) : null, isUrl ? extLink(text) : text);
  }

  function sectionBlock(section, number) {
    return h("div", { class: "pr-section" },
      h("div", { class: "sub-h", text: (section.title === "Ghana resellers and partners" ? "" : number + ". ") + section.title }),
      section.items.length ? section.items.map(itemRow) : h("p", { class: "muted", text: "Nothing was found." }));
  }

  function reportCard(report, index, batchId) {
    const juris = report.jurisdiction || {};
    const name = report.entity.name || report.entity.website || "Entity";
    let n = 0;
    return h("details", { class: "card biz-card pr-card", open: index === 0 },
      h("summary", {}, h("b", { text: name }), "  ", statusBadge(juris.status), "  ",
        h("span", { class: "muted mono", text: report.entity.website || "no website found" })),
      (report.errors || []).map((e) => h("p", { class: "muted", text: e })),
      report.business && window.Tools && Object.keys(report.business).length ? window.Tools.businessCard(report.business) : null,
      report.sections.map((s) => sectionBlock(s, s.title === "Ghana resellers and partners" ? 0 : ++n)),
      h("div", { class: "row-actions" },
        h("button", { class: "btn btn-signal btn-sm", type: "button", onclick: async (e) => {
          const out = await withBusy(e.currentTarget, "Saving…", () => api().export_prospect(batchId, String(index)));
          if (out.ok) toast("Saved: " + out.path); else if (!out.cancelled) toast(out.error || "Could not save.");
        } }, "Save Word report")));
  }

  function renderResult(batch) {
    current = batch;
    const rows = batch.rows || [];
    const save = (mode, busyText) => async (e) => {
      const out = await withBusy(e.currentTarget, busyText, () => api().export_prospect(batch.id, mode));
      if (out.ok) toast(mode === "all" ? out.count + " reports saved in " + out.path : "Saved: " + out.path); else if (!out.cancelled) toast(out.error || "Could not save.");
    };
    $("#pr-result").replaceChildren(
      h("div", { class: "tool-head" },
        h("div", {}, h("p", { class: "eyebrow mono", text: "TAXPAYER PROSPECTS" }),
          h("h2", { text: rows.length + (rows.length === 1 ? " entity" : " entities") }),
          h("p", { class: "muted", text: (batch.stopped ? "Stopped early. " : "") + "Open an entity to read its report. Drafted recommendations are for an officer to review." })),
        h("div", { class: "row-actions" },
          h("button", { class: "btn btn-signal btn-sm", type: "button", onclick: save("weekly", "Saving…") }, "Weekly report (Word)"),
          h("button", { class: "btn btn-sm", type: "button", onclick: save("all", "Saving…") }, "One Word file each"),
          h("button", { class: "btn btn-sm", type: "button", onclick: async (e) => {
            const out = await withBusy(e.currentTarget, "Saving…", () => api().export_batch(batch.id, "xlsx"));
            if (out.ok) toast("Saved: " + out.path); else if (!out.cancelled) toast(out.error || "Could not save.");
          } }, "Excel"))),
      h("div", {}, rows.map((r, i) => reportCard(r, i, batch.id))),
      h("div", { class: "row-actions" }, h("button", { class: "btn btn-ghost", type: "button", onclick: () => { show$("#pr-idle"); loadRecent(); } }, "Back")));
    show$("#pr-result");
  }

  async function loadRecent() {
    const box = $("#pr-recent");
    const list = await api().batches("prospect");
    box.replaceChildren();
    if (!list.length) { box.append(h("p", { class: "muted", text: "Nothing yet." })); return; }
    box.append(h("div", { class: "card hist" }, list.map((b) => h("div", { class: "hist-row" },
      h("div", {}, h("div", { class: "hist-name", text: b.title }), h("div", { class: "hist-site mono", text: b.count + " entities" })),
      h("span", {}), h("span", {}), h("span", { class: "hist-date", text: formatDate(b.created) }),
      h("div", { class: "hist-actions" },
        h("button", { class: "btn btn-sm", type: "button", onclick: async () => {
          const batch = await api().get_batch(b.id);
          if (!batch) { toast("That batch is no longer available."); return; }
          renderResult(batch);
        } }, "Open"),
        h("button", { class: "btn btn-sm btn-ghost btn-danger", type: "button", onclick: async () => {
          if (!confirm("Delete this saved batch?")) return;
          await api().delete_batch(b.id); loadRecent();
        } }, "Delete"))))));
  }

  function wire() {
    $("#pr-pick").addEventListener("click", async (e) => {
      const out = await withBusy(e.currentTarget, "Reading…", () => api().prospect_pick("entities"));
      if (!out.ok) { if (!out.cancelled) toast(out.error || "Could not read that file."); return; }
      hasList = true;
      $("#pr-file").textContent = out.file + ": " + out.count + " entities. First few: " + out.preview.map((p) => p.name || p.domain).join(", ");
      $("#pr-listbox").hidden = false;
    });
    $("#pr-unlist").addEventListener("click", async () => {
      await api().prospect_clear("entities"); hasList = false; $("#pr-listbox").hidden = true;
      $("#pr-file").textContent = "Excel, CSV or text. Names and websites; your Informa partners list works.";
    });
    $("#pr-pick-res").addEventListener("click", async (e) => {
      const out = await withBusy(e.currentTarget, "Reading…", () => api().prospect_pick("resellers"));
      if (!out.ok) { if (!out.cancelled) toast(out.error || "Could not read that file."); return; }
      hasResellers = true;
      $("#pr-res-file").textContent = out.file + ": " + out.count + " resellers (the first 25 are checked).";
      $("#pr-unres").hidden = false;
    });
    $("#pr-unres").addEventListener("click", async () => {
      await api().prospect_clear("resellers"); hasResellers = false; $("#pr-unres").hidden = true;
      $("#pr-res-file").textContent = "Optional. For one entity at a time: the resellers or partners it has in Ghana (like the Adobe list). Each gets a business profile, owner and Registrar General check.";
    });
    $("#pr-go").addEventListener("click", async () => {
      const out = await api().prospect_start({ text: $("#pr-text").value, start: Number($("#pr-start").value || 0), count: Number($("#pr-count").value),
        payments: $("#pr-payments").checked, cogni: $("#pr-cogni").checked, resellers: hasResellers,
        title: "Prospects " + new Date().toISOString().slice(0, 10) });
      if (!out.ok) { toast(out.error); return; }
      $("#pr-title").textContent = out.count + (out.count === 1 ? " entity" : " entities");
      $("#pr-live").replaceChildren();
      $("#pr-bar").style.transform = "scaleX(0.02)";
      $("#pr-note").textContent = "Starting…";
      show$("#pr-running");
    });
    $("#pr-stop").addEventListener("click", (e) => { setBusy(e.currentTarget, true, "Stopping…"); api().stop(); setTimeout(() => setBusy(e.currentTarget, false), 4000); });
  }

  window.TS.onProspect = (event) => {
    if (event.percent != null) $("#pr-bar").style.transform = "scaleX(" + Math.max(0.02, event.percent / 100) + ")";
    $("#pr-note").textContent = event.message || "";
    if (event.row) {
      const live = $("#pr-live");
      live.prepend(h("div", { class: "live-row" }, h("span", { class: "mono", text: event.row.entity.name || event.row.entity.website }),
        h("span", { class: "muted", text: (event.row.jurisdiction || {}).status || "no website" })));
    }
  };
  window.TS.onProspectDone = async (info) => {
    const batch = await api().get_batch(info.id);
    renderResult(batch);
    toast(info.stopped ? "Stopped. What was done is saved." : "Done. " + info.count + " reports ready.");
  };
  window.TS.onProspectError = (info) => { toast("Something went wrong: " + info.message); show$("#pr-idle"); };

  if (window.pywebview && window.pywebview.api) wire();
  else window.addEventListener("pywebviewready", wire);
  return { show: () => { loadRecent(); } };
})();
