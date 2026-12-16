"""Agent sales (ZAUTO_SD): one button prepares the daily work of the sales and shipping office.

  DLV  Deliveries      order items due today with stock -> delivery (VL01N); without stock, credit or
                       delivery block, incomplete -> information (the credit manager releases in VKM1)
  GI   Goods issue     deliveries not issued yet -> picking + goods issue (VL02N), posted in the name of
                       the person who approves
  BIL  Billing         billing due list -> invoice (VF01); billing blocks -> information. The e-invoice is
                       sent to the tax authority by a person (ZEINV), never by the agent
  QUO  Quotations      open quotations that expire within 7 days -> call the customer (information)
  AR   Receivables     overdue customer items -> dunning letters (F150)

Approval runs the same engine as the screen; credit release, price changes and e-invoice sending stay with
people.
"""
import sys

from fi.ar import dunning_run
from mm import util as clock
from mm.util import MMError
from sd import billing, delivery
from sd.closing import quotations
from sd.order import incompletion

from . import core

AGENT = "SD"
STEPS = (("DLV", "Deliveries"), ("GI", "Goods issue"), ("BIL", "Billing"), ("QUO", "Quotations"),
         ("AR", "Receivables"))
_q, _a = core.q, core.a


def _cname(conn, kunnr):
    r = conn.execute("SELECT name FROM customer WHERE kunnr=?", (kunnr,)).fetchone()
    return r["name"] if r and r["name"] else kunnr


def _stock(conn, matnr, werks, lgort):
    """unrestricted stock minus what open deliveries (not issued yet) already take"""
    s = conn.execute("SELECT COALESCE(SUM(qty),0) FROM quant WHERE matnr=? AND werks=? AND insmk='U'" +
                     (" AND lgort=?" if lgort else ""), (matnr, werks) + ((lgort,) if lgort else ())).fetchone()[0]
    taken = conn.execute("SELECT COALESCE(SUM(l.lfimg),0) FROM sd_lips l JOIN sd_likp h ON h.vbeln=l.vbeln WHERE "
                         "l.matnr=? AND l.werks=? AND h.wbstk<>'C' AND h.lfart='LF'", (matnr, werks)).fetchone()[0]
    return s - taken


def _dlv_value(conn, vbeln):
    return int(conn.execute("SELECT COALESCE(SUM(p.netwr*l.lfimg/p.kwmeng),0) FROM sd_lips l JOIN sd_vbap p ON "
                            "p.vbeln=l.vgbel AND p.posnr=l.vgpos WHERE l.vbeln=? AND p.kwmeng>0",
                            (vbeln,)).fetchone()[0] or 0)


