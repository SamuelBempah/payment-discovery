"use strict";

/* TillScout front-end. Page text comes from the open web, so it is only ever
   inserted with textContent (the h() helper below), never as HTML. */

const $ = (selector) => document.querySelector(selector);
const api = () => window.pywebview.api;

function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (key === "class") el.className = value;
    else if (key === "text") el.textContent = value;
    else if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
    else if (value !== false && value != null) el.setAttribute(key, value === true ? "" : value);
  }
  for (const kid of kids.flat()) {
    if (kid == null || kid === false) continue;
    el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  }
  return el;
}

const state = { company: "", candidates: [], picked: "", running: false, searching: false, view: "scan" };
let toastTimer = null;

function toast(message) {
  const el = $("#toast");
  el.textContent = message;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, 3200);
}

/* ---------- loading helpers ---------- */
function setBusy(button, busy, label) {
  if (!button) return;
  if (busy) {
    if (button.dataset.label === undefined) button.dataset.label = button.textContent;
    button.disabled = true;
    button.classList.add("is-loading");
    button.replaceChildren(h("span", { class: "spinner spinner-sm" }), label || button.dataset.label);
  } else {
    button.disabled = false;
    button.classList.remove("is-loading");
    if (button.dataset.label !== undefined) {
      button.textContent = button.dataset.label;
      delete button.dataset.label;
    }
  }
}

async function withBusy(button, label, task) {
  setBusy(button, true, label);
  try { return await task(); } finally { setBusy(button, false); }
}

let clock = null;
function startClock() {
  stopClock();
  const began = Date.now();
  const tick = () => {
    const seconds = Math.floor((Date.now() - began) / 1000);
    $("#elapsed").textContent = Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
  };
  tick();
  clock = setInterval(tick, 1000);
}
function stopClock() { if (clock) { clearInterval(clock); clock = null; } }

function skeletonRows(count) {
  const rows = [];
  for (let i = 0; i < count; i++) {
    rows.push(h("div", { class: "skel-row" }, h("span", { class: "skel" }), h("span", { class: "skel" }), h("span", { class: "skel" }), h("span", { class: "skel" })));
  }
  return h("div", { class: "card hist", "aria-busy": "true", "aria-label": "Loading history" }, rows);
}

/* ---------- views and stages ---------- */
const STAGES = ["idle", "searching", "candidates", "running", "loading", "result", "cbulk", "cbulk-run", "cbulk-result"];

function setStage(name) {
  for (const stage of STAGES) $("#st-" + stage).hidden = stage !== name;
  $("#view-scan").scrollTop = 0;
}

function setView(name) {
  state.view = name;
  for (const view of ["scan", "prospect", "bulk", "tiktok", "market", "history", "settings"]) $("#view-" + view).hidden = view !== name;
  document.querySelectorAll(".nav-btn").forEach((button) => {
    button.classList.toggle("is-active", button.dataset.view === name);
  });
  if (name === "history") loadHistory();
  if (window.Tools && (name === "bulk" || name === "tiktok")) window.Tools.show(name);
  if (window.Prospect && name === "prospect") window.Prospect.show();
  if (window.Market && name === "market") window.Market.show();
  if (name === "settings") loadSettings();
}

function normalizeUrl(text) {
  let value = text.trim();
  if (!value) return "";
  if (!/^https?:\/\//i.test(value)) value = "https://" + value;
  try {
    const parsed = new URL(value);
    return parsed.hostname.includes(".") ? parsed.href : "";
  } catch (error) {
    return "";
  }
}

function formatDate(iso) {
  const date = new Date(iso);
  return isNaN(date) ? iso : date.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}

/* ---------- investigate flow ---------- */
async function onFind(event) {
  event.preventDefault();
  if (state.searching) return;
  const name = $("#company").value.trim();
  if (!name) { toast("Type a company name first."); return; }
  state.company = name;

  const manual = $("#manual-url").value.trim();
  if (manual) {
    const url = normalizeUrl(manual);
    if (!url) { toast("That website address does not look right."); return; }
    startRun(name, url);
    return;
  }

  const submit = $("#scan-form button[type=submit]");
  state.searching = true;
  setBusy(submit, true, "Searching…");
  setStage("searching");
  $("#search-note").textContent = "Searching the web for the likely websites. You choose the right one.";
  let found = { auto: null, candidates: [], how: "" };
  try { found = await api().find_site(name); } catch (error) { /* fall through to the manual list */ }
  state.searching = false;
  setBusy(submit, false);
  state.candidates = found.candidates || [];
  renderCandidates();
  setStage("candidates");
}

function renderCandidates() {
  $("#cand-company").textContent = state.company;
  const list = $("#cand-list");
  list.replaceChildren();
  state.picked = state.candidates.length ? state.candidates[0].url : "";

  state.candidates.forEach((candidate, index) => {
    const card = h("div", { class: "cand" + (index === 0 ? " is-picked" : ""), tabindex: "0", role: "radio", style: "--i:" + index },
      h("span", { class: "radio" }),
      h("div", {},
        h("div", { class: "cand-title" }, candidate.title || candidate.domain,
          index === 0 ? h("span", { class: "cand-tag mono" }, "BEST MATCH") : null),
        h("div", { class: "cand-url mono", text: candidate.url })));
    const pick = () => {
      state.picked = candidate.url;
      $("#cand-custom").value = "";
      list.querySelectorAll(".cand").forEach((c) => c.classList.toggle("is-picked", c === card));
    };
    card.addEventListener("click", pick);
    card.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); } });
    list.append(card);
  });

  if (!state.candidates.length) {
    list.append(h("div", { class: "card empty" },
      h("h3", { text: "No website found automatically" }),
      h("p", { text: "Type the address below." })));
  }

  list.append(h("div", { class: "cand-custom" },
    h("input", {
      id: "cand-custom", class: "input", type: "text", spellcheck: "false",
      placeholder: "…or type a different website address",
      oninput: (e) => {
        if (e.target.value.trim()) {
          state.picked = "";
          list.querySelectorAll(".cand").forEach((c) => c.classList.remove("is-picked"));
        }
      },
    })));
}

