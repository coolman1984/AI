"""Agent procurement (ZAUTO_PUR): one button prepares the daily work of the purchasing department.

The agent reads the system and prepares tasks; a person approves or rejects every one of them.
It never releases, posts, pays or sends anything by itself.

Six helpers, one per purchasing process:
  REQ  Requirements       materials at or below the reorder point -> purchase requisition
                          (requisitions waiting for release are shown, never released)
  SRC  Vendor selection   no agreed price, or a value from the three-quotations limit ->
                          request for quotation to the known vendors
  RFQ  Quotations         quotations received -> award the cheapest one that can deliver on time
  PO   Purchase orders    released requisitions with a source -> one purchase order per vendor
                          (orders waiting for release are shown, never released)
  DLV  Delivery follow-up late order items -> reminder letter per vendor
  INV  Invoices           invoices blocked for payment and goods received without an invoice
                          (information only - release in MRBR by another person)

Approving a task runs the same engine function as the screen behind it (ME51N, ME41, ME49,
ME59N, ME91F); the result or the error is kept on the task. A new run closes the open tasks of
the previous run, so only today's picture can be approved.
"""
import datetime
import json

from mm import util as clock
from mm.db import transaction
from mm.util import MMError, now_ts, parse_int, value_of
from pur import followup
from pur.config import PO_RELEASE, PR_RELEASE, QUOTATION_LIMIT, QUOTATION_MIN
from pur.mrp import _available
from pur.pr import assign_sources, convert_to_po, create_pr
from pur.sourcing import award, create_rfq, determine_source, net_price, price_comparison

AGENT = "PUR"
STEPS = (("REQ", "Requirements"), ("SRC", "Vendor selection"), ("RFQ", "Quotations"),
         ("PO", "Purchase orders"), ("DLV", "Delivery follow-up"), ("INV", "Invoices"))
STATUS = {"OPEN": "Waiting for you", "DONE": "Done", "REJECTED": "Rejected", "FAILED": "Not possible",
          "CLOSED": "Replaced by a newer run"}
RFQ_DAYS = 3            # deadline for quotations
NO_INVOICE_DAYS = 14    # goods received this long ago without an invoice -> ask the vendor
RFQ_VENDORS = 3         # vendors asked for a quotation


def _q(m, meins=""):
    v = ("%.3f" % (m / 1000.0)).rstrip("0").rstrip(".")
    return (v + " " + (meins or "")).strip()


def _a(c):
    return "{:,.2f}".format(c / 100.0)


def _day(d, n):
    return (datetime.date.fromisoformat(d) + datetime.timedelta(days=n)).isoformat()


def _vname(conn, lifnr):
    r = conn.execute("SELECT name FROM vendor WHERE lifnr=?", (lifnr,)).fetchone()
    return r["name"] if r and r["name"] else lifnr


def _lot(m, avail):
    """order quantity like MD01 (reorder point planning)"""
    if m["disls"] == "FX" and m["bstfe"]:
        return m["bstfe"]
    if m["disls"] == "EX":
        return m["minbe"] - avail + m["eisbe"]
    return max(m["mabst"] - avail, m["minbe"])


def _known_vendors(conn, matnr):
    """vendors that have a price or delivered the material before (best first)"""
    out = []
    for r in conn.execute(
            "SELECT lifnr FROM (SELECT lifnr, 0 AS o FROM info_record WHERE matnr=? AND loekz=0 "
            "UNION ALL SELECT h.lifnr, 1 FROM po_item i JOIN po_header h ON h.ebeln=i.ebeln WHERE "
            "i.matnr=?) WHERE lifnr IN (SELECT lifnr FROM vendor) GROUP BY lifnr ORDER BY MIN(o), lifnr",
            (matnr, matnr)):
        out.append(r["lifnr"])
    return out[:RFQ_VENDORS]


def _est_price(conn, matnr, werks):
    r = conn.execute("SELECT vprsv, verpr, stprs, peinh FROM valuation WHERE matnr=? AND bwkey=?",
                     (matnr, werks)).fetchone()
    if not r:
        return 0, 1
    return (r["stprs"] if r["vprsv"] == "S" else r["verpr"]) or 0, r["peinh"] or 1


