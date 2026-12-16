"""Agent taxes (ZAUTO_TAX): sales invoices not yet sent to the tax authority or rejected by it, and
the tax calendar (returns overdue or due soon). Information only: sending e-invoices and filing
returns stay with the accountant (ZTAX_EINV, ZTAX_CAL)."""
import sys

from tax import eta, returns

from . import core

AGENT = "TAX"
STEPS = (("EINV", "E-invoices"), ("CAL", "Tax calendar"))
TOP = 12
LOOK_BACK = 120


class Run(core.Run):
    def scan(self):
        c = self.conn
        rows = eta.outbound(c, core.day(self.day, -60), self.day)["rows"]
        todo = [r for r in rows if r["eta_status"] == "Not generated" and r["land"] in ("EG", "", None)]
        if todo:
            self.add("EINV", "INFO", "Invoices not sent to the tax authority yet", str(len(todo)), "",
                     sum(r["netwr"] + (r["mwsbk"] or 0) for r in todo),
                     "Send them (ZTAX_EINV) - the law gives only a few days after the invoice date",
                     [(r["vbeln"], "%s · %s · %s" % (r["fkdat"], r["name"], core.a(r["netwr"]))) for r in todo[:TOP]],
                     None, "ZTAX_EINV", "")
        for r in rows:
            if (r["eta_status"] or "").startswith(("Invalid", "Rejected")):
                self.add("EINV", "INFO", "E-invoice rejected - correct it and send it again", r["vbeln"], r["name"],
                         r["netwr"], "The invoice is not valid for the tax authority until it is accepted",
                         [("Date", r["fkdat"]), ("Status", r["eta_status"]), ("Reason", r["reason"] or "")], None,
                         "ZTAX_EINV", "")
        cal = returns.calendar_year(c, int(self.day[:4]), self.day)["rows"]
        since = core.day(self.day, -LOOK_BACK)          # older months were usually filed before NERP
        late = [r for r in cal if r["status"] == "overdue" and r["due"] >= since]
        if late:
            self.add("CAL", "INFO", "Tax returns overdue", str(len(late)), "", sum(r["amount"] or 0 for r in late),
                     "File and pay them - late returns cost fines",
                     [(r["label"], "%s · %s" % (r["due"], core.a(r["amount"] or 0))) for r in late[:TOP]], None,
                     "ZTAX_CAL", "")
        for r in cal:
            if r["status"] == "due soon":
                self.add("CAL", "INFO", "Tax return due soon", r["period"], r["label"], r["amount"] or 0,
                         "Prepare the return in time", [("Due", r["due"]), ("Days left", str(r["days"]))], None,
                         "ZTAX_CAL", "")


def execute(conn, p, user):
    raise core.MMError("Unknown task", "ZA", "012")


run, today, decide, history = core.wrappers(sys.modules[__name__])
