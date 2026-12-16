"""Agent production (ZAUTO_PP): converts the planned orders that must start, lists the production
orders waiting for release or past their finish date, closes fully delivered orders.
It never releases an order (the planner decides, CO02) and never confirms work."""
import sys

from pp import order, planning

from . import core

AGENT = "PP"
STEPS = (("PLN", "Planned orders"), ("REL", "Orders to release"), ("LATE", "Late orders"),
         ("TECO", "Orders to close"))
_q, _day = core.q, core.day


def _meins(c, matnr):
    r = c.execute("SELECT meins FROM material WHERE matnr=?", (matnr,)).fetchone()
    return r["meins"] if r else ""


class Run(core.Run):
    def scan(self):
        self.planned()
        self.orders()

    def planned(self):
        until = _day(self.day, 3)
        for p in planning.planned_orders(self.conn):
            if p["werks"] != self.werks or p["beskz"] != "E" or p["sobsl"] == "30" or p["psttr"] > until:
                continue
            self.add("PLN", "ACTION", "Convert planned order to production order", p["plnum"], p["maktx"], 0,
                     "Production must start within 3 days",
                     [("Material", p["matnr"]), ("Quantity", _q(p["gsmng"], p["meins"])), ("Start", p["psttr"]),
                      ("Finish", p["pedtr"])], {"do": "convert", "plnum": p["plnum"]}, "CO40", p["plnum"])

    def orders(self):
        c, tomorrow = self.conn, _day(self.day, 1)
        for o in order.coois(c):
            if o["werks"] != self.werks or o["stat"] in ("TECO", "CLSD"):
                continue
            me = _meins(c, o["matnr"])
            done = "%s / %s" % (_q(o["wemng"] or 0), _q(o["gamng"], me))
            facts = [("Material", o["matnr"]), ("Delivered", done), ("Start", o["gstrp"]), ("Finish", o["gltrp"])]
            if o["gamng"] and (o["wemng"] or 0) >= o["gamng"]:
                self.add("TECO", "ACTION", "Close the order (technically complete)", o["aufnr"], o["ktext"], 0,
                         "Fully delivered - closing stops further postings and frees the reservations", facts,
                         {"do": "teco", "aufnr": o["aufnr"]}, "CO02", o["aufnr"])
            elif o["stat"] == "CRTD" and (o["gstrp"] or "") <= tomorrow:
                self.add("REL", "INFO", "Production order waiting for release", o["aufnr"], o["ktext"], 0,
                         "Release it in CO02 when the materials are there - the agent never releases", facts, None,
                         "CO02", o["aufnr"])
            elif o["stat"] != "CRTD" and (o["gltrp"] or "9999") < self.day:
                self.add("LATE", "INFO", "Production order past its finish date", o["aufnr"], o["ktext"], 0,
                         "Confirm the work (CO11N) or move the dates (CO02)", facts, None, "CO11N", o["aufnr"])


def execute(conn, p, user):
    do = p.get("do")
    if do == "convert":
        r = planning.convert(conn, p["plnum"], user)
        return "Production order %s created" % r["number"]
    if do == "teco":
        order.teco(conn, p["aufnr"], user)
        return "Order %s technically completed" % p["aufnr"]
    raise core.MMError("Unknown task", "ZA", "012")


run, today, decide, history = core.wrappers(sys.modules[__name__])
