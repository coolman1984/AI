"""Agent quality (ZAUTO_QM): inspection lots waiting for results or a usage decision, rejected goods
without a quality notification, overdue notifications and weak vendors. The usage decision stays with
the inspector (QA11) - the agent only opens the notification for rejected goods."""
import sys

from qm import quality

from . import core

AGENT = "QM"
STEPS = (("LOT", "Inspection lots"), ("NCR", "Rejected goods"), ("NOT", "Quality notifications"),
         ("VEN", "Vendor quality"))
_q, _day = core.q, core.day


class Run(core.Run):
    def scan(self):
        c = self.conn
        for L in c.execute("SELECT l.*, m.maktx, v.name vname FROM qm_lot l LEFT JOIN material m ON m.matnr=l.matnr "
                           "LEFT JOIN vendor v ON v.lifnr=l.lifnr WHERE l.werks=? AND l.status IN ('OPEN','RESULTS') "
                           "ORDER BY l.created, l.prueflos", (self.werks,)):
            age = (core.datetime.date.fromisoformat(self.day) - core.datetime.date.fromisoformat(L["created"])).days
            facts = [("Material", L["matnr"]), ("Quantity", _q(L["qty"], L["meins"])), ("Days open", str(age))]
            if L["vname"]:
                facts.append(("Vendor", L["vname"]))
            if L["status"] == "RESULTS":
                self.add("LOT", "INFO", "Results recorded - usage decision missing", L["prueflos"], L["maktx"], 0,
                         "The stock stays in inspection until the inspector decides (QA11)", facts, None, "QA11",
                         L["prueflos"])
            else:
                self.add("LOT", "INFO", "Inspection lot waiting for results", L["prueflos"], L["maktx"], 0,
                         "Record the results (QA11)", facts, None, "QA11", L["prueflos"])
        for L in c.execute("SELECT l.*, m.maktx, v.name vname FROM qm_lot l LEFT JOIN material m ON m.matnr=l.matnr "
                           "LEFT JOIN vendor v ON v.lifnr=l.lifnr WHERE l.werks=? AND l.status='UD' AND l.qty_rej>0 "
                           "AND NOT EXISTS (SELECT 1 FROM qm_notif n WHERE n.prueflos=l.prueflos) ORDER BY l.prueflos",
                           (self.werks,)):
            self.add("NCR", "ACTION", "Create quality notification", L["prueflos"], L["maktx"], 0,
                     "Complaint to the vendor" if L["lifnr"] else "Internal problem - find the cause",
                     [("Material", L["matnr"]), ("Rejected", _q(L["qty_rej"], L["meins"])),
                      ("Vendor", L["vname"] or "-")], {"do": "notif", "prueflos": L["prueflos"]}, "QM01", "")
        for n in c.execute("SELECT n.*, m.maktx FROM qm_notif n LEFT JOIN material m ON m.matnr=n.matnr WHERE "
                           "n.status<>'CLOSED' AND n.due<? ORDER BY n.due", (self.day,)):
            self.add("NOT", "INFO", "Quality notification overdue", n["qmnum"], n["maktx"] or n["matnr"] or "", 0,
                     "Agree the cause and the action and close it (QM01)",
                     [("Due", n["due"]), ("Problem", n["text"])], None, "QM01", n["qmnum"])
        for v in quality.vendor_quality(c, core.day(self.day, -90), self.day):
            if v["grade"] == "C":
                self.add("VEN", "INFO", "Vendor with poor quality", v["lifnr"], v["name"], 0,
                         "Talk to the vendor or look for another one (last 90 days)",
                         [("Score", str(v["score"])), ("Lots", "%s / %s" % (v["ok_lots"], v["lots"])),
                          ("Complaints", str(v["complaints"]))], None, "ZQM_VENDOR", "")


def execute(conn, p, user):
    if p.get("do") == "notif":
        L = conn.execute("SELECT * FROM qm_lot WHERE prueflos=?", (p["prueflos"],)).fetchone()
        if not L or conn.execute("SELECT 1 FROM qm_notif WHERE prueflos=?", (p["prueflos"],)).fetchone():
            raise core.MMError("Not needed any more", "ZA", "010")
        r = quality.create_notification(conn, {
            "qmart": "Q2" if L["lifnr"] else "Q3", "matnr": L["matnr"], "werks": L["werks"], "lifnr": L["lifnr"],
            "prueflos": L["prueflos"], "qty": "%.3f" % (L["qty_rej"] / 1000.0), "defect": "OTH",
            "text": "Rejected in inspection lot %s" % L["prueflos"]}, user)
        return r["message"]
    raise core.MMError("Unknown task", "ZA", "012")


run, today, decide, history = core.wrappers(sys.modules[__name__])
