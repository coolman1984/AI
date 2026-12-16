"""Agent warehouse (ZAUTO_MM): one button prepares the daily work of the stores.

  GR   Expected receipts    purchase order items due today or tomorrow -> prepare the receiving (information)
  QI   Quality inspection   inspection lots waiting for a decision -> quality decides (QA32, information)
  PRD  Production supply    released production orders that need their components -> goods issue 261
                            (CO27) when the stock is there; otherwise information
  CNT  Cycle counting       materials due for a count by ABC class -> count document per storage location
                            (MI01), at most COUNT_PER_DAY materials per location and day because a count
                            blocks their movements until it is posted; counts not entered yet -> information
  DIF  Count differences    counted documents with differences -> post them in MI07 (needs its own
                            authorization - information only, the agent never posts differences)
  STK  Stock health         stock that runs out within 14 days, stock older than a year, blocked stock
                            (information)
"""
import datetime
import sys

from mm import analysis, inventory
from mm.util import MMError, value_of
from pp.order import picking_list, post_picking

from . import core

AGENT = "MM"
STEPS = (("GR", "Expected receipts"), ("QI", "Quality inspection"), ("PRD", "Production supply"),
         ("CNT", "Cycle counting"), ("DIF", "Count differences"), ("STK", "Stock health"))
_q, _a, _day = core.q, core.a, core.day
COUNT_WAIT_DAYS = 3      # a count document not counted after this many days -> remind
TOP = 10                 # lines in the stock health tasks
COUNT_PER_DAY = 5        # materials per storage location and day - a count blocks their movements


def _price(conn, matnr, werks):
    r = conn.execute("SELECT vprsv, verpr, stprs, peinh FROM valuation WHERE matnr=? AND bwkey=?",
                     (matnr, werks)).fetchone()
    return ((r["stprs"] if r["vprsv"] == "S" else r["verpr"]) or 0, r["peinh"] or 1) if r else (0, 1)


