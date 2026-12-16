/* NERP - Automation: one agent per module (procurement ZAUTO_PUR, sales ZAUTO_SD, warehouse ZAUTO_MM).
   One button prepares the daily work, a person approves or rejects every task; the history of runs
   and decisions (ZAUTO_LOG, ZAUTO_SD_LOG, ZAUTO_MM_LOG). An agent never releases, pays or sends by itself.
   The texts below are fixed sentences, so that the translation finds them. */
"use strict";
(() => {
const { h, api, msg, run, confirmBox, ask, field, inp, alv, register, go, toolbar, fmtAmt } = App;
const panel = (title, ...body) => h("div.panel", null, title ? h("h2", null, title) : null, h("div.panel-body", null, ...body));
const note = t => h("div.note", null, t);
const badge = (t, cls) => h("span.badge" + (cls ? "." + cls : ""), null, t);
const kpi = (l, v, s, cls) => h("div.kpi", null, h("div.k", null, l), h("div.v" + (cls ? "." + cls : ""), null, v), s ? h("div.s", null, s) : null);
const ST = { OPEN: "Q", DONE: "U", REJECTED: "", FAILED: "B", CLOSED: "" };
const facts = t => h("div.auto-facts", null, t.facts.map(([l, v]) => h("div", null, h("span.auto-l", null, l), ": ", String(v))));

const AGENTS = [
  { tcode: "ZAUTO_PUR", log: "ZAUTO_LOG", base: "/api/pur/auto", name: "Agent procurement",
    intro: "Press 'Run the agent': it checks stock, requisitions, quotations, purchase orders, deliveries and invoices "
      + "and prepares today's work. You approve or reject every task - the agent never releases, posts, pays or sends by itself.",
    empty: "Nothing to do today - stock, orders, deliveries and invoices are in order.",
    confirm: "Run the selected tasks now? Requisitions, requests for quotation, purchase orders and reminder letters are created in your name." },
  { tcode: "ZAUTO_SD", log: "ZAUTO_SD_LOG", base: "/api/sd/auto", name: "Agent sales",
    intro: "Press 'Run the agent': it checks the sales orders due for delivery, the goods issues, the billing due list, "
      + "the quotations and the overdue customers and prepares today's work. You approve or reject every task - "
      + "the agent never releases credit, sends invoices or changes prices by itself.",
    empty: "Nothing to do today - orders, deliveries, invoices and customers are in order.",
    confirm: "Run the selected tasks now? Deliveries, goods issues, invoices and dunning letters are created in your name." },
  { tcode: "ZAUTO_MM", log: "ZAUTO_MM_LOG", base: "/api/wm/auto", name: "Agent warehouse",
    intro: "Press 'Run the agent': it checks the expected receipts, the quality inspections, the components for production, "
      + "the cycle counts and the stock health and prepares today's work. You approve or reject every task - "
      + "the agent never posts count differences or moves blocked stock by itself.",
    empty: "Nothing to do today - receipts, production supply, counts and stock are in order.",
    confirm: "Run the selected tasks now? Component issues to production and count documents are created in your name." },
  { tcode: "ZAUTO_PP", log: "ZAUTO_PP_LOG", base: "/api/pp/auto", name: "Agent production",
    intro: "Press 'Run the agent': it checks the planned orders that must start, the production orders waiting for "
      + "release or past their finish date and the fully delivered orders. You approve or reject every task - "
      + "the agent never releases an order or confirms work by itself.",
    empty: "Nothing to do today - planned and production orders are in order.",
    confirm: "Run the selected tasks now? Production orders are created or closed in your name." },
  { tcode: "ZAUTO_QM", log: "ZAUTO_QM_LOG", base: "/api/qm/auto", name: "Agent quality",
    intro: "Press 'Run the agent': it checks the inspection lots, the rejected goods, the open quality notifications "
      + "and the vendor quality. You approve or reject every task - the usage decision always stays with the inspector.",
    empty: "Nothing to do today - inspections and complaints are in order.",
    confirm: "Run the selected tasks now? Quality notifications are created in your name." },
  { tcode: "ZAUTO_PM", log: "ZAUTO_PM_LOG", base: "/api/pm/auto", name: "Agent maintenance",
    intro: "Press 'Run the agent': it checks the preventive plans that fall due, the requests and breakdowns without "
      + "an order and the overdue maintenance orders. You approve or reject every task - the technicians still "
      + "confirm and complete the work.",
    empty: "Nothing to do today - plans, requests and orders are in order.",
    confirm: "Run the selected tasks now? Maintenance orders are created in your name." },
  { tcode: "ZAUTO_FI", log: "ZAUTO_FI_LOG", base: "/api/fi/auto", name: "Agent finance",
    intro: "Press 'Run the agent': it checks the month-end closing of the last month, the recurring entries, the parked "
      + "documents, the cheques and the vendor invoices due this week. You approve or reject every task - the agent "
      + "never posts parked documents and never pays.",
    empty: "Nothing to do today - closing, cheques and payments are in order.",
    confirm: "Run the selected tasks now? The recurring entries are posted in your name." },
  { tcode: "ZAUTO_CO", log: "ZAUTO_CO_LOG", base: "/api/co/auto", name: "Agent controlling",
    intro: "Press 'Run the agent': it checks the cost accounting month-end of the last month and the budgets that are "
      + "nearly used up. You approve or reject every task - allocations, variances and the period lock stay with the controller.",
    empty: "Nothing to do today - month-end and budgets are in order.",
    confirm: "Run the selected tasks now? The overhead and the order settlement are posted in your name." },
  { tcode: "ZAUTO_HR", log: "ZAUTO_HR_LOG", base: "/api/hr/auto", name: "Agent HR",
    intro: "Press 'Run the agent': it checks the leave requests, the people events of the next 30 days and the payroll "
      + "month-end. You approve or reject every task - salaries, contracts and terminations stay with HR.",
    empty: "Nothing to do today - leave, contracts and payroll are in order.",
    confirm: "Run the selected tasks now? The leave requests are approved in your name." },
  { tcode: "ZAUTO_TAX", log: "ZAUTO_TAX_LOG", base: "/api/tax/auto", name: "Agent taxes",
    intro: "Press 'Run the agent': it checks the invoices not yet sent to the tax authority or rejected by it and the "
      + "tax returns that are overdue or due soon. Information only - sending and filing stay with the accountant.",
    empty: "Nothing to do today - e-invoices and tax returns are in order.",
    confirm: "Run the selected tasks now?" },
  { tcode: "ZAUTO_CU", log: "ZAUTO_CU_LOG", base: "/api/customs/auto", name: "Agent customs",
    intro: "Press 'Run the agent': it checks the open import and export declarations and the temporary admission "
      + "balances that expire. Information only - the broker steps and the duties stay with the customs clerk.",
    empty: "Nothing to do today - declarations and temporary admission are in order.",
    confirm: "Run the selected tasks now?" },
  { tcode: "ZAUTO_MD", log: "ZAUTO_MD_LOG", base: "/api/md/auto", name: "Agent master data",
    intro: "Press 'Run the agent': it checks materials, customers and vendors for missing or risky data and possible "
      + "duplicates. Information only - the data owner corrects the record.",
    empty: "Nothing to do today - the master data is in order.",
    confirm: "Run the selected tasks now?" }];

for (const A of AGENTS) {
// ------------------------------------------------------------------ today's tasks
register(A.tcode, { title: A.name + " - today's tasks", async render(app) {
  const werks = inp({ value: "1000", w: "s", upper: true }), out = h("div");
  let picks = new Set(), data = null;
  app.append(panel(null, field("Plant", werks),
    note(A.intro)), out);
  const draw = d => {
    data = d; out.innerHTML = ""; picks = new Set();
    if (!d.run) { out.append(note("The agent has not run yet - press 'Run the agent'.")); return; }
    const open = d.tasks.filter(t => t.kind === "ACTION" && t.status === "OPEN");
    const done = d.tasks.filter(t => t.kind === "ACTION" && t.status === "DONE");
    out.append(h("div.kpis", null,
      kpi("Waiting for you", open.length, fmtAmt(open.reduce((a, t) => a + t.value, 0)) + " EGP", open.length ? "neg" : "pos"),
      kpi("Done", done.length, fmtAmt(done.reduce((a, t) => a + t.value, 0)) + " EGP", "pos"),
      kpi("For your information", d.tasks.filter(t => t.kind === "INFO").length, "no approval needed"),
      kpi("Last run", d.run.day, `${d.run.usnam} · ${(d.run.ts || "").slice(11, 16)} · ${d.run.werks}`)));
    if (!d.tasks.length) out.append(note(A.empty));
    for (const [step, text] of d.steps) {
      const rows = d.tasks.filter(t => t.step === step);
      if (!rows.length) continue;
      const n = rows.filter(t => t.kind === "ACTION" && t.status === "OPEN").length;
      out.append(alv({ rows, title: `${I18N.t(text)} (${rows.length})`, exportName: "agent_" + A.tcode.slice(6).toLowerCase() + "_" + step,
        rowClass: t => t.kind === "INFO" ? ".auto-info" : "",
        columns: [
          { key: "pick", label: n ? "Approve" : "", render: t => {
            if (t.kind !== "ACTION" || t.status !== "OPEN") return "";
            const cb = h("input", { type: "checkbox", "aria-label": "Select" }); cb.dataset.task = t.id;
            cb.addEventListener("change", () => cb.checked ? picks.add(t.id) : picks.delete(t.id)); return cb; } },
          { key: "what", label: "Task", render: t => h("div", null, h("b", null, t.what), h("div.auto-why", null, t.why || "")) },
          { key: "obj", label: "Object" }, { key: "obj_text", label: "Name" },
          { key: "value", label: "Value", type: "amt" },
          { key: "facts", label: "Details", render: facts },
          { key: "status", label: "Status", render: t => h("div", null, t.kind === "INFO" ? badge("Information", "S") : badge(d.status[t.status] || t.status, ST[t.status]),
            t.result ? h("div.auto-why", null, t.result) : null) },
          { key: "tcode", label: "Screen", render: t => t.tcode ? h("a", { href: "#", on: { click: e => { e.preventDefault(); go(t.tcode, t.tid ? { id: t.tid } : undefined); } } }, t.tcode) : "" }] }));
    }
  };
  const load = async () => { const d = await run(() => api(A.base + "/today")); if (d) draw(d); };
  const decide = async approve => {
    if (!picks.size) return msg("E", "Select the tasks first (tick 'Approve')");
    let reason = "";
    if (approve) {
      if (!await confirmBox(`${I18N.t("Approve tasks")}: ${picks.size}`, A.confirm, "Approve")) return;
    } else {
      const r = await ask("Reject tasks", [{ name: "reason", label: "Reason (optional)" }]); if (!r) return; reason = r.reason;
    }
    const r = await run(() => api(A.base + "/decide", { ids: [...picks], approve, reason })); if (!r) return;
    msg(r.results.some(x => x.status === "FAILED") ? "W" : "S", r.message);
    await load();
  };
  toolbar([
    { label: "Run the agent", key: "F8", primary: true, onClick: async () => {
      const d = await run(() => api(A.base + "/run", { werks: werks.value.trim().toUpperCase() })); if (!d) return;
      msg("S", `${d.run.actions} task(s) to approve, ${d.run.infos} for information`); draw(d); } },
    { label: "Approve selected", onClick: () => decide(true) },
    { label: "Reject selected", onClick: () => decide(false) },
    { label: "Select all", onClick: () => { out.querySelectorAll("input[data-task]").forEach(cb => { cb.checked = true; picks.add(+cb.dataset.task); }); } },
    { label: "History", onClick: () => go(A.log) }]);
  load();
} });

// ------------------------------------------------------------------ history
register(A.log, { title: A.name + " - history", async render(app) {
  const d = await run(() => api(A.base + "/log")); if (!d) return;
  app.append(note("Every run of the agent and every decision: who approved or rejected what, and what was created."),
    alv({ rows: d.runs, title: "Runs", exportName: "agent_runs", emptyText: "The agent has not run yet", columns: [
      { key: "id", label: "Run", type: "int" }, { key: "day", label: "Date", type: "date" }, { key: "usnam", label: "User" },
      { key: "werks", label: "Plant" }, { key: "actions", label: "Tasks", type: "int", sum: true },
      { key: "infos", label: "Information", type: "int", sum: true }, { key: "done", label: "Done", type: "int", sum: true },
      { key: "rejected", label: "Rejected", type: "int", sum: true }, { key: "failed", label: "Not possible", type: "int", sum: true },
      { key: "closed", label: "Not decided", type: "int", sum: true }, { key: "value_done", label: "Value done", type: "amt", sum: true }] }),
    alv({ rows: d.decisions, title: "Decisions", exportName: "agent_decisions", emptyText: "No decisions yet", columns: [
      { key: "decided_ts", label: "Time" }, { key: "decided_by", label: "User" },
      { key: "status", label: "Decision", render: t => badge(d.status[t.status] || t.status, ST[t.status]) },
      { key: "what", label: "Task" }, { key: "obj", label: "Object" }, { key: "obj_text", label: "Name" },
      { key: "value", label: "Value", type: "amt", sum: true }, { key: "result", label: "Result" }] }));
  toolbar([{ label: "Today's tasks", primary: true, onClick: () => go(A.tcode) }]);
} });
}
})();
