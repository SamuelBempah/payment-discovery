/* Preview mode: when the page is opened in a normal browser (no desktop window),
   this stands in for the Python side with sample data so the design can be viewed. */
(function () {
  // Inside the desktop window (WebView2) the real backend arrives a moment after load, so never mock there.
  if (window.pywebview || (window.chrome && window.chrome.webview)) return;

  let cogniOn = false;
  const sample = {
    id: 1,
    company: "Jumia Ghana",
    website: "https://www.jumia.com.gh/",
    domain: "jumia.com.gh",
    status: "blocked",
    blocked_reason: "HTTP status 403",
    channel: "Both",
    created: new Date().toISOString(),
    methods: [
      { category: "Cash and physical", term: "pay on delivery", points: 4, confidence: "High",
        pages: { "https://www.jumia.com.gh/sp-cash-on-delivery/": "search result (company domain)",
                 "https://help.example-news.com/jumia-delivery": "search result (third party)",
                 "https://www.jumia.com.gh/help/": "search result (company domain)" } },
      { category: "Mobile money", term: "Mobile Money", points: 2, confidence: "Medium",
        pages: { "https://www.jumia.com.gh/sp-mobile-money/": "search result (company domain)" } },
      { category: "Cards", term: "debit card", points: 2, confidence: "Medium",
        pages: { "https://www.jumia.com.gh/sp-cash-on-delivery/": "search result (company domain)" } },
      { category: "Digital wallets", term: "PayPal", points: 1, confidence: "Low",
        pages: { "https://blog.example.org/ghana-shopping": "search result (third party)" } },
    ],
    evidence: [
      { category: "Cash and physical", term: "pay on delivery", page: "https://www.jumia.com.gh/sp-cash-on-delivery/", source: "search result",
        quote: "How to Pay on Delivery | Jumia Ghana. Enjoy the pay on delivery option on Jumia! Pay on delivery allows you to make payment" },
      { category: "Mobile money", term: "Mobile Money", page: "https://www.jumia.com.gh/sp-mobile-money/", source: "search result",
        quote: "Mobile Money | Multiple Payment Methods on Jumia - Jumia Ghana. Mobile Money offers you multiple ways to pay" },
      { category: "Cards", term: "debit card", page: "https://www.jumia.com.gh/sp-cash-on-delivery/", source: "search result",
        quote: "allows you to make payment with Cash or with a debit card. Your rider will bring a card machine" },
      { category: "Digital wallets", term: "PayPal", page: "https://blog.example.org/ghana-shopping", source: "search result",
        quote: "Some shoppers prefer PayPal for international marketplaces, but local sites rely on mobile money" },
    ],
    ai: { used: true, error: "", note: "Payment is described as cash or card on delivery.", added_methods: 1, added_providers: 0, mode: "deep", visited: 6,
          unverified: [{ kind: "method", name: "Bank transfer (Bank transfer)", quote: "pay by bank transfer to our account" }] },
    providers: [
      { provider: "Paystack", region: "Africa", points: 4, confidence: "High",
        pages: { "https://www.jumia.com.gh/checkout/": "page code (integration)" } },
      { provider: "Flutterwave", region: "Africa", points: 1, confidence: "Low",
        pages: { "https://blog.example.org/ghana-shopping": "search result (third party)" } },
    ],
    provider_evidence: [
      { provider: "Paystack", how: "page code", page: "https://www.jumia.com.gh/checkout/", source: "company website",
        label: "page code (integration)", detail: "The page's script uses js.paystack.co" },
      { provider: "Flutterwave", how: "page text", page: "https://blog.example.org/ghana-shopping", source: "search result",
        label: "search result (third party)", term: "Flutterwave", detail: "Several Ghana shops route card payments through Flutterwave or Paystack" },
    ],
    sources: [
      { url: "https://www.jumia.com.gh/sp-cash-on-delivery/", source: "search result" },
      { url: "https://www.jumia.com.gh/sp-mobile-money/", source: "search result" },
      { url: "https://blog.example.org/ghana-shopping", source: "search result" },
    ],
    skipped: [],
  };

  const runs = [
    { id: 1, company: "Jumia Ghana", website: "https://www.jumia.com.gh/", status: "blocked", channel: "Both", methods: 4, created: sample.created },
    { id: 2, company: "SBMind Technologies", website: "https://www.sbmindtechnologies.com/", status: "ok", channel: "Undetermined", methods: 0, created: sample.created },
  ];
  const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  let settings = { max_pages: 20, use_browser: true, auto_update: true, ai_review: true, ai_minutes: 8 };

  const api = {
    app_info: async () => ({ version: "1.1.0 (preview)", data_dir: "C:\\Users\\you\\AppData\\Roaming\\TillScout" }),
    get_settings: async () => settings,
    cogni_status: async () => ({ connected: cogniOn, email: cogniOn ? "you@example.com" : "" }),
    cogni_connect: async (email) => { await wait(900); if (!email) return { ok: false, error: "Enter the email and password you use for Dwenlite Cogni." }; cogniOn = true; return { ok: true }; },
    cogni_disconnect: async () => { cogniOn = false; return { ok: true }; },
    check_update: async () => {
      await wait(900);
      return { ok: true, available: true, current: "1.1.0", version: "1.1.9", size: 160e6,
               notes: "Smoother animations, loading states and automatic updates." };
    },
    install_update: async () => {
      (async () => {
        for (let p = 0; p <= 100; p += 4) {
          await wait(90);
          window.TS.onUpdateProgress({ stage: "download", percent: p, message: "Downloading " + Math.round(1.6 * p) + " of 160 MB" });
        }
        window.TS.onUpdateProgress({ stage: "verify", percent: 100, message: "Verifying download…" });
        await wait(700);
        window.TS.onUpdateProgress({ stage: "restart", percent: 100, message: "Restarting…" });
      })();
      return { ok: true };
    },
    update_settings: async (values) => { await wait(500); settings = values; return settings; },
    find_site: async (name) => {
      await wait(1200);
      return { auto: { title: name, url: "https://www.jumia.com.gh/", domain: "jumia.com.gh" }, candidates: [], how: "search" };
    },
    search_candidates: async (name) => {
      await wait(1400);
      return [
        { title: name + " | Online Shopping for Electronics, Phones, Fashion", url: "https://www.jumia.com.gh/", domain: "jumia.com.gh" },
        { title: name + " Expand Your Horizons | Group", url: "https://www.jumia.com/", domain: "jumia.com" },
        { title: name + " Nigeria | Online Shopping", url: "https://www.jumia.com.ng/", domain: "jumia.com.ng" },
      ];
    },
    start: async () => {
      const steps = [
        ["site", "Opening https://www.jumia.com.gh/", 4, 500],
        ["pages", "Website could not be read - flagged for a manual check", 65, 1100],
        ["search", "Searching public sources for payment information", 72, 1200],
        ["score", "Matching payment terms and scoring the evidence", 90, 900],
        ["score", "Done", 100, 400],
      ];
      (async () => {
        for (const [stage, message, percent, delay] of steps) {
          await wait(delay);
          window.TS.onProgress({ stage, message, percent });
        }
        window.TS.onDone(sample);
      })();
      return { ok: true };
    },
    stop: async () => ({ ok: true }),
    history: async () => { await wait(1100); return runs; },
    get_run: async () => { await wait(1100); return sample; },
    delete_run: async () => { await wait(600); return { ok: true }; },
    export_run: async () => { await wait(1500); return { ok: true, path: "C:\\Users\\you\\Documents\\report.xlsx" }; },
    open_link: async () => ({ ok: true }),
    open_keywords: async () => ({ ok: true }),
    open_data_folder: async () => ({ ok: true }),
  };

  window.pywebview = { api };
  window.__PREVIEW__ = true;
})();
