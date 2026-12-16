"""Agent customs (ZAUTO_CU): open import and export declarations (goods waiting at the port cost
storage) and temporary admission balances that expire. Information only: the broker steps and the
duty payments stay with the customs clerk (ZCUS, ZCUS_TA)."""
import datetime
import sys

from customs import engine, ta

from . import core

AGENT = "CU"
STEPS = (("DEC", "Declarations"), ("TA", "Temporary admission"))
PORT_DAYS = 3


class Run(core.Run):
    def scan(self):
        c = self.conn
        ck = engine.cockpit(c, open_only=True)
        for d in ck["rows"]:
            facts = [("Direction", d["direction"]), ("Status", ck["step_text"].get(d["status"], d["status"])),
                     ("Port", d["port"] or "")]
            waiting = None
            if d["direction"] == "IMP" and d["d_arrival"] and d["status"] in ("ARRIVED", "SUBMITTED", "INSPECTION",
                                                                               "ASSESSED"):
                waiting = (datetime.date.fromisoformat(self.day) - datetime.date.fromisoformat(d["d_arrival"])).days
                facts.append(("Days at the port", str(waiting)))
            if waiting is not None and waiting >= PORT_DAYS:
                self.add("DEC", "INFO", "Goods waiting at the port - storage costs run", d["declno"], d["decl_ref"] or "",
                         0, "Push the broker for the next step", facts, None, "ZCUS", d["declno"])
            else:
                self.add("DEC", "INFO", "Customs declaration in progress", d["declno"], d["decl_ref"] or "", 0,
                         "Follow the next step with the broker", facts, None, "ZCUS", d["declno"])
        for r in ta.balances(c, only_open=True)["rows"]:
            if r["alert"] not in ("EXPIRED", "SOON"):
                continue
            what = "Temporary admission expired - duty is due" if r["alert"] == "EXPIRED" else \
                "Temporary admission ends soon - export or pay duty"
            self.add("TA", "INFO", what, "%s/%s" % (r["declno"], r["pos"]), r["maktx"], r["duty_open"] + r["vat_open"],
                     "Export the finished goods in time or move the rest to home use (ZCUS_TA)",
                     [("Material", r["matnr"]), ("Open quantity", core.q(r["open"], r["meins"])),
                      ("Deadline", r["deadline"]), ("Days left", str(r["days_left"]))], None, "ZCUS_TA", "")


def execute(conn, p, user):
    raise core.MMError("Unknown task", "ZA", "012")


run, today, decide, history = core.wrappers(sys.modules[__name__])
