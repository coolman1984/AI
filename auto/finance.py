"""Agent finance (ZAUTO_FI): the month-end checklist of the last month, recurring entries, parked
documents, cheques that fall due and vendor invoices to pay this week. On approval it posts the
recurring entries; it never posts parked documents (four eyes) and never pays (F110)."""
import sys

from fi import cheque, closing, parked, recurring

from . import core

AGENT = "FI"
STEPS = (("CLS", "Month-end closing"), ("REC", "Recurring entries"), ("PRK", "Parked documents"),
         ("CHQ", "Cheques"), ("PAY", "Vendor payments"))
TOP = 12


class Run(core.Run):
    def scan(self):
        c = self.conn
        y, m = core.prev_period(self.day)
        core.closing_steps(self, "CLS", closing.status(c, y, m), "Month-end step not done yet")
        y, m = int(self.day[:4]), int(self.day[5:7])
        try:
            t = recurring.run(c, y, m, "AGENT", test=True)
        except core.MMError:
            t = {"docs": []}
        if t["docs"]:
            per = "%02d/%04d" % (m, y)
            self.add("REC", "ACTION", "Post the recurring entries of the month", per, "", 0,
                     "Rent, insurance and other fixed entries due this month",
                     [(d["text"], d["budat"]) for d in t["docs"]], {"do": "recurring", "gjahr": y, "perio": m},
                     "F.14", "")
        for d in parked.listing(c, "P"):
            self.add("PRK", "INFO", "Parked document waiting for posting", str(d["id"]), d["bktxt"] or "",
                     d["amount"] or 0, "A second person checks and posts it (FBV0)",
                     [("Parked by", d["parked_by"] or ""), ("Date", d["budat"] or "")], None, "FBV0", "")
        for q in cheque.register(c):
            if q["status"] not in ("REC", "ISS") or q["days"] > 2:
                continue
            what = "Cheque due - deposit it at the bank" if q["status"] == "REC" else \
                "Issued cheque due - keep the money in the bank"
            self.add("CHQ", "INFO", what, q["chqno"] or str(q["id"]), q["name"], q["amount"],
                     "Overdue" if q["days"] < 0 else "Due within 2 days",
                     [("Due", q["due"]), ("Bank", q["bank"] or "")], None, "ZCHQ", "")
        week = core.day(self.day, 7)
        due = {}
        for i in c.execute("SELECT i.lifnr, v.name, SUM(CASE i.shkzg WHEN 'H' THEN i.dmbtr ELSE -i.dmbtr END) amt, "
                           "MIN(i.netdt) first FROM acc_doc_item i LEFT JOIN vendor v ON v.lifnr=i.lifnr WHERE "
                           "i.koart='K' AND i.augbl IS NULL AND i.umskz IS NULL AND i.netdt<=? GROUP BY i.lifnr "
                           "HAVING amt>0 ORDER BY first", (week,)):
            due[i["lifnr"]] = i
        if due:
            rows = sorted(due.values(), key=lambda r: -r["amt"])
            self.add("PAY", "INFO", "Vendor invoices due within 7 days", str(len(rows)), "",
                     sum(r["amt"] for r in rows), "Prepare the payment run (F110) - the agent never pays",
                     [(r["name"] or r["lifnr"], "%s · %s" % (core.a(r["amt"]), r["first"])) for r in rows[:TOP]],
                     None, "F110", "")


def execute(conn, p, user):
    if p.get("do") == "recurring":
        return recurring.run(conn, p["gjahr"], p["perio"], user)["message"]
    raise core.MMError("Unknown task", "ZA", "012")


run, today, decide, history = core.wrappers(sys.modules[__name__])
