"""Agent controlling (ZAUTO_CO): the cost accounting month-end of the last month and budgets that are
nearly used up. On approval it runs the overhead on production orders (KGI2) and the order settlement
(CO88); allocations, variances and the period lock stay with the controller."""
import sys

from co import budget, closing, period_end

from . import core

AGENT = "CO"
STEPS = (("CLS", "Month-end closing"), ("RUN", "Period-end runs"), ("BUD", "Budget"))
RUNS = (("Overhead on orders", "overhead", "Run the overhead on production orders"),
        ("Settlement of orders", "settle", "Settle the orders"))


class Run(core.Run):
    def scan(self):
        c = self.conn
        y, m = core.prev_period(self.day)
        st = closing.status(c, y, m)
        per = "%02d/%04d" % (m, y)
        auto = {}
        if not st.get("locked"):
            for name, fn, what in RUNS:
                step = next((s for s in st["steps"] if s["step"] == name), None)
                if not step or step["status"] != "open":
                    continue
                try:
                    lines = getattr(period_end, fn)(c, y, m, test=True)
                except core.MMError:
                    continue
                if lines:
                    auto[name] = 1
                    self.add("RUN", "ACTION", what, per, "", 0, "Month-end step not done yet - test run found "
                             "postings", [("Period", per), ("Orders", str(len({x.get("aufnr") for x in lines
                                                                                    if isinstance(x, dict)})))],
                             {"do": fn, "gjahr": y, "perio": m}, step["tcode"], "")
                    break                      # one after the other: overhead first, then settlement
        st["steps"] = [s for s in st["steps"] if s["step"] not in auto]
        core.closing_steps(self, "CLS", st, "Month-end step not done yet")
        prof = budget.profile(c)
        warn = prof["warn_pct"] if prof and prof["warn_pct"] else 90
        for b in budget.report(c, int(self.day[:4])):
            if b["used_pct"] is None or b["used_pct"] < warn:
                continue
            what = "Budget exceeded" if b["used_pct"] > 100 else "Budget almost used up"
            self.add("BUD", "INFO", what, b["obj"], b["name"], b["available"],
                     "Ask for a supplement (ZBUD02) or stop spending",
                     [("Type", b["typ"]), ("Used", "%s %%" % b["used_pct"]), ("Released", core.a(b["released"]))],
                     None, "ZBUD_RPT", "")


def execute(conn, p, user):
    if p.get("do") in ("overhead", "settle"):
        out = getattr(period_end, p["do"])(conn, p["gjahr"], p["perio"], user=user)
        if not out:
            raise core.MMError("Not needed any more", "ZA", "010")
        return "%s: %d line(s) posted for %02d/%04d" % ("Overhead" if p["do"] == "overhead" else "Settlement",
                                                        len(out), p["perio"], p["gjahr"])
    raise core.MMError("Unknown task", "ZA", "012")


run, today, decide, history = core.wrappers(sys.modules[__name__])
