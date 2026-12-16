"""Agent maintenance (ZAUTO_PM): preventive plans that fall due, requests and breakdowns without an
order, overdue maintenance orders. On approval it creates the orders (IP30 / IW31); the technicians
still confirm and complete them."""
import sys

from qm import maintenance as pm

from . import core

AGENT = "PM"
STEPS = (("PLAN", "Preventive maintenance"), ("REQ", "Requests and breakdowns"), ("ORD", "Open orders"))
HORIZON = 7


class Run(core.Run):
    def scan(self):
        c = self.conn
        until = core.day(self.day, HORIZON)
        due = [p for p in pm.plans(c) if p["active"] and (p["next_due"] or "9999") <= until and not c.execute(
            "SELECT 1 FROM pm_order WHERE warpl=? AND status<>'TECO'", (p["warpl"],)).fetchone()]
        if due:
            self.add("PLAN", "ACTION", "Create preventive maintenance orders", str(len(due)), "", 0,
                     "Plans due within 7 days - an order for each, so the work is planned in time",
                     [(p["equnr"], "%s · %s" % (p["text"], p["next_due"])) for p in due],
                     {"do": "schedule", "plans": sorted(p["warpl"] for p in due)}, "ZPM_PLAN", "")
        for n in pm.notifications(c):
            if n["aufnr"] or n["status"] != "OPEN":
                continue
            self.add("REQ", "ACTION", "Create maintenance order", n["qmnum"], n["eqktx"], 0,
                     "Request without an order - nobody plans the work yet",
                     [("Machine", n["equnr"]), ("Problem", n["text"]), ("Created", n["created"])],
                     {"do": "order", "qmnum": n["qmnum"]}, "ZPM_NOTIF", "")
        for o in pm.orders(c, "open"):
            if (o["due"] or "9999") < self.day:
                self.add("ORD", "INFO", "Maintenance order overdue", o["aufnr"], o["text"], 0,
                         "Do the work or move the date - a machine without care breaks down",
                         [("Machine", o["equnr"]), ("Due", o["due"]), ("Type", o["auart"])], None, "ZPM_ORDERS", "")


def execute(conn, p, user):
    do = p.get("do")
    if do == "schedule":
        r = pm.schedule(conn, user, HORIZON)
        if not r["orders"]:
            raise core.MMError("Not needed any more", "ZA", "010")
        return r["message"]
    if do == "order":
        return pm.create_order(conn, {"qmnum": p["qmnum"]}, user)["message"]
    raise core.MMError("Unknown task", "ZA", "012")


run, today, decide, history = core.wrappers(sys.modules[__name__])