class _Run:
    def __init__(self, conn, werks, day):
        self.conn, self.werks, self.day, self.tasks = conn, werks, day, []

    def add(self, step, kind, what, obj="", obj_text="", value=0, why="", facts=(), payload=None,
            tcode="", tid=""):
        self.tasks.append(dict(step=step, kind=kind, what=what, obj=obj, obj_text=obj_text, value=value,
                               why=why, facts=[list(f) for f in facts], payload=payload, tcode=tcode,
                               tid=tid))

    # ------------------------------------------------------------ REQ / SRC from the stock
    def requirements(self):
        c, werks, day = self.conn, self.werks, self.day
        asked = {r["matnr"] for r in c.execute("SELECT DISTINCT matnr FROM rfq WHERE statu IN ('O','Q') "
                                                "AND werks=?", (werks,))}
        for m in c.execute("SELECT p.*, x.maktx, x.meins FROM material_plant p JOIN material x ON "
                           "x.matnr=p.matnr WHERE p.werks=? AND p.dismm='VB' AND p.minbe>0 ORDER BY p.matnr",
                           (werks,)).fetchall():
            stock, po, pr = _available(c, m["matnr"], werks)
            avail = stock + po + pr
            if avail > m["minbe"] or m["matnr"] in asked:
                continue
            qty = _lot(m, avail)
            src = determine_source(c, m["matnr"], werks, qty, day)
            lead = src["aplfz"] if src else (m["plifz"] or 7)
            lfdat = _day(day, lead or 7)
            facts = [("Stock", _q(stock, m["meins"])), ("Open purchase orders", _q(po, m["meins"])),
                     ("Open requisitions", _q(pr, m["meins"])), ("Reorder point", _q(m["minbe"], m["meins"])),
                     ("Order quantity", _q(qty, m["meins"]))]
            if src and src.get("brutto"):
                net = net_price(src["brutto"], src["rabatt"])
                value = value_of(qty, net, src["peinh"])
                facts += [("Proposed vendor", "%s %s" % (src["lifnr"], _vname(c, src["lifnr"]))),
                          ("Source", src["how"]), ("Price", _a(net)), ("Lead time (days)", str(lead)),
                          ("Needed by", lfdat)]
                if value < QUOTATION_LIMIT:
                    self.add("REQ", "ACTION", "Create purchase requisition", m["matnr"], m["maktx"], value,
                             "Stock at or below the reorder point", facts,
                             {"do": "pr", "matnr": m["matnr"], "werks": werks, "menge": qty, "lfdat": lfdat,
                              "ekgrp": m["ekgrp"]}, "MD04", m["matnr"])
                    continue
                why = "Value from the three-quotations limit - ask vendors first"
            else:
                price, peinh = _est_price(c, m["matnr"], werks)
                value = value_of(qty, price, peinh)
                facts.append(("Estimated value", _a(value)))
                why = "No agreed price - ask vendors for quotations"
            self._rfq(m["matnr"], m["maktx"], qty, lfdat, value, why, facts, m["ekgrp"])

    def _rfq(self, matnr, maktx, qty, lfdat, value, why, facts, ekgrp, banfn=None, bnfpo=None):
        vendors = _known_vendors(self.conn, matnr)
        if not vendors:
            self.add("SRC", "INFO", "No vendor known for this material", matnr, maktx, value,
                     "Maintain an info record (ME11) or a source list (ME01)", facts, None, "ME11", "")
            return
        facts = list(facts) + [("Vendors asked", ", ".join("%s %s" % (v, _vname(self.conn, v)) for v in vendors)),
                               ("Quotation deadline", _day(self.day, RFQ_DAYS))]
        self.add("SRC", "ACTION", "Request quotations", matnr, maktx, value, why, facts,
                 {"do": "rfq", "matnr": matnr, "werks": self.werks, "menge": qty, "lfdat": lfdat,
                  "angdt": _day(self.day, RFQ_DAYS), "vendors": vendors, "ekgrp": ekgrp,
                  "banfn": banfn, "bnfpo": bnfpo}, "ME49", "")

    # ------------------------------------------------------------ requisitions waiting
    def pr_release(self):
        names = {code: text for code, text, _ in PR_RELEASE}
        reqs = {}
        for i in self.conn.execute("SELECT * FROM pr_item WHERE statu='B' AND werks=? ORDER BY banfn, bnfpo",
                                   (self.werks,)):
            reqs.setdefault(i["banfn"], []).append(i)
        for banfn, its in reqs.items():
            h = its[0]
            nxt = [x for x in (h["frgst"] or "").split(",") if x and x not in (h["frgzu"] or "").split(",")]
            self.add("REQ", "INFO", "Requisition waiting for release", banfn,
                     ", ".join(i["matnr"] or i["txz01"] or "" for i in its),
                     sum(value_of(i["menge"], i["preis"], i["peinh"]) for i in its),
                     "The agent never releases - the approver does (ME54N)",
                     [("Next approver", names.get(nxt[0], nxt[0]) if nxt else "")], None, "ME54N", banfn)

    # ------------------------------------------------------------ PO from released requisitions
    def orders(self):
        groups = {}
        for d in assign_sources(self.conn):
            if d["werks"] != self.werks:
                continue
            src = d["source"]
            if src and (src.get("brutto") or not d["matnr"]):
                price = net_price(src["brutto"], src["rabatt"]) if src.get("brutto") else d["preis"]
                peinh = src["peinh"] if src.get("brutto") else d["peinh"]
                groups.setdefault(src["lifnr"], []).append((d, src, value_of(d["menge"], price, peinh)))
            elif d["matnr"]:
                self._rfq(d["matnr"], d["txz01"], d["menge"], d["lfdat"], value_of(d["menge"], d["preis"], d["peinh"]),
                          "Released requisition without a vendor price",
                          [("Requisition", "%s/%s" % (d["banfn"], d["bnfpo"]))], d["ekgrp"], d["banfn"], d["bnfpo"])
        for lifnr, lst in sorted(groups.items()):
            total = sum(v for _, _, v in lst)
            facts = [("Requisition item", "%s/%s · %s · %s · %s" % (d["banfn"], d["bnfpo"], d["matnr"] or d["txz01"],
                                                     _q(d["menge"], d["meins"]), d["lfdat"] or ""))
                     for d, _, _ in lst]
            if total >= QUOTATION_LIMIT and not any(s.get("konnr") for _, s, _ in lst):
                for d, _, v in lst:
                    self._rfq(d["matnr"], d["txz01"], d["menge"], d["lfdat"], v,
                              "Value from the three-quotations limit - ask vendors first",
                              [("Requisition", "%s/%s" % (d["banfn"], d["bnfpo"]))], d["ekgrp"], d["banfn"],
                              d["bnfpo"])
                continue
            facts.append(("Source", ", ".join(sorted({s["how"] for _, s, _ in lst}))))
            self.add("PO", "ACTION", "Create purchase order", lifnr, _vname(self.conn, lifnr), total,
                     "Released requisitions with a vendor", facts,
                     {"do": "po", "lifnr": lifnr, "banfns": sorted({d["banfn"] for d, _, _ in lst})}, "ME57", "")

    def po_release(self):
        names = {code: text for code, text, _ in PO_RELEASE}
        for h in self.conn.execute("SELECT h.ebeln, h.lifnr, h.frgst, h.frgzu, v.name FROM po_header h LEFT JOIN "
                                   "vendor v ON v.lifnr=h.lifnr WHERE h.frgke='B' ORDER BY h.ebeln"):
            val = sum(value_of(i["menge"], i["netpr"], i["peinh"]) for i in self.conn.execute(
                "SELECT menge, netpr, peinh FROM po_item WHERE ebeln=? AND COALESCE(loekz,0)=0", (h["ebeln"],)))
            nxt = [x for x in (h["frgst"] or "").split(",") if x and x not in (h["frgzu"] or "").split(",")]
            self.add("PO", "INFO", "Purchase order waiting for release", h["ebeln"], h["name"] or h["lifnr"], val,
                     "The agent never releases - the approver does (ME29N)",
                     [("Next approver", names.get(nxt[0], nxt[0]) if nxt else "")], None, "ME29N", h["ebeln"])

    # ------------------------------------------------------------ quotations
    def quotations(self):
        c = self.conn
        for s in c.execute("SELECT submi, MAX(angdt) AS angdt, MAX(lfdat) AS lfdat, MIN(matnr) AS matnr FROM rfq "
                           "WHERE werks=? GROUP BY submi HAVING SUM(statu='A')=0 AND SUM(statu IN ('O','Q'))>0 "
                           "ORDER BY submi", (self.werks,)).fetchall():
            cmp = price_comparison(c, s["submi"])
            items = cmp["items"]
            quoted = [x for x in items if x["netpr"]]
            mat = c.execute("SELECT maktx, meins FROM material WHERE matnr=?", (s["matnr"],)).fetchone()
            meins = mat["meins"] if mat else ""
            facts = [(x["name"] or x["lifnr"], ("%s / %s days" % (_a(x["netpr"]), x["aplfz"])) if x["netpr"]
                      else "no quotation yet") for x in items]
            late = bool(s["angdt"]) and s["angdt"] < self.day
            if not quoted and late:
                self.add("RFQ", "INFO", "Vendors have not quoted by the deadline", s["submi"],
                         mat["maktx"] if mat else s["matnr"], 0, "Call the vendors or ask others (ME41)", facts,
                         None, "ME49", s["submi"])
                continue
            if len(quoted) < len(items) and not late:
                self.add("RFQ", "INFO", "Waiting for quotations", s["submi"], mat["maktx"] if mat else s["matnr"], 0,
                         "The deadline has not passed yet", facts + [("Quotation deadline", s["angdt"] or "")], None,
                         "ME49", s["submi"])
                continue
            on_time = [x for x in quoted if not s["lfdat"] or _day(self.day, x["aplfz"] or 0) <= s["lfdat"]]
            best = min(on_time or quoted, key=lambda x: (x["netpr"] / (x["peinh"] or 1), x["aplfz"] or 0))
            value = best["value"] or 0
            facts.append(("Recommended", "%s %s" % (best["lifnr"], best["name"] or "")))
            facts.append(("Quantity", _q(best["menge"], meins)))
            if value >= QUOTATION_LIMIT and len(quoted) < QUOTATION_MIN:
                self.add("RFQ", "INFO", "Too few quotations for this value", s["submi"],
                         mat["maktx"] if mat else s["matnr"], value,
                         "Ask more vendors (ME41) - the three-quotations rule applies", facts +
                         [("Quotations needed", str(QUOTATION_MIN))], None, "ME49", s["submi"])
                continue
            why = ("Cheapest quotation that can deliver on time" if on_time and best is not quoted[0]
                   else "Cheapest quotation" if on_time else "Cheapest quotation - nobody can deliver on time")
            self.add("RFQ", "ACTION", "Award the best quotation", s["submi"], mat["maktx"] if mat else s["matnr"],
                     value, why, facts, {"do": "award", "anfnr": best["anfnr"], "submi": s["submi"]}, "ME49",
                     s["submi"])

    # ------------------------------------------------------------ delivery follow-up
    def deliveries(self):
        late = [r for r in followup.overdue(self.conn, self.day) if r["werks"] == self.werks]
        by_vendor = {}
        for r in late:
            by_vendor.setdefault(r["lifnr"], []).append(r)
        for lifnr, lst in sorted(by_vendor.items()):
            due = [r for r in lst if r["due"]]
            facts = [("Late item", "%s/%s · %s · %s · +%d" % (r["ebeln"], r["ebelp"], r["matnr"] or r["txz01"] or "",
                                                                r["eindt"], r["days"])) for r in lst]
            value = sum(r["open_value"] for r in lst)
            if due:
                self.add("DLV", "ACTION", "Send delivery reminder", lifnr, lst[0]["name"] or lifnr, value,
                         "Order items past their delivery date", facts,
                         {"do": "remind", "items": [[r["ebeln"], r["ebelp"]] for r in due]}, "ME91F", "")
            else:
                self.add("DLV", "INFO", "Still late - reminder already sent", lifnr, lst[0]["name"] or lifnr, value,
                         "Call the vendor", facts, None, "ME91F", "")

    # ------------------------------------------------------------ invoices
    def invoices(self):
        from fi.ap import blocked_invoices
        for r in blocked_invoices(self.conn):
            self.add("INV", "INFO", "Invoice blocked for payment", "%s/%s" % (r["belnr"], r["gjahr"]),
                     r["name"], r["dmbtr"] or 0,
                     "Price or quantity difference - another person releases it (MRBR)",
                     [("Vendor invoice", r["xblnr"] or ""), ("Posted on", r["budat"] or ""),
                      ("Posted by", r["usnam"] or "")], None, "MRBR", "")
        limit = _day(self.day, -NO_INVOICE_DAYS)
        by_vendor = {}
        for r in self.conn.execute(
                "SELECT i.ebeln, i.ebelp, i.matnr, i.txz01, i.wemng, i.remng, i.netpr, i.peinh, h.lifnr, v.name, "
                "(SELECT MAX(d.budat) FROM mat_doc_item m JOIN mat_doc d ON d.mblnr=m.mblnr AND d.mjahr=m.mjahr "
                " WHERE m.ebeln=i.ebeln AND m.ebelp=i.ebelp) AS gr FROM po_item i JOIN po_header h ON h.ebeln=i.ebeln "
                "LEFT JOIN vendor v ON v.lifnr=h.lifnr WHERE i.werks=? AND COALESCE(i.loekz,0)=0 AND "
                "i.wemng > COALESCE(i.remng,0) ORDER BY h.lifnr, i.ebeln, i.ebelp", (self.werks,)):
            if r["gr"] and r["gr"] <= limit:
                by_vendor.setdefault(r["lifnr"], []).append(r)
        for lifnr, lst in sorted(by_vendor.items()):
            self.add("INV", "INFO", "Goods received - no invoice yet", lifnr, lst[0]["name"] or lifnr,
                     sum(value_of(r["wemng"] - (r["remng"] or 0), r["netpr"], r["peinh"]) for r in lst),
                     "Ask the vendor for the invoice",
                     [("Received item", "%s/%s · %s · %s" % (r["ebeln"], r["ebelp"], r["matnr"] or r["txz01"] or "",
                                                                 r["gr"])) for r in lst], None, "MIRO", "")