function onCandidateGo() {
  const custom = $("#cand-custom") ? $("#cand-custom").value.trim() : "";
  const url = custom ? normalizeUrl(custom) : state.picked;
  if (!url) { toast("Choose a website or type one."); return; }
  startRun(state.company, url);
}

async function startRun(name, url, force) {
  if (!force) {
    const earlier = await api().recent_run(url);
    if (earlier && confirm(name + " was already checked on " + earlier.when + ".\n\nOK: open that result.\nCancel: check it again now.")) {
      setView("scan");
      const result = await api().get_run(earlier.id);
      if (result) { renderResult(result); setStage("result"); return; }
    }
  }
  resetRunUi(name, url);
  setStage("running");
  startClock();
  state.running = true;
  const outcome = await api().start(name, url);
  if (!outcome.ok) {
    state.running = false;
    stopClock();
    toast(outcome.error || "Could not start.");
    setStage("idle");
  }
}

function resetRunUi(name, url) {
  $("#run-title").textContent = name;
  $("#run-site").textContent = url;
  latestProgress = null;
  queuedLogs = [];
  $("#bar").style.transform = "scaleX(0.02)";
  setBusy($("#run-stop"), false);
  $("#log").replaceChildren();
  document.querySelectorAll("#steps li").forEach((li) => li.classList.remove("is-active", "is-done"));
}

function log(message) {
  const box = $("#log");
  const time = new Date().toLocaleTimeString([], { hour12: false });
  box.append(h("div", {}, h("span", { class: "t", text: time }), message));
  box.scrollTop = box.scrollHeight;
}

const ORDER = ["site", "pages", "search", "score", "profile"];
let latestProgress = null;
let queuedLogs = [];
let frameQueued = false;

/* Progress events can arrive faster than the screen refreshes; apply them once per frame. */
function flushProgress() {
  frameQueued = false;
  const event = latestProgress;
  latestProgress = null;
  if (event) {
    const at = ORDER.indexOf(event.stage);
    document.querySelectorAll("#steps li").forEach((li) => {
      const index = ORDER.indexOf(li.dataset.stage);
      li.classList.toggle("is-done", index < at || event.percent >= 100);
      li.classList.toggle("is-active", index === at && event.percent < 100);
    });
    $("#bar").style.transform = "scaleX(" + Math.max(0.02, event.percent / 100) + ")";
  }
  for (const line of queuedLogs.splice(0)) log(line);
}

window.TS = {
  onFind(event) { if (state.searching) $("#search-note").textContent = event.message; },
  onProgress(event) {
    latestProgress = event;
    queuedLogs.push(event.message);
    if (!frameQueued) { frameQueued = true; requestAnimationFrame(flushProgress); }
  },
  onDone(result) {
    flushProgress();
    state.running = false;
    stopClock();
    renderResult(result);
    setStage("result");
  },
  onStopped() {
    state.running = false;
    stopClock();
    toast("Investigation stopped.");
    setStage("idle");
  },
  onError(info) {
    state.running = false;
    stopClock();
    toast("Something went wrong: " + (info.message || "unknown error"));
    setStage("idle");
  },
};

/* ---------- result ---------- */
function sourceChip(label) {
  if (label === "page code (integration)") return h("span", { class: "chip own", text: "PAGE CODE · INTEGRATION" });
  if (label === "page code (link or logo)") return h("span", { class: "chip mid", text: "PAGE CODE · LINK OR LOGO" });
  if (label === "structured data") return h("span", { class: "chip own", text: "STRUCTURED DATA" });
  if (label === "payment logo") return h("span", { class: "chip own", text: "PAYMENT LOGO" });
  if (label === "published details") return h("span", { class: "chip own", text: "PUBLISHED DETAILS" });
  if (label === "company website") return h("span", { class: "chip own", text: "COMPANY WEBSITE" });
  if (label === "search result (company domain)") return h("span", { class: "chip mid", text: "SEARCH · COMPANY DOMAIN" });
  return h("span", { class: "chip third", text: "SEARCH · THIRD PARTY" });
}

function highlight(quote, term) {
  const fragment = document.createDocumentFragment();
  const lower = quote.toLowerCase();
  const needle = term.toLowerCase();
  let index = 0;
  while (needle) {
    const at = lower.indexOf(needle, index);
    if (at === -1) break;
    fragment.append(quote.slice(index, at), h("mark", { text: quote.slice(at, at + needle.length) }));
    index = at + needle.length;
  }
  fragment.append(quote.slice(index));
  return fragment;
}

function meter(confidence) {
  return h("span", { class: "meter " + confidence },
    h("i", {}, h("b"), h("b"), h("b")), confidence);
}