class Run(core.Run):
    def scan(self):
        self.receipts()
        self.quality()
        self.production()
        self.counting()
        self.differences()
        self.health()

    def receipts(self):
        c, until = self.conn, _day(self.day, 1)
        by_vendor = {}
        for r in c.execute("SELECT i.*, h.lifnr, v.name FROM po_item i JOIN po_header h ON h.ebeln=i.ebeln LEFT JOIN "
                           "vendor v ON v.lifnr=h.lifnr WHERE i.werks=? AND COALESCE(i.loekz,0)=0 AND i.elikz=0 AND "
                           "i.wemng<i.menge AND i.eindt BETWEEN ? AND ? ORDER BY i.eindt, i.ebeln, i.ebelp",
                           (self.werks, self.day, until)):
            by_vendor.setdefault(r["lifnr"], []).append(r)
        for lifnr, lst in sorted(by_vendor.items()):
            self.add("GR", "INFO", "Delivery expected - prepare the receiving", lifnr, lst[0]["name"] or lifnr,
                     sum(value_of(r["menge"] - r["wemng"], r["netpr"], r["peinh"]) for r in lst),
                     "Make space, a forklift and the inspection ready (MIGO)",
                     [("Expected item", "%s/%s · %s · %s · %s" % (r["ebeln"], r["ebelp"], r["matnr"] or r["txz01"] or "",
                                                                   _q(r["menge"] - r["wemng"], r["meins"]), r["eindt"]))
                      for r in lst], None, "MIGO", "")

    def quality(self):
        for r in self.conn.execute("SELECT l.*, m.maktx FROM qm_lot l LEFT JOIN material m ON m.matnr=l.matnr "
                                   "WHERE l.status IN ('OPEN','RESULTS') AND l.werks=? ORDER BY l.created",
                                   (self.werks,)):
            age = (datetime.date.fromisoformat(self.day) -
                   datetime.date.fromisoformat(r["created"][:10])).days if r["created"] else 0
            p, pe = _price(self.conn, r["matnr"], self.werks)
            self.add("QI", "INFO", "Inspection lot waiting for a decision", r["prueflos"], r["maktx"] or r["matnr"],
                     value_of(r["qty"], p, pe), "The stock cannot be used until quality decides (QA32)",
                     [("Material", r["matnr"]), ("Quantity", _q(r["qty"], r["meins"])), ("Days open", str(age))],
                     None, "QA32", "")

    def production(self):
        c, until = self.conn, _day(self.day, 1)
        orders = {}
        for r in picking_list(c, self.werks):
            if (r["bdter"] or self.day) <= until:
                orders.setdefault(r["aufnr"], []).append(r)
        for aufnr, lst in orders.items():
            value = 0
            for r in lst:
                p, pe = _price(c, r["matnr"], self.werks)
                value += value_of(r["open"], p, pe)
            facts = [("Component", "%s · %s · %s %s" % (r["matnr"], _q(r["open"], r["meins"]), r["lgort"],
                                                        r["bin"] or "")) for r in lst]
            short = [r for r in lst if r["stock"] < r["open"]]
            head = lst[0]["header"]
            if short:
                self.add("PRD", "INFO", "Not enough stock for the production order", aufnr, head, value,
                         "Purchasing or a transfer must supply first",
                         facts + [("Stock", "%s · %s" % (r["matnr"], _q(r["stock"], r["meins"]))) for r in short],
                         None, "CO27", "")
                continue
            self.add("PRD", "ACTION", "Issue components to production", aufnr, head, value,
                     "Released order needs its materials (goods issue 261)", facts,
                     {"do": "pick", "items": [{"rsnum": r["rsnum"], "rspos": r["rspos"], "qty": "%.3f" % (r["open"] / 1000.0)}
                                              for r in lst]}, "CO27", "")

    def counting(self):
        c = self.conn
        by_sloc = {}
        for r in inventory.cycle_proposal(c, self.werks, datetime.date.fromisoformat(self.day)):
            if c.execute("SELECT 1 FROM inv_doc d JOIN inv_doc_item i ON i.iblnr=d.iblnr WHERE d.status IN ('CRTD','CNTD') "
                         "AND d.werks=? AND d.lgort=? AND i.matnr=? AND i.recount=0", (self.werks, r["lgort"],
                                                                                     r["matnr"])).fetchone():
                continue
            by_sloc.setdefault(r["lgort"], []).append(r)
        for lgort, lst in sorted(by_sloc.items()):
            lst = sorted(lst, key=lambda r: (r["abc"], r["last"], r["matnr"]))[:COUNT_PER_DAY]   # A first, oldest count
            self.add("CNT", "ACTION", "Create count document", lgort, "", 0,
                     "Count due by ABC class (a few per day) - movements of these materials wait until the count is posted",
                     [("Material", "%s · %s · %s" % (r["matnr"], r["abc"], r["last"] or "-")) for r in lst],
                     {"do": "count", "werks": self.werks, "lgort": lgort, "matnrs": [r["matnr"] for r in lst]}, "MI01", "")
        wait = _day(self.day, -COUNT_WAIT_DAYS)
        for d in c.execute("SELECT * FROM inv_doc WHERE werks=? AND status='CRTD' AND COALESCE(plan_date,'')<=? "
                           "ORDER BY iblnr", (self.werks, wait)):
            self.add("CNT", "INFO", "Count not entered yet", d["iblnr"], d["lgort"], 0,
                     "Enter the count (MI04) - the materials are blocked meanwhile" if d["freeze"] else
                     "Enter the count (MI04)", [("Planned", d["plan_date"] or "")], None, "MI04", d["iblnr"])

    def differences(self):
        for d in self.conn.execute("SELECT * FROM inv_doc WHERE werks=? AND status='CNTD' ORDER BY iblnr", (self.werks,)):
            diffs = [x for x in inventory.differences(self.conn, d["iblnr"])["items"] if x["counted"] and x["diff_qty"]]
            self.add("DIF", "INFO", "Count differences waiting for posting", d["iblnr"], d["lgort"],
                     sum(abs(x.get("diff_value") or 0) for x in diffs),
                     "Post them in MI07 - needs its own authorization, the agent never posts differences",
                     [("Difference", "%s · %s" % (x["matnr"], _q(x["diff_qty"]))) for x in diffs[:TOP]], None, "MI07",
                     d["iblnr"])

    def health(self):
        c = self.conn
        cov = [r for r in analysis.coverage(c, self.werks, self.day)["rows"] if r["flag"] == "short"]
        if cov:
            self.add("STK", "INFO", "Stock runs out within 14 days", str(len(cov)), "", sum(r["value"] for r in cov),
                     "Tell purchasing or production",
                     [(r["matnr"], "%s · %s" % (_q(r["stock"], r["meins"]), r["cover_days"])) for r in cov[:TOP]],
                     None, "ZMM_COVER", "")
        old = [r for r in analysis.aging(c, self.day, self.werks)["rows"] if r["old"] > 0]
        if old:
            old.sort(key=lambda r: -r["old"])
            self.add("STK", "INFO", "Stock older than a year", str(len(old)), "", sum(r["old"] for r in old),
                     "Sell, use or scrap it - it ties up money",
                     [(r["matnr"], "%s · %s" % (_a(r["old"]), r["oldest"])) for r in old[:TOP]], None, "ZMM_AGING", "")
        for r in c.execute("SELECT q.matnr, m.maktx, m.meins, SUM(q.qty) qty FROM quant q JOIN material m ON m.matnr=q.matnr "
                           "WHERE q.werks=? AND q.insmk='B' GROUP BY q.matnr HAVING SUM(q.qty)>0 ORDER BY q.matnr",
                           (self.werks,)):
            p, pe = _price(c, r["matnr"], self.werks)
            self.add("STK", "INFO", "Blocked stock - decide", r["matnr"], r["maktx"], value_of(r["qty"], p, pe),
                     "Return to the vendor, scrap or release it", [("Quantity", _q(r["qty"], r["meins"]))], None,
                     "MMBE", r["matnr"])


def execute(conn, p, user):
    do = p.get("do")
    if do == "pick":
        r = post_picking(conn, p["items"], None, user)
        return "Goods issue to production posted - material document %s" % r["mblnr"]
    if do == "count":
        iblnr = inventory.create(conn, p["werks"], p["lgort"], p["matnrs"], None, user)
        return "Count document %s created - enter the count in MI04" % iblnr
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