def run(conn, user, werks="1000"):
    """The button: closes the open tasks of the last run and prepares today's tasks."""
    werks = (werks or "1000").strip().upper()
    if not conn.execute("SELECT 1 FROM plant WHERE werks=?", (werks,)).fetchone():
        raise MMError("Plant %s does not exist" % werks, "ZA", "001")
    day = clock.today().isoformat()
    r = _Run(conn, werks, day)
    r.requirements()
    r.pr_release()
    r.orders()
    r.po_release()
    r.quotations()
    r.deliveries()
    r.invoices()
    order = {s: n for n, (s, _) in enumerate(STEPS)}
    r.tasks.sort(key=lambda t: (order[t["step"]], t["kind"] != "ACTION"))
    with transaction(conn):
        conn.execute("UPDATE auto_task SET status='CLOSED' WHERE agent=? AND status='OPEN'", (AGENT,))
        acts = sum(t["kind"] == "ACTION" for t in r.tasks)
        cur = conn.execute("INSERT INTO auto_run (agent,werks,day,actions,infos,usnam,ts) VALUES (?,?,?,?,?,?,?)",
                           (AGENT, werks, day, acts, len(r.tasks) - acts, user, now_ts()))
        rid = cur.lastrowid
        for t in r.tasks:
            conn.execute("INSERT INTO auto_task (run_id,agent,step,kind,what,obj,obj_text,value,why,facts,payload,"
                         "tcode,tid,status) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (rid, AGENT, t["step"], t["kind"], t["what"], t["obj"], t["obj_text"], t["value"], t["why"],
                          json.dumps(t["facts"], ensure_ascii=False),
                          json.dumps(t["payload"]) if t["payload"] else None, t["tcode"], t["tid"],
                          "OPEN" if t["kind"] == "ACTION" else "DONE"))
    return today(conn)