function linkButton(url, label) {
  return h("button", { class: "linkish mono", type: "button", title: url, onclick: () => api().open_link(url) }, label || url);
}

function methodBlock(method, evidence) {
  const proofs = evidence.filter((e) => e.term === method.term && e.category === method.category);
  const pageCount = Object.keys(method.pages).length;
  return h("details", { class: "method" },
    h("summary", {},
      h("span", { class: "m-name", text: method.term }),
      h("span", { class: "m-src", text: pageCount + (pageCount === 1 ? " source" : " sources") }),
      method.certainty ? h("span", { class: "ai-tag mono", title: method.certainty_why || "", text: method.certainty.toUpperCase() }) : null,
      meter(method.confidence),
      h("span", { class: "chev", text: "›" })),
    h("div", { class: "ev" },
      Object.entries(method.pages).map(([url, label]) => {
        const proof = proofs.find((p) => p.page === url);
        return h("div", { class: "ev-item" },
          h("div", { class: "ev-top" }, sourceChip(label), linkButton(url)),
          proof ? h("div", { class: "quote" }, "…", highlight(proof.quote, method.term), "…") : null);
      })));
}

function providerBlock(row, signals) {
  const mine = signals.filter((e) => e.provider === row.provider);
  const pageCount = Object.keys(row.pages).length;
  return h("details", { class: "method" },
    h("summary", {},
      h("span", { class: "m-name", text: row.provider }),
      h("span", { class: "m-src", text: (row.region ? row.region + " · " : "") + pageCount + (pageCount === 1 ? " source" : " sources") }),
      meter(row.confidence),
      h("span", { class: "chev", text: "›" })),
    h("div", { class: "ev" },
      Object.entries(row.pages).map(([url, label]) => {
        const proof = mine.find((p) => p.page === url && p.label === label) || mine.find((p) => p.page === url);
        return h("div", { class: "ev-item" },
          h("div", { class: "ev-top" }, sourceChip(label), linkButton(url)),
          proof ? (proof.how === "page code"
            ? h("div", { class: "quote", text: proof.detail })
            : h("div", { class: "quote" }, "…", highlight(proof.detail, proof.term || row.provider), "…")) : null);
      })));
}

