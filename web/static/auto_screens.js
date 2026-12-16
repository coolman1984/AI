/* NERP - Automation: Agent procurement. One button prepares the daily purchasing work
   (ZAUTO_PUR), a person approves or rejects every task; the history of runs and decisions
   (ZAUTO_LOG). The agent never releases, posts, pays or sends by itself. */
"use strict";
(() => {
const { h, api, msg, run, confirmBox, ask, field, inp, alv, register, go, toolbar, fmtAmt } = App;
const panel = (title, ...body) => h("div.panel", null, title ? h("h2", null, title) : null, h("div.panel-body", null, ...body));
const note = t => h("div.note", null, t);
const badge = (t, cls) => h("span.badge" + (cls ? "." + cls : ""), null, t);
const kpi = (l, v, s, cls) => h("div.kpi", null, h("div.k", null, l), h("div.v" + (cls ? "." + cls : ""), null, v), s ? h("div.s", null, s) : null);
const ST = { OPEN: "Q", DONE: "U", REJECTED: "", FAILED: "B", CLOSED: "" };
const facts = t => h("div.auto-facts", null, t.facts.map(([l, v]) => h("div", null, h("span.auto-l", null, l), ": ", String(v))));

// ------------------------------------------------------------------ ZAUTO_PUR
register("ZAUTO_PUR", { title: "Agent procurement - today's tasks", async render(app) {
  const werks = inp({ value: "1000", w: "s", upper: true }), out = h("div");
  let picks = new Set(), data = null;
  app.append(panel(null, field("Plant", werks),
    note("Press 'Run the agent': it checks stock, requisitions, quotations, purchase orders, deliveries and invoices "
      + "and prepares today's work. You approve or reject every task - the agent never releases, posts, pays or sends by itself.")), out);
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
    if (!d.tasks.length) out.append(note("Nothing to do today - stock, orders, deliveries and invoices are in order."));
    for (const [step, text] of d.steps) {
      const rows = d.tasks.filter(t => t.step === step);
      if (!rows.length) continue;
      const n = rows.filter(t => t.kind === "ACTION" && t.status === "OPEN").length;
      out.append(alv({ rows, title: `${I18N.t(text)} (${rows.length})`, exportName: "agent_" + step,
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
  const load = async () => { const d = await run(() => api("/api/pur/auto/today")); if (d) draw(d); };
  const decide = async approve => {
    if (!picks.size) return msg("E", "Select the tasks first (tick 'Approve')");
    let reason = "";
    if (approve) {
      if (!await confirmBox(`${I18N.t("Approve tasks")}: ${picks.size}`, "Run the selected tasks now? Requisitions, requests for "
        + "quotation, purchase orders and reminder letters are created in your name.", "Approve")) return;
    } else {
      const r = await ask("Reject tasks", [{ name: "reason", label: "Reason (optional)" }]); if (!r) return; reason = r.reason;
    }
    const r = await run(() => api("/api/pur/auto/decide", { ids: [...picks], approve, reason })); if (!r) return;
    msg(r.results.some(x => x.status === "FAILED") ? "W" : "S", r.message);
    await load();
  };
  toolbar([
    { label: "Run the agent", key: "F8", primary: true, onClick: async () => {
      const d = await run(() => api("/api/pur/auto/run", { werks: werks.value.trim().toUpperCase() })); if (!d) return;
      msg("S", `${d.run.actions} task(s) to approve, ${d.run.infos} for information`); draw(d); } },
    { label: "Approve selected", onClick: () => decide(true) },
    { label: "Reject selected", onClick: () => decide(false) },
    { label: "Select all", onClick: () => { out.querySelectorAll("input[data-task]").forEach(cb => { cb.checked = true; picks.add(+cb.dataset.task); }); } },
    { label: "History", onClick: () => go("ZAUTO_LOG") }]);
  load();
} });

// ------------------------------------------------------------------ ZAUTO_LOG
register("ZAUTO_LOG", { title: "Agent procurement - history", async render(app) {
  const d = await run(() => api("/api/pur/auto/log")); if (!d) return;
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
  toolbar([{ label: "Today's tasks", primary: true, onClick: () => go("ZAUTO_PUR") }]);
} });
})();