def _task(row):
    d = dict(row)
    d["facts"] = json.loads(d["facts"] or "[]")
    d.pop("payload", None)
    return d


def today(conn):
    """the latest run and its tasks, grouped by step"""
    run_ = conn.execute("SELECT * FROM auto_run WHERE agent=? ORDER BY id DESC LIMIT 1", (AGENT,)).fetchone()
    if not run_:
        return {"run": None, "tasks": [], "steps": [list(s) for s in STEPS], "status": STATUS}
    tasks = [_task(t) for t in conn.execute("SELECT * FROM auto_task WHERE run_id=? ORDER BY id", (run_["id"],))]
    return {"run": dict(run_), "tasks": tasks, "steps": [list(s) for s in STEPS], "status": STATUS}


def _execute(conn, p, user):
    do = p.get("do")
    if do == "pr":
        m = conn.execute("SELECT minbe FROM material_plant WHERE matnr=? AND werks=?", (p["matnr"], p["werks"])).fetchone()
        stock, po, pr = _available(conn, p["matnr"], p["werks"])
        if m and stock + po + pr > m["minbe"]:
            raise MMError("Not needed any more - the material is covered", "ZA", "010")
        r = create_pr(conn, [{"matnr": p["matnr"], "werks": p["werks"], "menge": str(p["menge"] / 1000.0),
                              "lfdat": p["lfdat"], "ekgrp": p["ekgrp"], "afnam": "AGENT"}], user)
        return "Requisition %s created" % r["banfn"] + (" - waiting for release" if r["release"] else "")
    if do == "rfq":
        r = create_rfq(conn, {"matnr": p["matnr"], "werks": p["werks"], "menge": str(p["menge"] / 1000.0),
                              "lfdat": p["lfdat"], "angdt": p["angdt"], "vendors": p["vendors"], "ekgrp": p["ekgrp"],
                              "banfn": p.get("banfn"), "bnfpo": p.get("bnfpo")}, user)
        return "Requests for quotation %s sent (%s)" % (r["submi"], ", ".join(r["rfqs"]))
    if do == "award":
        ebeln = award(conn, p["anfnr"], user)
        return "Quotation %s accepted - purchase order %s" % (p["anfnr"], ebeln)
    if do == "po":
        r = convert_to_po(conn, user, banfns=p["banfns"])
        if not r["pos"]:
            raise MMError("No purchase order created - the requisitions changed", "ZA", "011")
        return "Purchase order(s) %s created" % ", ".join(x["ebeln"] for x in r["pos"])
    if do == "remind":
        return followup.send(conn, p["items"], user)["message"]
    raise MMError("Unknown task", "ZA", "012")