function renderResult(result) {
  const root = $("#st-result");
  root.replaceChildren();

  const groups = new Map();
  for (const method of result.methods) {
    if (!groups.has(method.category)) groups.set(method.category, []);
    groups.get(method.category).push(method);
  }

  const companyPages = result.sources.filter((s) => s.source === "company website").length;
  const searchPages = result.sources.length - companyPages;

  root.append(
    h("div", { class: "res-head" },
      h("div", {},
        h("p", { class: "eyebrow mono" }, "REPORT"),
        h("h2", { class: "res-title", text: result.company }),
        h("div", { class: "res-sub" }, linkButton(result.website), "  ·  ", formatDate(result.created))),
      h("div", { class: "res-actions" },
        result.id ? h("button", { class: "btn btn-sm", type: "button", onclick: (e) => exportRun(result.id, "xlsx", e.currentTarget) }, "Export Excel") : null,
        result.id ? h("button", { class: "btn btn-sm btn-ghost", type: "button", onclick: (e) => exportRun(result.id, "csv", e.currentTarget) }, "Export CSV") : null,
        result.id ? h("button", { class: "btn btn-sm", type: "button", onclick: async (e) => { const o = await api().export_casefile(result.id); if (o.ok) toast("Saved: " + o.path); else if (!o.cancelled) toast(o.error || "Could not save."); } }, "Case file (Word)") : null,
        h("button", { class: "btn btn-sm btn-signal", type: "button", onclick: newScan }, "New crawl"))));

  if (result.status === "blocked") {
    root.append(h("div", { class: "banner" },
      h("span", { class: "ico", text: "⚠" }),
      h("div", {},
        h("b", { text: "The website blocked automated access" }),
        h("p", { class: "muted" },
          `(${result.blocked_reason}). TillScout does not try to get around site protection. The findings below come from public search results only. An officer should check this site by hand.`))));
  }

  if (result.business && window.Tools) root.append(window.Tools.businessCard(result.business));

  root.append(h("div", { class: "section-h" }, h("h3", { text: "Payment" }), h("span", { text: "How the business takes payment" })));
  root.append(h("div", { class: "tiles" },
    tile("Channel", h("span", { class: "badge " + result.channel, text: result.channel_label || result.channel }), true),
    tile("Payment methods", String(result.methods.length)),
    tile("Providers", String((result.providers || []).length)),
    tile("Pages read", String(companyPages)),
    tile("Search sources", String(searchPages))));

  if (result.review) {
    const r = result.review, tax = result.tax || {};
    root.append(h("div", { class: "card" },
      h("h3", {}, "Review priority ", h("span", { class: "ai-tag mono", text: r.priority.toUpperCase() })),
      (r.reasons || []).map((x) => h("div", { class: "muted", text: "• " + x })),
      (tax.tin || []).length || (tax.registration || []).length || (tax.vat || []).length
        ? h("div", {}, h("b", { text: "Published by the site: " }), [(tax.tin || []).map((t) => "TIN " + t), (tax.registration || []).map((t) => "Reg " + t), (tax.vat || [])].flat().join(" · ")) : null,
      Object.keys(result.identifiers || {}).length
        ? h("details", {}, h("summary", { class: "muted", text: "Identifiers that can tie this site to others" }),
            Object.entries(result.identifiers).map(([k, v]) => h("div", { class: "mono muted", text: k + ": " + v.join(", ") }))) : null,
      result.snapshot && result.snapshot.file ? h("div", { class: "muted mono", text: "Checkout picture saved: " + result.snapshot.file + " · SHA-256 " + result.snapshot.sha256.slice(0, 16) + "… · " + result.snapshot.taken }) : null));
  }
  if (result.registry) {
    const g = result.registry, best = g.best;
    root.append(h("div", { class: "card" },
      h("h3", {}, "Registrar General's register ", h("span", { class: "ai-tag mono", text: g.error ? "NOT SEARCHED" : best ? "NAME FOUND" : "NO CLOSE MATCH" })),
      g.error ? h("p", { class: "muted", text: g.error }) : null,
      best ? h("div", {}, h("b", { text: best.name }), h("span", { class: "muted", text: "  " + (best.type || "") })) : null,
      g.looked_up_as ? h("div", { class: "muted", text: "Looked up as: " + g.looked_up_as }) : null,
      !best && !g.error ? h("p", { class: "muted", text: "No entry with a near-identical name. The business may be registered under another name, or abroad." }) : null,
      (g.matches || []).filter((m) => !best || m.name !== best.name).slice(0, 6).map((m) => h("div", { class: "muted", text: "Similar: " + m.name + " (" + (m.type || "") + ")" })),
      h("p", { class: "muted", text: "The register shows names and business types only, so a match proves the name is registered, not who is behind it." }),
      g.search_url ? linkButton(g.search_url, "Open the register's search page") : null));
  }
  const cc = result.channel_certainty;
  if (cc) {
    root.append(h("div", { class: "card" },
      h("h3", {}, "How sure is this? ", h("span", { class: "ai-tag mono", text: cc.level.toUpperCase() })),
      (cc.reasons || []).map((r) => h("div", { class: "muted", text: "• " + r })),
      (result.store_facts || []).map((f) => h("div", {}, h("b", { text: f.what }), h("span", { class: "mono muted", text: f.quote ? "  " + f.quote : "" }))),
      (result.checkout_options || []).length ? h("div", {}, h("b", { text: "Listed on the checkout: " }), (result.checkout_options || []).join(", ")) : null,
      result.channel_source === "inferred" ? h("p", { class: "muted", text: "The channel (" + result.channel + ") is read from how the business describes itself: " }) : null,
      result.channel_source === "inferred" ? (result.channel_basis || []).map((b) => h("div", {}, h("b", { text: b.cue }), h("span", { class: "mono muted", text: b.quote ? "  “" + b.quote + "”" : "" }))) : null,
      cc.next ? h("p", { class: "muted", text: "Next step: " + cc.next }) : null));
  }
  root.append(h("div", { class: "section-h" }, h("h3", { text: "Payment methods" }),
    h("span", { text: "Open a method to see the evidence" })));

  if (!result.methods.length) {
    root.append(h("div", { class: "card empty" },
      h("h3", { text: "No payment methods found" }),
      h("p", { text: result.status === "blocked"
        ? "The site blocked access and public sources did not mention payment methods. Flag for a manual check."
        : "The pages read did not state how customers pay. Try more pages in Settings, or check manually." })));
  }

  for (const [category, methods] of groups) {
    root.append(h("div", { class: "card cat" },
      h("div", { class: "cat-h" }, h("strong", { text: category }),
        h("span", { text: methods.length + (methods.length === 1 ? " method" : " methods") })),
      methods.map((method) => methodBlock(method, result.evidence))));
  }

  root.append(h("div", { class: "section-h" }, h("h3", { text: "Payment service providers" }),
    h("span", { text: "Who processes the payments" })));
  if (!(result.providers || []).length) {
    root.append(h("div", { class: "card empty" },
      h("h3", { text: "No payment service provider found" }),
      h("p", { text: "No provider was named or wired into the pages that could be read. The checkout page is often only reached after adding an item to a cart, so check it by hand." })));
  } else {
    root.append(h("div", { class: "card cat" },
      h("div", { class: "cat-h" }, h("strong", { text: "Providers" }),
        h("span", { text: result.providers.length + (result.providers.length === 1 ? " provider" : " providers") })),
      result.providers.map((row) => providerBlock(row, result.provider_evidence || []))));
  }

  appendChanges(root, result);
  appendSocial(root, result);
  appendReading(root, result);

  root.append(h("div", { class: "section-h" }, h("h3", { text: "Everything checked" }),
    h("span", { text: result.sources.length + " addresses" })));
  const rows = result.sources.map((s) => h("div", { class: "src-row" },
    h("span", { class: "chip " + (s.source === "company website" ? "own" : "mid"), text: s.source.toUpperCase() }),
    linkButton(s.url)));
  for (const s of result.skipped || []) {
    rows.push(h("div", { class: "src-row" },
      h("span", { class: "chip third", text: "SKIPPED" }),
      h("span", { class: "mono muted", text: s.url + " — " + s.error })));
  }
  root.append(h("div", { class: "card srcs" }, rows.length ? rows : h("p", { class: "muted", text: "Nothing was readable." })));

  root.append(h("p", { class: "fine" },
    "Indicative only. A match means a page or source states the payment method; it does not prove the organisation processes it. Search-result evidence counts for less than the company's own pages."));

  root.querySelectorAll(".tile, .cat").forEach((node, index) => node.style.setProperty("--i", Math.min(index, 9)));
}

