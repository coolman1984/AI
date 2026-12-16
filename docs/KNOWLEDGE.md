# NERP knowledge base

What we learned while building NERP: decisions, traps in the code and the data, and how the owner
wants the work done. Read this before changing NERP; add to it in every pull request that teaches
something new (newest entries at the top of each section).

## 1. How the owner wants the work done

* **Language of replies:** simple, non-technical Egyptian Arabic; conclusion first, then a short
  logical explanation; enough meaning to decide easily.
* **Delivery:** every change goes to a pull request that is **merged automatically** (no asking).
  After the merge a zip of the whole program is delivered:
  `git archive --format=zip --prefix=NERP/ HEAD` → `NERP_vNN.zip` (version +1 each time; last
  delivered: **NERP_v70**).
* **Documentation in every pull request** (see section 5 and `CLAUDE.md`), so no knowledge is lost.
* **GitHub Actions budget is used up:** run `check_all` and the browser sweep locally and say so in
  the pull request.
* **No third-party branding:** generic names only (no company, audit firm or product names of others,
  no copied characters or logos). The program is called **NERP**.
* Commits end with the co-author / session trailer; no model names in commits or pull requests.

## 2. Decisions

| Date | Decision | Why |
|---|---|---|
| 2026-12 | Agents for the other modules (owner: "build agents for the rest of the modules"): production, quality, maintenance, finance, controlling, HR, taxes, customs, master data - one menu sub-folder and area each. Approval only runs steps that are routine and reversible or already decided by someone (convert planned orders, TECO, quality notification, maintenance orders, recurring entries, overhead / settlement, leave approval). Release of orders, usage decisions, payments, parked postings, tax filing, customs steps and master data changes stay information with a link to the screen. Taxes, customs and master data agents are information only. The month-end checklists (`fi.closing`, `co.closing`, `hr.extras.status`) are reused for the last month | One pattern for every department; nothing that needs a judgement or a second person is automated |
| 2026-12 | Agent sales (ZAUTO_SD) and Agent warehouse (ZAUTO_MM) on a shared engine `auto/core.py` (owner: "start building Agent sales & MM"). Sales: delivery, goods issue, invoice and dunning on approval; credit release (VKM1), delivery / billing blocks, incomplete orders and e-invoice sending stay information. Warehouse: component issue (261) and count documents on approval; receipts, inspection lots, count differences (MI07) and stock health are information. Cycle counting proposes at most 5 materials per storage location and day (`COUNT_PER_DAY`) because a count freezes its materials. Menu: one sub-folder per agent, the catalog maps sub-folders through `SUBMENU_AREAS` so each agent keeps its module's area | Same four-eyes rule in every department; clerks only see their own agent |
| 2026-12 | Automation module, first agent = Agent procurement (owner: "a module Automation with agents per module, starting with procurement, one click for the daily tasks"). Package `auto`, screens ZAUTO_PUR / ZAUTO_LOG, API under `/api/pur/auto/` (purchasing area). Rule: the agent only PREPARES tasks (`auto_task`, kind ACTION / INFO, payload JSON); a person approves, approval calls the same engines as the screens (create_pr, create_rfq, award, convert_to_po, followup.send). Never release (ME54N / ME29N), post, pay or MRBR - those stay information. Rule-based, no AI model needed. Each approved task in its own transaction (one failing task does not stop the others); a new run sets the still-open tasks to CLOSED | Saves the routine work of the department while keeping four-eyes control and a full trail |
| 2026-11 | Arabic / English (owner: "Arabic version keeping the English"): English stays the source language of every screen; `web/static/i18n.js` translates at display time - `App.h()` runs every text child and title / placeholder through `I18N.t()`, `register()` swaps the screen title by tcode; dictionary `web/static/i18n_ar.js` is GENERATED from `tools/i18n/ar_*.txt` (`English => Arabic`, `ar_tcodes_*` = `CODE => title`; English tcode titles are mapped automatically). Missing translation = English shown. Choice per browser (`localStorage nerp_lang`), page `dir=rtl`. Server messages, printed forms, the desktop client and the mobile page stay English for now | One code base, no second copy of 579 screens; translations grow file by file without touching screens |
| 2026-11 | Sales plan phase 1 - the database stays SQLite (stdlib-only rule): measured with `tools/qa/load.py` 10 users at once = ~80 reads + 40 postings per second, no errors, after the read lock below. A server database would need a third-party driver; revisit only when one factory needs far more than that | Same one-file install for small and medium factories |
| 2026-11 | Network server = `run.py --server` (logon forced, `--dev` refused, binds 0.0.0.0, fixed port, runs until stopped; allowed Host names = this PC's names / addresses + `--hosts`, into `MM_HOSTS`); HTTPS with stdlib `ssl` when `--cert/--key` are given (TLS 1.2+, cookie gets `Secure`); start file `tools/Start NERP Server (network).bat` uses `data/server.crt/.key` when present | Several PCs on one database without exposing a logon-free server |
| 2026-11 | Backups (`sec/backups.py`, ZBACKUP): a scheduler thread backs up once per real calendar day while NERP runs (replaces the old "first start of the day" backup in run.py); each copy is converted to journal mode DELETE (one file), read back fully (integrity_check + every table counted), then copied to the second folder (must exist, be absolute and outside the data folder). Restore test restores into a temp file, never over live data. Real wall-clock time (not the business date) because a backup belongs to the moment the file was written | A backup nobody has restored is not a backup |
| 2026-11 | Company profile (`sec/company.py`, ZCOMPANY) in `settings` (`company_*`), default = `fi.config.BUTXT`; forms read it per render (thread-local), also audit pack, tax review sheet, org statement and `/api/fi/meta`. Passwords: not containing the user name, >= 4 different characters, expire after `PW_DAYS` = 90 (business date) -> must_change at logon | Real company name on real documents; minimum password hygiene |
| 2026-11 | Customs is its own module (owner's wish): top menu "Customs & Clearance" -> area CU (`sec.config.MENU_AREAS`), `/api/customs/` -> CU, role CUSTOMS_CLERK (+ ZIMP*, ZSD_EXPORT), demo user CUS1; ZCUS_IMP / ZCUS_EXP are ZCUS with a fixed direction; the import file screens appear in both Procurement and Customs (a tcode may belong to several areas) | One place for the customs team with its own authorization |
| 2026-11 | Temporary admission (`customs/ta.py`): regime TA on the import declaration; no posting at the guarantee step (duty / VAT stored per line only); balances open at the release, deadline = release + `ta_months` (12, setting - VERIFY with the broker, extensions exist); discharge at the release of an export declaration by exploding the exported products' BOM (multi-level, scrap % included) down to the TA materials, earliest deadline first, only balances released on or before the export day; the rest can be cleared for home use (duty into the import file, VAT code VI). BOM = estimate of the official input/output standards | Exporters save duty and VAT on imported inputs without a separate spreadsheet |
| 2026-11 | Customs (`customs` package, ZCUS): an import declaration needs an import file (ZIMP01) so the duty flows through the existing import costs and landed cost (ZIMP_LAND) - no second costing path; import VAT gets its own tax code VI (input, 154000) and VAT return line 4a; customs value = CIF x customs rate (system rate unless entered); the ACID number (19 digits) is required before any further import step; steps only forward, never future-dated; tariff rates, free days (4) and storage per day are user settings - the demo values are examples, VERIFY with a broker | Customs inside the purchase cost and the VAT return, not a separate island |
| 2026-11 | Tiles in boxes / pallets (`tile/pack.py`): order items of tile products are rounded UP to full boxes when the order is created (`sd.order._add_item`, not for returns / credit / debit memos; VA02 quantity changes are not rounded); BOX / PAL entered in the item field "unit"; gross weight = m2 x kg/m2 + 0.6 kg per carton + 25 kg per pallet | Customers get full boxes; the warehouse ships boxes |
| 2026-11 | Export (`tile/export.py`, ZSD_EXPORT): export = channel 20 or a customer outside Egypt; forms PACKLIST and ORIGIN (data sheet for the chamber of commerce / preferential certificate - not the certificate itself); HS 6907.21 / .22 / .23 from the ISO group - VERIFY with the customs broker; the takeover MATERIAL object now extends an existing material by a new plant / sales area line | Export documents from the delivery, no retyping |
| 2026-11 | Ceramics (`tile` package): lots are a sub-ledger next to MM stock (MM keeps quantities per material / bin; a lot = shade + caliber of one sorting) instead of batch management in the posting engine - no change to the posting logic or the standard demo; the goods issue of a delivery calls `tile.lots.on_goods_issue` (no-op without tile products) and refuses a shade / caliber mix; `reconcile` shows lots = stock | Shade-consistent deliveries without the risk of rebuilding inventory posting |
| 2026-11 | Grade 1 = GR 101 on the order, grade 2 = 501 into its own material at its price (offset 399990, a simplification - grade 2 is not a by-product of the order in CO), grade 3 / broken = scrap quantity in the sorting only; first choice = grade 1 / all sorted | Grade 2 has its own price list |
| 2026-11 | Lab limits = ISO 13006 groups by water absorption (BIa ≤ 0.5 %, BIb ≤ 3, BIIa ≤ 6, BIIb ≤ 10, BIII > 10) with minimum breaking strength 1300 / 1100 / 1000 / 800 / 600 N, planarity 0.5 %, size 0.6 %: defaults from general knowledge of the standard - VERIFY against the certified standard | Honest about what was not checked |
| 2026-11 | Energy per m2 = daily meter difference ÷ m2 sorted that day (grade 1 + 2); idle days count in cost but not per m2; "high" = more than 10 % above the average of the 28 days before; demo gas 8.50 EGP/m3 and power 2.34 EGP/kWh are illustrative tariffs | Gas is the biggest variable cost in tiles |
| 2026-11 | Ceramic factory demo (`mm/demo_ceramic.py`, `run.py --demo ceramic`): a separate, on-demand demo instead of changing the standard demo (~270 tests depend on it); master data and opening balances go through the ZIMPORT takeover objects (tests the go-live path), this month's business through the engines (`mm/demo_ceramic_ops.py`); equity is the plug that brings 399999 to zero; profile of the largest Egyptian tile makers with generic names; its Excel workbook is generated from the same rows | Realistic industry data without breaking the standard demo, and a real test of the takeover |
| 2026-11 | Exchange rates in the morning briefing (`notify.engine.fx_text`): main currencies + those with rates in use (max 6 lines), change vs previous rate, flags for old rates, currencies used without a rate and a failed CBE update today; shown to everybody (rates are public) | The owner sees the dollar every morning |
| 2026-11 | Central bank rates (`fi/cbe.py`): tolerant HTML reader (rows with a known currency name EN / AR + numbers; no CSS classes), mid = (buy + sell) / 2, per 100 from the name, page date (never future), safety limit on jumps, daily run in the notify scheduler thread with 15-minute retry; the CBE site could NOT be reached from the build environment, so the reader was built from the usual table layout and is configurable | Rates without manual typing, safe against wrong reads |
| 2026-11 | Exchange rates for all currencies (ZFX, `fi/currency.py`): ISO 4217 currency master; rates still stored EGP per 1 unit x 100000 in `exch_rate` (postings unchanged); weak currencies entered per 100 / 1,000 (factor) and divided on save; OB08 validates against the master and refuses EGP; demo rates are illustrative, not market data | One place for every currency without touching the posting logic |
| 2026-11 | HR: positive time recording (`hr/time.py`), talent (`hr/talent.py`), analytics (`hr/analytics.py`); Labour Law 14/2025 values as configurable defaults (15 / 21 / 30 / 45 leave days, 7 casual, 3 months notice, 7-day overtime notice) from secondary sources - marked VERIFY; settlement is an estimate, dismissal compensation shown as contingent | Close the HR gap with rules HR can change |
| 2026-11 | GMES (mes package): own design after ISA-95 / MESA-11 (no third-party GMES copied); serial = 1 unit; stations perform (line, operation) of the routing; operator certification from HR skills (`hr_skill` / `hr_qual`, owned by HR); FPY from first attempts, RTY = product, DPMO with station opportunities; confirmation to the order per operation = units passed - already confirmed (manual CO11N counts too) | Close the production-tracking gap without double counting |
| 2026-11 | What-If in the Copilot: tool `what_if` (area CO) for the AI; basic mode reads levers from the question (`agent._whatif_args`: one number per clause, keyword → lever, "down" words make it negative); "لو سمحت" is not a what-if | Ask in plain words, no screen needed |
| 2026-11 | What-If simulator (ZWHATIF): own generic design (the TV-show app the owner mentioned could not be verified and must not be copied); model = year so far from the financial statements, annualised; every lever linear so the goal seek is exact; dollar moves imported share (foreign vendors / payables) and export share (account 800100) | A decision tool on real figures, no copying |
| 2026-11 | The morning briefing ends with the daily review (yesterday's before 4 pm, allowed modules only); module texts say "today", so the briefing replaces it with "yesterday"; a review error never stops the briefing | One message with figures and an opinion |
| 2026-11 | Generated reference docs (screens, API, error codes, tests, change log) + `check_all` fails when stale | Docs can never drift from the code |
| 2026-11 | Copilot and daily review in Arabic **and** English (switch remembered per browser); answers follow the question's language | Foreign managers / customers |
| 2026-11 | Daily review (ZDAY): "normal" = average working day (Friday off) of the last 28 days; a problem always means "needs attention"; before 4 pm show yesterday | A fair opinion: the day must be over, rare events are not "bad" |
| 2026-11 | WhatsApp "auto" mode: free text, fall back to an approved template on Meta error 131047 (outside the 24-hour window) | The daily briefing must arrive every day on any normal mobile number |
| 2026-11 | External audit area follows the Egyptian Accounting Standards (EAS) and Egyptian Standards on Auditing (ISA numbering); unconfirmed EAS numbers marked "verify" | Correct references for Egyptian audit firms; honest about what was not confirmed |
| 2026-11 | Auditor proposes adjustments, only an FI user posts them (document type SA, tcode ZAUD_AJE) | Segregation of duties |
| 2026-11 | AI assistant: Claude API via stdlib `urllib`, read-only tools with the user's authorizations, basic mode without internet | Works offline; never changes data |
| 2026-11 | Notifications scheduler runs as a thread started in `run.py` | No extra service to install |

## 3. Traps in the code (read before you touch these)

* **Agent taxes:** the tax calendar marks every month since January as overdue when NERP started later
  (returns filed outside NERP) - the agent only lists overdue returns of the last 120 days.
* **Agent HR:** rejecting a leave task in the agent does NOT reject the leave request (it stays open for
  the manager in ZLEAVE, who must give a reason) - only approval is automated.
* **Translations of agent texts:** some English words already had a translation elsewhere ("Temporary
  admission" = السماح المؤقت, "Quality notifications" = إشعارات الجودة); a second line with another
  Arabic text silently changes the older screens - check for duplicate keys before adding.
* **Automation agents (`auto/core.py`):** `decide()` refuses a task that belongs to another agent (ZA 004) -
  otherwise a sales clerk could run a purchasing task through `/api/sd/auto/decide` and skip the PUR
  authorization. Cycle counting must stay limited per day: proposing every material at once would freeze
  the whole warehouse until the counts are posted. Engine return values differ (`billing.create` = dict,
  `inventory.create` = document number string) - check before using them in a result text.

* **Agent procurement screen:** a text built with a number inside (`Run ${n} task(s) ...`) is never translated -
  `I18N.t()` looks up the whole string. Keep the sentence fixed and show the number in the title (found while
  recording the Agent procurement video: the approval question was English in the Arabic screen).

* **Agent procurement (`auto/procurement.py`):** texts stored on a task (`what`, `why`, fact labels) must be
  FIXED English strings - the screen translates them; put numbers and codes only in the fact values.
  Above `QUOTATION_LIMIT` a purchase order needs an RFQ award with `QUOTATION_MIN` quotations, so the agent
  proposes a request for quotation instead of a requisition / PO there (else approval would fail with ME 394).
  The "Waiting for release" information of requisitions uses the valuation price of the requisition, not
  the info record price (in the ceramic demo ink is 17.90 in the info record but valued much higher).

* **`_pay_out()` in `web/hr_api.py` converts a dict to EGP in place.** Read any cent value you still
  need (e.g. the net pay for the message) before calling it, and pass a copy (`dict(...)`). Found while
  recording the HR training video: the payroll message showed the net pay 100x too small (test H2R-04).

* **i18n:** a text is translated only when it reaches the DOM through `App.h()` (or `I18N.frame` for
  index.html). Text set with `textContent` / `innerHTML` stays English - use `h()` or `I18N.t()`. The lookup
  is exact (plus a trailing ":" / "." / "*" and "(...)"); texts built with numbers inside
  ("13 items") need their own entry per pattern or stay English. After editing `tools/i18n/ar_*.txt` run
  `python tools/i18n/build_ar.py` - `tests/test_i18n.py` fails on a stale `i18n_ar.js`.
* **RTL:** the menu uses `paddingInlineStart` (not paddingLeft); numbers / codes / KPI values get
  `direction: ltr` in `app.css` ([dir=rtl] rules) so "2.86 M" does not turn into "M 2.86".

* **Python sqlite3 + threads = convoy.** sqlite3 releases the interpreter lock for every row it steps;
  with several server threads reading at once a 20 ms list took 1-7 s (measured: 4 threads, pure
  `fetchall`, 12 ms -> 1.2 s; 4 processes stayed at 6 ms). Fix in `mm/db.py`: the connection class runs
  every `SELECT` under one process-wide `READ_LOCK` and returns the rows already read (`_Rows`).
  Writes never take that lock (they can wait inside SQLite for another writer; WAL reads never wait),
  so it cannot deadlock. Do not iterate a cursor lazily expecting streaming - SELECTs are materialised.
* Backup files must be journal mode DELETE: a copy made with `src.backup()` keeps WAL mode and leaves
  `-wal` / `-shm` files next to it as soon as anything opens it.

* **Role table** key column is `name` (not `role`); user-role table is `usr_role (bname, role)`.
* **Reconciliation accounts** (customers 140000, vendors 160000/161000, down payments 164000/170000,
  assets) cannot be posted directly by `fi.document.write` (F5 562). Use the adjustment accounts
  (140099, 161099) or post through the customer / vendor / asset.
* **P&L accounts need a CO object** (KI 235): pass `kostl` (cost center, e.g. 4100) or an order, unless
  `default_aa` has a default for the cost element.
* Fixed asset values from `fi.aa.values`: accumulated depreciation is **negative** -
  `cost + depreciation = net book value`. Asset text column is `txt`.
* `fi.reports.statements(...)["result"]` is signed: an extra expense makes it **more negative**.
* `pm_notif.created` is the date the record was created (seed date); the breakdown day is `start`.
* `po_header.erdat` is a timestamp of the seed run; use `bedat` for the order date.
* `hr_overtime.hours` and confirmation quantities are in **milli** (6000 = 6 hours).
* Billing value of a day: `billing` with `cancelled=0` and `vbtyp IN ('M','O','P')` (credit memos 'O'
  are already negative; 'N' = cancellation document, excluded).
* An API request object in tools/tests may not have `_auth_on`: use `getattr(req, "_auth_on", None)`.
* The fuzz test posts junk to every route: ids must go through `parse_int`, never `int()`.
* Server threads: per-request state (e.g. the language of the daily review, the "day not over" flag) is
  kept in `threading.local()`, never in a module-level dict.
* The aging report code is **S_ALR_87012168** (customers); S_ALR_87012178 does not exist.
* Mixed Arabic + English text in one label renders garbled in RTL/LTR layouts - use one language per
  label or isolate with `dir`.
* Meta WhatsApp templates: parameters may not contain line breaks, tabs or 5+ spaces; the body may
  not start or end with a variable; names are `a-z0-9_`.

## 4. Traps in the demo data

* Once an expense account is a cost element, every posting on it needs a CO object: automatic postings without one (MI07 inventory differences 233000, scrapping 410000, bank charges 479000) are refused with KI 235 unless the cost element has a default cost center (OKB9). The COSTELEM object therefore has a column `kostl` (default cost center); the ceramic demo sets 233000 -> 4100, 410000 -> 4400, 479000 -> 9100 (found right after the COSTELEM fix: MI07 in the ceramic factory failed).
* Cost elements are master data of controlling, not of the G/L: a company loaded only through ZIMPORT had none, so a goods issue to a cost center (201), the material of production orders (261) and the payroll were posted in the G/L with a cost center but never reached KSB1 / order costs (found while recording the ceramic tutorial: 201 to the lab 4800 showed nothing in KSB1). Fix: takeover object COSTELEM (sheet "F7 Cost elements" of NERP_4_Finance) and the ceramic demo loads the primary ones of `co.seed.STANDARD_CE`. A new company must load F7 before its first posting - postings made earlier do not reach controlling afterwards.
* Process catalog ids (`qa/catalog.py`) must be unique - P2P-34 was used twice for a while (ceramic demo moved to P2P-35); check with `grep -o '("[A-Z0-9]*-[0-9]*"' qa/catalog.py | sort | uniq -d`.
* `tools/docs/build_docs.py` collects error codes only from files git already tracks: after adding a new package run `git add` first, then build_docs (otherwise check_all says ERROR_CODES.md is out of date).
* Lots of goods already in stock at go-live must be created with `tile.lots.opening_lot` (the demo does it), otherwise the goods issue finds no lot. Returns (651) and GI reversals do not give m2 back to a lot yet - correct with a new opening lot.
* With the test clock (2026-11-09) all demo sortings fall on the same day (dates are capped at today); the energy "high day" test therefore builds its own days.
* Ceramic demo: only the payment terms 0001 / NT30 / NT60 / Z210 exist and only the countries in `md.config.COUNTRIES` (ES, JO, IQ, LY, KW were added); unit **M2** was added for tiles. Semi-finished and finished goods need `plant.beskz = E`, otherwise "procured externally - no production order". Production orders need plan activity prices (KP26) for the month - the demo plans them for this and next month. Export customers use distribution channel 10 (the takeover material sheet has one sales view per row). Exchange rates (USD, EUR ...) are saved from the go-live date; they are not part of the Excel workbook.

* Demo QM parts must be posted in the **current month** (the CO period of earlier months is closed).
* The demo breakdown is dated before the PP sample month (otherwise the OEE test changes).
* October payroll run is released but **not posted** → payroll vs ledger shows a 740k difference; the
  audit analytics explain it ("payroll run not posted yet"). This is intended.
* Demo GMES: order 1000004 has 30 serials, 21 finished, 1 scrapped, 1 in repair; bookings on the last 3 days (none today), so the cockpit for today shows 0 output - use the day before. The demo line plan is only added where none exists (`INSERT OR IGNORE`), otherwise the ZPP_BOARD tests change.
* Tests set `NERP_NO_NETWORK=1` (tests/fixture.py): network calls (central bank) fail at once instead of reaching the internet - the fuzz test posts to every route, including "update from the central bank".
* If the CBE changes its page and no rates are found, the log says "No exchange rate table found": open the page in a browser, check the address in the settings, or paste the rates in "Enter many rates".
* Exchange rates are stored per 1 unit with 5 decimals: a very weak currency (e.g. IDR, VND) keeps about 3 significant digits per unit - always enter them per 1,000 (factor), never per unit.
* Employees with `time_rec = 0` (management by default) are not evaluated by the time clock - otherwise every manager shows as absent. Demo: only the factory staff 10003-10017 clock in.
* Time evaluation keeps `ot_posted` when a day is evaluated again, so approved overtime is never paid twice.
* `pp.order.confirm` checks the operation sequence: confirm earlier operations before later ones.
* The demo P&L is a loss and material cost exceeds sales → the What-If shows "no break-even" and the goal seek for profit 0 needs > +200 % price (out of range). Intended for the demo; real data differs.
* The demo has 21 overdue tax returns → Taxes are "needs attention" in the daily review. Intended.
* Journal entry testing flags 6 of 324 documents in the demo (weekend / round / large flags apply to
  manual entries only, otherwise almost everything is flagged).

## 5. Documentation map (keep it current)

| File | What | Updated |
|---|---|---|
| `README.md` | User-facing features, how to start, one section per area | By hand, every user-facing change |
| `docs/ARCHITECTURE.md` | Layers, packages, the feature pattern, authorization, quality gate | By hand, when the structure changes |
| `docs/KNOWLEDGE.md` | This page | By hand, whenever something was learned or decided |
| `docs/GUIDE_AR.md` | دليل سريع بالعربي لصاحب الشركة والمستخدمين | By hand, every user-facing change |
| `docs/SCREENS.md`, `API.md`, `ERROR_CODES.md`, `TESTS.md` | Reference lists | **Generated**: `python tools/docs/build_docs.py` (checked by `check_all`) |
| `docs/CHANGELOG.md` | Merged pull requests | **Generated** from git history |
| `docs/ENGINEERING_REVIEW.md`, `FIX_PLAN.md`, `FIX_STATUS.md` | The 2026 engineering review and its fix plan | Historical |