def decide(conn, ids, user, approve=True, reason=""):
    """Approve (run) or reject the selected open tasks; each task on its own - one failing task does not stop
    the others. Returns the result per task."""
    if not isinstance(ids, (list, tuple)) or not ids:
        raise MMError("Select at least one task", "ZA", "002")
    ids = [parse_int(i, "task") for i in ids]
    out = []
    for tid in ids:
        t = conn.execute("SELECT * FROM auto_task WHERE id=?", (tid,)).fetchone()
        if not t:
            raise MMError("Task %s does not exist" % tid, "ZA", "003")
        if t["kind"] != "ACTION" or t["status"] != "OPEN":
            out.append({"id": tid, "status": t["status"], "result": "Task is not open"})
            continue
        if not approve:
            status, result = "REJECTED", (reason or "").strip()[:200] or "Rejected"
        else:
            try:
                with transaction(conn):
                    result = _execute(conn, json.loads(t["payload"]), user)
                status = "DONE"
            except MMError as e:
                status, result = "FAILED", str(e)
        with transaction(conn):
            conn.execute("UPDATE auto_task SET status=?, result=?, decided_by=?, decided_ts=? WHERE id=? AND "
                         "status='OPEN'", (status, result, user, now_ts(), tid))
        out.append({"id": tid, "status": status, "result": result})
    done = sum(o["status"] == "DONE" for o in out)
    failed = sum(o["status"] == "FAILED" for o in out)
    msg = ("%d task(s) done" % done if approve else "%d task(s) rejected" % sum(o["status"] == "REJECTED" for o in out))
    if failed:
        msg += ", %d not possible" % failed
    return {"results": out, "message": msg}


def history(conn, limit=30):
    """ZAUTO_LOG: the runs and what happened with their tasks"""
    limit = parse_int(limit, "number of runs", 1, 365, default=30)
    out = []
    for r in conn.execute("SELECT * FROM auto_run WHERE agent=? ORDER BY id DESC LIMIT ?", (AGENT, limit)).fetchall():
        d = dict(r)
        for s in STATUS:
            d[s.lower()] = 0
        for k, n in conn.execute("SELECT status, COUNT(*) FROM auto_task WHERE run_id=? AND kind='ACTION' GROUP BY status",
                                 (r["id"],)):
            d[k.lower()] = n
        d["value_done"] = conn.execute("SELECT COALESCE(SUM(value),0) FROM auto_task WHERE run_id=? AND status='DONE' "
                                       "AND kind='ACTION'", (r["id"],)).fetchone()[0]
        out.append(d)
    decisions = [_task(t) for t in conn.execute(
        "SELECT * FROM auto_task WHERE agent=? AND kind='ACTION' AND decided_by IS NOT NULL ORDER BY decided_ts DESC, "
        "id DESC LIMIT 200", (AGENT,))]
    return {"runs": out, "decisions": decisions, "status": STATUS}