function tile(label, value, small) {
  return h("div", { class: "card tile" },
    h("div", { class: "k mono", text: label }),
    h("div", { class: "v" + (small ? " small" : "") }, value));
}

async function exportRun(id, format, button) {
  const outcome = await withBusy(button, "Saving…", () => api().export_run(id, format));
  if (outcome.ok) toast("Saved " + outcome.path);
  else if (!outcome.cancelled) toast(outcome.error || "Could not export.");
}

function newScan() {
  $("#company").value = "";
  $("#manual-url").value = "";
  $("#manual-wrap").hidden = true;
  setView("scan");
  setStage("idle");
  $("#company").focus();
}

/* ---------- history ---------- */
async function loadHistory() {
  const root = $("#history-list");
  root.replaceChildren(skeletonRows(4));
  const runs = await api().history();
  root.replaceChildren();
  if (!runs.length) {
    root.append(h("div", { class: "card empty hist" },
      h("h3", { text: "Nothing here yet" }),
      h("p", { text: "Finished investigations are saved here automatically." })));
    return;
  }
  root.append(h("div", { class: "card hist" }, runs.map((run) =>
    h("div", { class: "hist-row" },
      h("div", {}, h("div", { class: "hist-name", text: run.company }), h("div", { class: "hist-site mono", text: run.website })),
      h("span", { class: "badge " + run.channel, text: run.channel }),
      h("span", { class: "muted", text: run.methods + (run.methods === 1 ? " method" : " methods") }),
      h("span", { class: "hist-date", text: formatDate(run.created) }),
      h("div", { class: "hist-actions" },
        h("button", { class: "btn btn-sm", type: "button", onclick: (e) => openRun(run.id, e.currentTarget) }, "Open"),
        h("button", { class: "btn btn-sm btn-ghost btn-danger", type: "button", onclick: (e) => removeRun(run.id, e.currentTarget) }, "Delete"))))));
}

async function openRun(id, button) {
  setBusy(button, true, "Opening…");
  setView("scan");
  setStage("loading");
  const result = await api().get_run(id);
  setBusy(button, false);
  if (!result) {
    toast("That report is no longer available.");
    setView("history");
    return;
  }
  renderResult(result);
  setStage("result");
}

async function removeRun(id, button) {
  if (!confirm("Delete this report from history?")) return;
  await withBusy(button, "Deleting…", () => api().delete_run(id));
  loadHistory();
}

/* ---------- settings ---------- */
let saveTimer = null;
let saveHide = null;

function showSaveStatus(mode) {
  const el = $("#save-status");
  clearTimeout(saveHide);
  el.hidden = false;
  el.classList.toggle("done", mode === "saved");
  if (mode === "saving") el.replaceChildren(h("span", { class: "spinner spinner-sm" }), "Saving…");
  else el.replaceChildren("✓ Saved");
  if (mode === "saved") saveHide = setTimeout(() => { el.hidden = true; }, 1800);
}

async function loadSettings() {
  const [settings, info] = await Promise.all([api().get_settings(), api().app_info()]);
  $("#set-pages").value = settings.max_pages;
  $("#set-pages-val").textContent = settings.max_pages;
  $("#set-browser").checked = settings.use_browser;
  $("#set-depth").value = settings.read_depth || "standard";
  $("#set-delay").value = settings.page_delay === undefined ? 0.4 : settings.page_delay;
  $("#set-delay-val").textContent = Number($("#set-delay").value).toFixed(1) + " s";
  $("#set-scroll").checked = settings.scroll_pages !== false;
  $("#set-expand").checked = settings.expand_sections !== false;
  $("#set-banners").checked = settings.dismiss_banners !== false;
  $("#set-mobile").checked = !!settings.mobile_view;
  $("#set-skip").value = settings.skip_words || "";
  $("#set-paths").value = settings.extra_paths || "";
  $("#set-autoupdate").checked = settings.auto_update;
  $("#set-deep-trace").checked = settings.deep_trace !== false;
  $("#set-workers").value = settings.crawl_workers || 8;
  $("#set-workers-val").textContent = settings.crawl_workers || 8;
  $("#set-remote-mode").value = (settings.remote_mode === "off" ? "off" : "always");
  $("#set-remote-visible").checked = !!settings.remote_visible;
  refreshDevices(settings.remote_device);
  $("#set-crawl-pages").value = settings.crawl_pages || 120;
  $("#set-crawl-pages-val").textContent = settings.crawl_pages || 120;
  $("#set-crawl-min").value = settings.crawl_minutes || 7;
  $("#set-crawl-min-val").textContent = (settings.crawl_minutes || 7) + " min";
  refreshAi();
  $("#set-dir").textContent = info.data_dir;
  if (!$("#upd-status").textContent) setUpdateStatus("Running v" + info.version + ".");
}