class Run(core.Run):
    def scan(self):
        self.deliveries()
        self.goods_issue()
        self.billing()
        self.quotations()
        self.receivables()

    def deliveries(self):
        c = self.conn
        orders = {}
        for d in delivery.due_list(c, self.day):
            if d["werks"] == self.werks and d.get("matnr"):
                orders.setdefault(d["vbeln"], []).append(d)
        for vbeln, its in orders.items():
            k = c.execute("SELECT * FROM sd_vbak WHERE vbeln=?", (vbeln,)).fetchone()
            name = _cname(c, k["kunnr"])
            value = sum(int(i["netwr"] * i["due"] / i["kwmeng"]) if i["kwmeng"] else 0 for i in its)
            facts = [("Order item", "%s · %s · %s" % (i["posnr"], i["matnr"], _q(i["due"], i["vrkme"]))) for i in its]
            if k["cmgst"] == "B":
                self.add("DLV", "INFO", "Order blocked for credit", vbeln, name, value,
                         "The credit manager releases it (VKM1) - the agent never does", facts, None, "VKM1", "")
                continue
            if k["lifsk"]:
                self.add("DLV", "INFO", "Order has a delivery block", vbeln, name, value,
                         "Remove the block in the order (VA02) if the delivery may go", facts + [("Block", k["lifsk"])],
                         None, "VA02", vbeln)
                continue
            miss = incompletion(c, vbeln)
            if miss:
                self.add("DLV", "INFO", "Order is incomplete", vbeln, name, value, "Complete the order (V.02)",
                         facts + [("Missing", ", ".join(miss))], None, "V.02", "")
                continue
            short = []
            for i in its:
                have = _stock(c, i["matnr"], i["werks"], i["lgort"])
                if have < i["due"]:
                    short.append((i, have))
            if short:
                self.add("DLV", "INFO", "Not enough stock for the delivery", vbeln, name, value,
                         "Production or purchasing must supply first",
                         facts + [("Stock", "%s · %s" % (i["matnr"], _q(max(have, 0)))) for i, have in short],
                         None, "MMBE", short[0][0]["matnr"])
                continue
            self.add("DLV", "ACTION", "Create delivery", vbeln, name, value, "Order items due today with stock",
                     facts, {"do": "delivery", "vbeln": vbeln}, "VA03", vbeln)

    def goods_issue(self):
        c = self.conn
        for h in c.execute("SELECT h.*, c.name FROM sd_likp h LEFT JOIN customer c ON c.kunnr=h.kunag WHERE "
                           "h.lfart='LF' AND h.wbstk<>'C' AND EXISTS (SELECT 1 FROM sd_lips l WHERE l.vbeln=h.vbeln "
                           "AND l.werks=?) ORDER BY h.vbeln", (self.werks,)).fetchall():
            its = c.execute("SELECT * FROM sd_lips WHERE vbeln=? ORDER BY posnr", (h["vbeln"],)).fetchall()
            self.add("GI", "ACTION", "Post goods issue", h["vbeln"], h["name"] or h["kunag"], _dlv_value(c, h["vbeln"]),
                     "Delivery created - the goods leave the warehouse",
                     [("Delivery item", "%s · %s · %s" % (i["posnr"], i["matnr"], _q(i["lfimg"]))) for i in its] +
                     [("Order", h["vgbel"] or "")], {"do": "gi", "vbeln": h["vbeln"]}, "VL02N", h["vbeln"])

    def billing(self):
        for b in billing.due_list(self.conn, self.day):
            if b["kind"] == "delivery":
                werks = self.conn.execute("SELECT MIN(werks) FROM sd_lips WHERE vbeln=?", (b["ref"],)).fetchone()[0]
                if werks and werks != self.werks:
                    continue
            if b.get("blocked"):
                self.add("BIL", "INFO", "Billing block", b["ref"], b["name"], b["value"],
                         "Remove the billing block in the order if the invoice may go", [("Block", b["blocked"])],
                         None, "VA02", b["order"])
                continue
            self.add("BIL", "ACTION", "Create invoice", b["ref"], b["name"], b["value"],
                     "Goods issued - not invoiced yet" if b["kind"] == "delivery" else "Credit / debit memo request",
                     [("Date", b["date"] or ""), ("Order", b["order"] or ""), ("Billing type", b["fkart"])],
                     {"do": "bill", "ref": b["ref"]}, "VF04", "")

    def quotations(self):
        for r in quotations(self.conn, self.day)["rows"]:
            if r["follow_up"]:
                self.add("QUO", "INFO", "Quotation expires soon - call the customer", r["vbeln"], r["name"], r["netwr"],
                         "Turn it into an order before it expires",
                         [("Valid to", r["bnddt"]), ("Days left", str(r["days_left"]))], None, "VA23", r["vbeln"])

    def receivables(self):
        letters = dunning_run(self.conn, self.day, "AGENT", execute=False)["letters"]
        if not letters:
            return
        total = sum(L["total"] for L in letters)
        self.add("AR", "ACTION", "Run dunning (letters to customers)", str(len(letters)), "", total,
                 "Customer invoices past their due date",
                 [(L["name"], "%s · %s" % (_a(L["total"]), L["level_text"])) for L in letters],
                 {"do": "dunning", "customers": sorted(L["kunnr"] for L in letters)}, "F150", "")


def execute(conn, p, user):
    do = p.get("do")
    if do == "delivery":
        r = delivery.create(conn, p["vbeln"], user)
        return "Delivery %s created (%d item(s))" % (r["vbeln"], r["items"])
    if do == "gi":
        r = delivery.post_gi(conn, p["vbeln"], user)
        return "Goods issue posted - material document %s" % r["mblnr"]
    if do == "bill":
        r = billing.create(conn, p["ref"], user)
        return "Invoice %s created - accounting document %s" % (r["vbeln"], r["belnr"])
    if do == "dunning":
        r = dunning_run(conn, clock.today().isoformat(), user, execute=True)
        if not r["letters"]:
            raise MMError("No dunning letters due any more", "ZA", "020")
        return "%d dunning letter(s) - print them in F150" % len(r["letters"])
    raise MMError("Unknown task", "ZA", "012")


def _me():
    return sys.modules[__name__]


def run(conn, user, werks="1000"):
    return core.run(conn, _me(), user, werks)


def today(conn):
    return core.today(conn, _me())


def decide(conn, ids, user, approve=True, reason=""):
    return core.decide(conn, _me(), ids, user, approve, reason)


def history(conn, limit=30):
    return core.history(conn, _me(), limit)
