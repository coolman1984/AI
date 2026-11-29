// Open every screen in Arabic and list the texts that are still English (no translation yet).
//   node tools/i18n/harvest.js http://localhost:PORT  > missing.txt     (server: run.py --dev)
const { chromium } = require("playwright");
(async () => {
  const base = process.argv[2] || "http://localhost:8080";
  const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 1400, height: 900 } });
  await p.setExtraHTTPHeaders({ "X-User": "ADMIN" });
  const errors = [];
  p.on("pageerror", e => errors.push(String(e)));
  await p.goto(base + "/");
  await p.evaluate(() => { localStorage.setItem("nerp_lang", "ar"); localStorage.setItem("nerp_i18n_harvest", "1"); });
  await p.reload(); await p.waitForTimeout(1500);
  const codes = await p.evaluate(() => Object.keys(App.S.screens));
  for (const c of codes) {
    const n = errors.length;
    await p.evaluate(c => { location.hash = "#/" + c; }, c);
    await p.waitForTimeout(700);
    if (errors.length > n) console.error("SCRIPT ERROR on " + c + ": " + errors.slice(n).join(" | "));
  }
  const miss = await p.evaluate(() => Array.from(window.NERP_I18N_MISSES || []));
  await p.evaluate(() => localStorage.removeItem("nerp_i18n_harvest"));
  console.log(miss.join("\n"));
  console.error(codes.length + " screens in Arabic, " + miss.length + " texts still English, " + errors.length + " script errors");
  await b.close();
  process.exit(errors.length ? 1 : 0);
})();