function queueSave() {
  $("#set-delay-val").textContent = Number($("#set-delay").value).toFixed(1) + " s";
  $("#set-pages-val").textContent = $("#set-pages").value;
  $("#set-crawl-pages-val").textContent = $("#set-crawl-pages").value;
  $("#set-workers-val").textContent = $("#set-workers").value;
  $("#set-crawl-min-val").textContent = $("#set-crawl-min").value + " min";
  clearTimeout(saveTimer);
  showSaveStatus("saving");
  saveTimer = setTimeout(async () => {
    await api().update_settings({
      max_pages: Number($("#set-pages").value),
      use_browser: $("#set-browser").checked,
      read_depth: $("#set-depth").value,
      page_delay: Number($("#set-delay").value),
      scroll_pages: $("#set-scroll").checked,
      expand_sections: $("#set-expand").checked,
      dismiss_banners: $("#set-banners").checked,
      mobile_view: $("#set-mobile").checked,
      skip_words: $("#set-skip").value,
      extra_paths: $("#set-paths").value,
      auto_update: $("#set-autoupdate").checked,
      deep_trace: $("#set-deep-trace").checked,
      crawl_workers: Number($("#set-workers").value),
      remote_mode: $("#set-remote-mode").value,
      remote_visible: $("#set-remote-visible").checked,
      remote_device: $("#set-remote-device").value,
      remote_name: $("#set-remote-device").selectedOptions[0] ? $("#set-remote-device").selectedOptions[0].dataset.name || "" : "",
      crawl_pages: Number($("#set-crawl-pages").value),
      crawl_minutes: Number($("#set-crawl-min").value),
    });
    showSaveStatus("saved");
    refreshAi();
  }, 350);
}

/* ---------- social pages linked from the site ---------- */
function appendSocial(root, result) {
  const list = result.social || [];
  if (!list.length) return;
  root.append(h("div", { class: "card ai-card" }, h("h3", {}, "Social pages linked from the site", h("span", { class: "ai-tag mono", text: list.length + " PAGES" })),
    list.map((p) => h("div", { class: "quote" }, h("b", { text: p.platform + (p.name ? " · " + p.name : "") }), " ", linkButton(p.url, p.handle || p.url),
      h("div", { class: "muted", text: [Object.entries(p.counts || {}).map(([k, v]) => v.toLocaleString() + " " + k).join(" · "), p.status !== "ok" ? "could not be read without a login" : ""].filter(Boolean).join(" · ") }),
      p.bio ? h("div", { class: "muted", text: p.bio }) : null,
      p.payment && p.payment.methods.length ? h("div", { class: "muted", text: "Payment named: " + p.payment.methods.join(", ") }) : null,
      p.payment && (p.payment.cues || []).length ? h("div", { class: "muted", text: "Orders: " + p.payment.cues.map((c) => c.what).join(", ") }) : null))));
}

/* ---------- what changed since the last check ---------- */
function appendChanges(root, result) {
  const c = result.changes;
  if (!c) return;
  root.append(h("div", { class: "card ai-card" }, h("h3", {}, "Changes since the last check", h("span", { class: "ai-tag mono", text: (c.since || "").slice(0, 10) })),
    c.items.length ? c.items.map((i) => h("div", { class: "quote" }, h("b", { text: i.kind.toUpperCase() + "  " }), i.text)) : h("p", { class: "muted", text: "Nothing has changed." })));
}

/* ---------- what the page reader looked at ---------- */
const HOW_LABEL = { wording: "wording", "structured data": "structured data", logo: "payment logo", checkout: "checkout markup", number: "published details" };
function appendReading(root, result) {
  const cov = result.coverage || {};
  const com = result.commerce || {};
  const kids = [];
  const fact = (k, v) => (v === undefined || v === null || v === "" || (Array.isArray(v) && !v.length)) ? null : h("div", { class: "fact" }, h("dt", { text: k }), h("dd", { text: Array.isArray(v) ? v.join(", ") : String(v) }));
  const howCount = {};
  (result.evidence || []).forEach((e) => { const k = HOW_LABEL[e.how] || e.how || "wording"; howCount[k] = (howCount[k] || 0) + 1; });
  kids.push(h("p", { class: "muted", text: "Read " + (cov.pages || 0) + " page(s): " + (cov.images || 0) + " image(s), " + (cov.scripts || 0) + " script(s), " + (cov.forms || 0) + " form(s) and " + (cov.structured || 0) + " structured data block(s)." + (cov.scripts_read ? " " + cov.scripts_read + " script file(s) opened and searched." : "") + (cov.pictures_read ? " " + cov.pictures_read + " picture(s) read for words." : "") + (cov.pages_watched ? " Watched the network calls of " + cov.pages_watched + " page(s) in a browser." : "") + (cov.documents_read ? " " + cov.documents_read + " PDF(s) read." : "") + (cov.skipped ? " " + cov.skipped + " page(s) could not be opened." : "") }));
  if ((cov.js_only || []).length) kids.push(h("p", { class: "muted", text: "These pages draw themselves with JavaScript and gave almost no text, so payment details may be hidden from a plain read: " + cov.js_only.slice(0, 3).join(", ") }));
  const hows = Object.keys(howCount);
  if (hows.length) kids.push(h("p", { class: "muted", text: "Evidence came from: " + hows.map((k) => howCount[k] + " " + k).join(", ") + "." }));
  kids.push(h("dl", { class: "facts" },
    fact("Shop platform", com.platform), fact("Ways to buy online", (com.online || []).map((x) => x.what)),
    fact("Order by", (com.channels || []).map((x) => x.what)), fact("Physical signs", (com.physical || []).map((x) => x.what)),
    fact("Delivery", com.delivery ? "Mentioned" : ""), fact("Prices seen", com.prices ? com.prices + " (" + (com.currencies || []).join(", ") + ")" : ""),
    fact("Address clues", com.address), fact("Opening hours", com.hours ? "Mentioned" : ""), fact("Map embedded", com.map ? "Yes" : ""),
    fact("Linked documents", (com.documents || []).map((d) => d.text || d.url))));
  const more = com.more || {};
  const yn = (v) => v ? "Yes" : "";
  const f = more.fields || {};
  kids.push(h("dl", { class: "facts" },
    fact("Card fields on the site", f.card), fact("Mobile money fields", f.momo), fact("Networks offered", f.networks),
    fact("Trust badges", more.badges), fact("Policies found", more.policies), fact("Apps", more.apps), fact("Items for sale (estimate)", more.products || ""),
    fact("Price range", more.prices && more.prices.count ? more.prices.lowest + " to " + more.prices.highest + " (" + more.prices.count + " prices)" : ""),
    fact("Guest checkout", yn(more.guest_checkout)), fact("Subscriptions", yn(more.subscription)), fact("Donations", yn(more.donations)),
    fact("Deposits or instalments", yn(more.deposit_or_instalments)), fact("Price on request only", yn(more.quote_only)), fact("Invoice or credit terms", yn(more.invoice_terms)),
    fact("Wallet, top-up or loyalty", yn(more.loyalty_or_wallet)), fact("Page language", more.languages),
    fact("Phone numbers by network", Object.entries(more.phones || {}).map(([n, v]) => n + " " + v.join(", "))),
    fact("Registered facts on the page", Object.entries(more.org || {}).filter(([k]) => k !== "profiles").map(([k, v]) => k + ": " + v)),
    fact("Profiles linked", (more.org || {}).profiles)));
  if ((result.ignored || []).length) kids.push(h("details", { class: "ai-sug" }, h("summary", { class: "muted", text: (result.ignored.length) + " mention(s) were left out on purpose" }),
    result.ignored.map((i) => h("div", { class: "quote" }, i.term + ": " + i.why + ". ", "“" + i.quote + "”"))));
  root.append(h("div", { class: "card ai-card" }, h("h3", {}, "What TillScout read", h("span", { class: "ai-tag mono", text: "COVERAGE" })), kids));
}

/* ---------- Dwenlite account ---------- */
async function refreshAi() {
  const state = await api().account_status();
  $("#ai-form").hidden = !!state.connected;
  $("#ai-disconnect").hidden = !state.connected;
  $("#ai-status").textContent = state.connected
    ? "Signed in as " + state.email + "."
    : "Not signed in. Your password is not saved; only a protected sign-in token is.";
}
async function connectAi(button) {
  const outcome = await withBusy(button, "Signing in…", () => api().account_connect($("#ai-email").value, $("#ai-pass").value));
  $("#ai-pass").value = "";
  if (!outcome.ok) { toast(outcome.error || "Could not sign in."); return; }
  toast("Signed in.");
  refreshAi();
}

/* ---------- updates ---------- */
function setUpdateStatus(text) { $("#upd-status").textContent = text; }

function showUpdateCard(info) {
  $("#uc-ver").textContent = "v" + info.current + " → v" + info.version;
  $("#uc-notes").textContent = info.notes || "A newer version is ready.";
  $("#uc-progress").hidden = true;
  $("#uc-actions").hidden = false;
  setBusy($("#uc-go"), false);
  $("#update-card").hidden = false;
}

async function checkUpdates(manual) {
  if (manual) setUpdateStatus("Checking…");
  let info;
  try { info = await api().check_update(); } catch (error) { info = { ok: false, error: "Could not check for updates." }; }
  if (!info.ok) { if (manual) setUpdateStatus(info.error); return; }
  if (info.available) {
    showUpdateCard(info);
    setUpdateStatus("Version " + info.version + " is available.");
  } else if (manual) {
    setUpdateStatus("You're on the latest version (v" + info.current + ").");
  }
}

async function installUpdate() {
  const go = $("#uc-go");
  setBusy(go, true, "Starting…");
  const outcome = await api().install_update();
  if (!outcome.ok) { setBusy(go, false); toast(outcome.error || "Could not start the update."); return; }
  $("#uc-actions").hidden = true;
  $("#uc-progress").hidden = false;
  $("#uc-bar").style.transform = "scaleX(0.02)";
  $("#uc-msg").textContent = "Starting…";
}

Object.assign(window.TS, {
  onUpdateProgress(event) {
    $("#uc-bar").style.transform = "scaleX(" + Math.max(0.02, event.percent / 100) + ")";
    $("#uc-msg").textContent = event.message;
  },
  onUpdateError(info) {
    $("#uc-progress").hidden = true;
    $("#uc-actions").hidden = false;
    setBusy($("#uc-go"), false);
    toast(info.message || "The update failed.");
  },
});

/* ---------- frame-rate meter: Ctrl+Shift+F ---------- */
const fpsMeter = { on: false, frames: 0, since: 0, worst: 0, last: 0 };

function fpsLoop(now) {
  if (!fpsMeter.on) return;
  if (fpsMeter.last) fpsMeter.worst = Math.max(fpsMeter.worst, now - fpsMeter.last);
  fpsMeter.last = now;
  fpsMeter.frames++;
  if (now - fpsMeter.since >= 500) {
    const fps = Math.round(fpsMeter.frames * 1000 / (now - fpsMeter.since));
    $("#fps").textContent = fps + " fps · worst " + fpsMeter.worst.toFixed(1) + " ms";
    fpsMeter.frames = 0; fpsMeter.since = now; fpsMeter.worst = 0;
  }
  requestAnimationFrame(fpsLoop);
}

function toggleFps() {
  fpsMeter.on = !fpsMeter.on;
  $("#fps").hidden = !fpsMeter.on;
  if (fpsMeter.on) { fpsMeter.frames = 0; fpsMeter.since = performance.now(); fpsMeter.last = 0; fpsMeter.worst = 0; requestAnimationFrame(fpsLoop); }
}

/* ---------- boot ---------- */
function wire() {
  document.querySelectorAll(".nav-btn").forEach((button) =>
    button.addEventListener("click", () => setView(button.dataset.view)));
  $("#scan-form").addEventListener("submit", onFind);
  $("#toggle-manual").addEventListener("click", () => {
    const wrap = $("#manual-wrap");
    wrap.hidden = !wrap.hidden;
    if (!wrap.hidden) $("#manual-url").focus();
  });
  $("#cand-back").addEventListener("click", () => setStage("idle"));
  $("#cand-go").addEventListener("click", onCandidateGo);
  ["run", "bulk", "pr", "tt"].forEach((id) => {
    const button = $("#" + id + "-pause");
    if (!button) return;
    button.addEventListener("click", async () => {
      const paused = button.dataset.paused === "1";
      await (paused ? api().resume() : api().pause());
      button.dataset.paused = paused ? "0" : "1";
      button.textContent = paused ? "Pause" : "Resume";
    });
  });
  $("#run-stop").addEventListener("click", (e) => {
    setBusy(e.currentTarget, true, "Stopping…");
    api().stop();
    log("Stopping after the current step…");
  });
  $("#set-pages").addEventListener("input", queueSave);
  $("#set-browser").addEventListener("change", queueSave);
  ["#set-depth", "#set-scroll", "#set-expand", "#set-banners", "#set-mobile"].forEach((id) => $(id).addEventListener("change", queueSave));
  ["#set-delay", "#set-skip", "#set-paths"].forEach((id) => $(id).addEventListener("input", queueSave));
  $("#set-autoupdate").addEventListener("change", queueSave);
  $("#set-deep-trace").addEventListener("change", queueSave);
  $("#set-workers").addEventListener("input", queueSave);
  $("#set-remote-mode").addEventListener("change", queueSave);
  $("#set-remote-visible").addEventListener("change", queueSave);
  $("#set-remote-device").addEventListener("change", queueSave);
  $("#set-remote-refresh").addEventListener("click", () => refreshDevices($("#set-remote-device").value));
  $("#set-remote-test").addEventListener("click", async (e) => {
    const id = $("#set-remote-device").value;
    if (!id) { toast("Choose a computer first."); return; }
    const out = await withBusy(e.currentTarget, "Testing…", () => api().remote_test(id));
    $("#set-remote-note").textContent = out.ok ? "It works: opened a page in " + out.seconds + " seconds." : (out.error || "It did not work.");
  });
  $("#set-crawl-pages").addEventListener("input", queueSave);
  $("#set-crawl-min").addEventListener("input", queueSave);
  $("#set-registry").addEventListener("click", () => api().open_registry_config());
  $("#set-registry-test").addEventListener("click", async (e) => {
    const out = await withBusy(e.currentTarget, "Testing…", () => api().registry_test("Melcom"));
    toast(out.ok ? "The register answered in " + out.seconds + " s: " + out.found + " names for 'Melcom' (" + out.first.join(", ") + ")." : "The register could not be searched: " + out.error);
  });
  $("#ai-connect").addEventListener("click", (e) => connectAi(e.currentTarget));
  $("#ai-disconnect").addEventListener("click", async () => { await api().account_disconnect(); refreshAi(); });
  refreshAi();
  $("#uc-go").addEventListener("click", installUpdate);
  $("#uc-later").addEventListener("click", () => { $("#update-card").hidden = true; });
  $("#upd-check").addEventListener("click", (e) => withBusy(e.currentTarget, "Checking…", () => checkUpdates(true)));
  document.addEventListener("keydown", (e) => {
    if (e.ctrlKey && e.shiftKey && e.key.toLowerCase() === "f") { e.preventDefault(); toggleFps(); }
  });
  $("#set-keywords").addEventListener("click", () => api().open_keywords());
  $("#set-open").addEventListener("click", () => api().open_data_folder());
  api().app_info().then((info) => { $("#ver").textContent = "v" + info.version; });
  api().get_settings().then((settings) => {
    if (settings.auto_update) setTimeout(() => checkUpdates(false), 2500);
  });
}

function boot() {
  if (boot.done) return;
  boot.done = true;
  wire();
}

if (window.pywebview && window.pywebview.api) boot();
else window.addEventListener("pywebviewready", boot);


async function refreshDevices(selected) {
  const box = $("#set-remote-device");
  const note = $("#set-remote-note");
  const out = await api().remote_devices();
  if (!out.ok) { note.textContent = out.error; return; }
  box.replaceChildren(h("option", { value: "", text: "None chosen" }), ...out.devices.map((d) => {
    const opt = h("option", { value: d.id, text: d.name + (d.online ? "" : " (offline)") + (d.online && !d.gui ? " (no screen permission)" : "") });
    opt.dataset.name = d.name;
    return opt;
  }));
  box.value = selected || out.chosen || "";
  note.textContent = out.devices.length ? "" : "No computers are registered in your Dwenlite account yet.";
}
