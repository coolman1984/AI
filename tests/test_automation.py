"""Automation - Agent procurement (ZAUTO_PUR / ZAUTO_LOG) in the ceramic factory: one run prepares
the purchasing work (requisition, request for quotation, award, purchase order, delivery reminder,
invoice follow-up), a person approves or rejects every task, the agent never releases anything, a
task that is not possible any more fails alone, a new run replaces the open tasks of the last one."""
import datetime
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import fixture  # noqa: E402
from mm import util  # noqa: E402
from mm.db import connect  # noqa: E402
from mm.util import MMError  # noqa: E402


def factory():
    """ceramic factory: ink and cartons below the reorder point, cartons without an agreed price"""
    from mm import demo_ceramic
    c = connect(":memory:")
    demo_ceramic.load(c)
    c.execute("UPDATE material_plant SET minbe=300000, mabst=800000 WHERE matnr='RM-INK'")       # 270 kg in stock
    c.execute("UPDATE material_plant SET minbe=70000000, mabst=74000000 WHERE matnr='PK-CTN'")
    c.execute("UPDATE info_record SET loekz=1 WHERE matnr='PK-CTN'")
    return c


def tasks(d, step=None, kind=None):
    return [t for t in d["tasks"] if (step is None or t["step"] == step) and (kind is None or t["kind"] == kind)]


class Agent(unittest.TestCase):
    def setUp(self):
        util.set_clock(fixture.FIXED)

    def tearDown(self):
        util.set_clock(fixture.FIXED)

    def test_one_run_prepares_requisition_and_quotation_request(self):
        from auto import procurement as P
        c = factory()
        d = P.run(c, "BUYER1")
        req = tasks(d, "REQ", "ACTION")
        self.assertEqual([t["obj"] for t in req], ["RM-INK"])
        facts = dict(req[0]["facts"])
        self.assertEqual(facts["Proposed vendor"].split()[0], "300002")
        self.assertEqual(facts["Order quantity"], "530 KG")                          # 800 - 270 like MD01
        self.assertEqual(req[0]["value"], 530 * 1790)                               # info record price 17.90
        src = tasks(d, "SRC", "ACTION")
        self.assertEqual([t["obj"] for t in src], ["PK-CTN"])                       # no price -> ask for quotes
        self.assertIn("100004", dict(src[0]["facts"])["Vendors asked"])             # the vendor that delivered before
        self.assertEqual(d["run"]["actions"], 2)
        self.assertEqual(c.execute("SELECT COUNT(*) FROM pr_item").fetchone()[0], 0)  # nothing created before approval
        self.assertEqual(c.execute("SELECT COUNT(*) FROM rfq").fetchone()[0], 0)

    def test_approval_runs_the_purchasing_steps_and_the_agent_never_releases(self):
        from auto import procurement as P
        from pur.sourcing import enter_quotation
        c = factory()
        d = P.run(c, "BUYER1")
        r = P.decide(c, [t["id"] for t in tasks(d, kind="ACTION")], "BUYER1")
        self.assertEqual([x["status"] for x in r["results"]], ["DONE", "DONE"])
        pr = c.execute("SELECT * FROM pr_item WHERE matnr='RM-INK'").fetchone()
        self.assertEqual((pr["menge"], pr["afnam"], pr["ernam"]), (530000, "AGENT", "BUYER1"))
        self.assertEqual(c.execute("SELECT COUNT(*) FROM rfq WHERE matnr='PK-CTN' AND lifnr='100004'").fetchone()[0], 1)
        # next run: the requisition waits for its approver - shown, never released by the agent
        d = P.run(c, "BUYER1")
        self.assertEqual(pr["statu"], "B")                                         # value needs head of department
        if pr["statu"] == "B":
            info = tasks(d, "REQ", "INFO")
            self.assertEqual([t["obj"] for t in info], [pr["banfn"]])
            self.assertEqual(c.execute("SELECT statu FROM pr_item WHERE banfn=?", (pr["banfn"],)).fetchone()[0], "B")
            self.assertEqual(c.execute("SELECT COUNT(*) FROM release_log WHERE objkey=?", (pr["banfn"],)).fetchone()[0], 0)
            from pur.pr import release_pr
            release_pr(c, pr["banfn"], "R1", "BOSS")                                # the head of department
        self.assertEqual(tasks(d, "RFQ")[0]["what"], "Waiting for quotations")      # not the materials again
        self.assertFalse(tasks(d, "REQ", "ACTION") + tasks(d, "SRC", "ACTION"))
        # quotation received -> award; released requisition -> purchase order
        anfnr = c.execute("SELECT anfnr FROM rfq").fetchone()[0]
        enter_quotation(c, anfnr, "1.75", 5)
        d = P.run(c, "BUYER1")
        aw, po = tasks(d, "RFQ", "ACTION"), tasks(d, "PO", "ACTION")
        self.assertEqual(aw[0]["what"], "Award the best quotation")
        self.assertEqual([t["obj"] for t in po], ["300002"])
        r = P.decide(c, [aw[0]["id"], po[0]["id"]], "BUYER1")
        self.assertEqual([x["status"] for x in r["results"]], ["DONE", "DONE"], r)
        self.assertEqual(c.execute("SELECT statu FROM rfq WHERE anfnr=?", (anfnr,)).fetchone()[0], "A")
        ebeln = c.execute("SELECT ebeln FROM pr_item WHERE banfn=?", (pr["banfn"],)).fetchone()[0]
        self.assertTrue(ebeln)
        self.assertIn(ebeln, r["results"][1]["result"])
        # the buyer approved tasks, but never released a requisition or order through the agent
        self.assertEqual(c.execute("SELECT COUNT(*) FROM release_log WHERE usnam='BUYER1'").fetchone()[0], 0)

    def test_late_deliveries_get_a_reminder_and_invoices_are_information(self):
        from auto import procurement as P
        c = factory()
        util.set_clock(datetime.date(2027, 2, 28))
        d = P.run(c, "BUYER1")
        dlv = tasks(d, "DLV", "ACTION")
        self.assertTrue(dlv)
        r = P.decide(c, [t["id"] for t in dlv], "BUYER1")
        self.assertTrue(all(x["status"] == "DONE" for x in r["results"]))
        self.assertGreater(c.execute("SELECT COUNT(*) FROM po_reminder WHERE usnam='BUYER1'").fetchone()[0], 0)
        inv = tasks(d, "INV")
        self.assertTrue(inv and all(t["kind"] == "INFO" and t["status"] == "DONE" for t in inv))
        d = P.run(c, "BUYER1")                                                        # reminder sent -> only information
        self.assertFalse(tasks(d, "DLV", "ACTION"))
        self.assertTrue(tasks(d, "DLV", "INFO"))

    def test_reject_new_run_and_a_task_that_is_not_possible_any_more(self):
        from auto import procurement as P
        from pur.pr import create_pr
        c = factory()
        d = P.run(c, "BUYER1")
        req, src = tasks(d, "REQ", "ACTION")[0], tasks(d, "SRC", "ACTION")[0]
        r = P.decide(c, [src["id"]], "BUYER1", approve=False, reason="Cartons from stock of the sister plant")
        self.assertEqual(r["results"][0]["status"], "REJECTED")
        self.assertEqual(c.execute("SELECT COUNT(*) FROM rfq").fetchone()[0], 0)
        # meanwhile somebody ordered the ink by hand -> the task fails alone, nothing doubled
        create_pr(c, [{"matnr": "RM-INK", "werks": "1000", "menge": "600"}], "BUYER2")
        r = P.decide(c, [req["id"], src["id"]], "BUYER1")
        self.assertEqual([x["status"] for x in r["results"]], ["FAILED", "REJECTED"])
        self.assertIn("Not needed any more", r["results"][0]["result"])
        self.assertEqual(c.execute("SELECT COUNT(*) FROM pr_item WHERE matnr='RM-INK'").fetchone()[0], 1)
        # a new run closes what is still open, an old task cannot be approved any more
        d1 = P.run(c, "BUYER1")
        open1 = tasks(d1, kind="ACTION")
        P.run(c, "BUYER1")
        st = {t: s for t, s in c.execute("SELECT id, status FROM auto_task WHERE id IN (%s)"
                                         % ",".join(str(t["id"]) for t in open1))}
        self.assertTrue(st and set(st.values()) == {"CLOSED"})
        r = P.decide(c, list(st), "BUYER1")
        self.assertTrue(all(x["result"] == "Task is not open" for x in r["results"]))
        h = P.history(c)
        self.assertEqual(len(h["runs"]), 3)
        self.assertEqual({x["status"] for x in h["decisions"]}, {"FAILED", "REJECTED"})
        self.assertEqual([x["result"] for x in h["decisions"] if x["status"] == "REJECTED"],
                         ["Cartons from stock of the sister plant"])
        self.assertNotIn("payload", h["decisions"][0])

    def test_input_checks(self):
        from auto import procurement as P
        c = factory()
        with self.assertRaises(MMError):
            P.run(c, "BUYER1", "9999")
        for bad in (None, [], "1", ["x"], [99999]):
            with self.assertRaises(MMError):
                P.decide(c, bad, "BUYER1")
        self.assertIsNone(P.today(c)["run"])

    def test_menu_area_and_authorization(self):
        from sec import auth, config
        cat = auth.catalog()
        for t in ("ZAUTO_PUR", "ZAUTO_LOG"):
            self.assertEqual(cat.get(t), {"PUR"}, t)
        self.assertEqual(auth.area_of_path("/api/pur/auto/decide"), "PUR")
        buyer = {"roles": ["BUYER"], "tcodes": config.DEMO_ROLES["BUYER"][1], "auths": []}
        self.assertTrue(auth.tcode_allowed(buyer, "ZAUTO_PUR"))
        sales = {"roles": ["X"], "tcodes": ["@SD"], "auths": []}
        self.assertFalse(auth.tcode_allowed(sales, "ZAUTO_PUR"))
        # a task stores what approval runs; the screen never gets it
        c = factory()
        from auto import procurement as P
        d = P.run(c, "BUYER1")
        self.assertTrue(all("payload" not in t for t in d["tasks"]))
        p = json.loads(c.execute("SELECT payload FROM auto_task WHERE kind='ACTION' LIMIT 1").fetchone()[0])
        self.assertIn(p["do"], ("pr", "rfq"))


def ceramic():
    from mm import demo_ceramic
    c = connect(":memory:")
    demo_ceramic.load(c)
    return c


def ids(d, step, kind="ACTION"):
    return [t["id"] for t in tasks(d, step, kind) if t["status"] == "OPEN"]


class Sales(unittest.TestCase):
    """Agent sales (ZAUTO_SD / ZAUTO_SD_LOG): deliveries, goods issue, billing, quotations, dunning."""
    def setUp(self):
        util.set_clock(fixture.FIXED)

    def tearDown(self):
        util.set_clock(fixture.FIXED)

    def test_delivery_goods_issue_and_billing_one_run_after_the_other(self):
        from auto import sales as S
        c = ceramic()
        d = S.run(c, "SALES1")
        self.assertEqual(sorted(t["obj"] for t in tasks(d, "DLV", "ACTION")), ["30000005", "30000006"])
        self.assertEqual(c.execute("SELECT COUNT(*) FROM sd_likp WHERE vgbel IN ('30000005','30000006')").fetchone()[0], 0)
        r = S.decide(c, ids(d, "DLV"), "SALES1")
        self.assertEqual([x["status"] for x in r["results"]], ["DONE", "DONE"])
        dl = [x[0] for x in c.execute("SELECT vbeln FROM sd_likp WHERE vgbel IN ('30000005','30000006') AND wbstk<>'C'")]
        self.assertEqual(len(dl), 2)
        d = S.run(c, "SALES1")                                         # the deliveries are no longer due
        self.assertEqual(tasks(d, "DLV", "ACTION"), [])
        self.assertEqual(sorted(t["obj"] for t in tasks(d, "GI", "ACTION")), sorted(dl))
        S.decide(c, ids(d, "GI"), "SALES1")
        self.assertEqual(c.execute("SELECT COUNT(*) FROM sd_likp WHERE vbeln IN (?,?) AND wbstk='C'", dl).fetchone()[0], 2)
        d = S.run(c, "SALES1")
        bil = [t for t in tasks(d, "BIL", "ACTION") if t["obj"] in dl]
        self.assertEqual(len(bil), 2)
        before = c.execute("SELECT COUNT(*) FROM billing").fetchone()[0]
        r = S.decide(c, [t["id"] for t in bil], "SALES1")
        self.assertTrue(all(x["status"] == "DONE" for x in r["results"]), r)
        self.assertEqual(c.execute("SELECT COUNT(*) FROM billing").fetchone()[0], before + 2)
        h = S.history(c)
        self.assertEqual(sum(x["done"] for x in h["runs"]), 6)

    def test_credit_block_stays_information_and_dunning_runs_on_approval(self):
        from auto import sales as S
        c = ceramic()
        c.execute("UPDATE sd_vbak SET cmgst='B' WHERE vbeln='30000005'")
        d = S.run(c, "SALES1")
        blocked = [t for t in tasks(d, "DLV") if t["obj"] == "30000005"]
        self.assertEqual([(t["kind"], t["what"], t["tcode"]) for t in blocked], [("INFO", "Order blocked for credit", "VKM1")])
        ar = tasks(d, "AR", "ACTION")
        self.assertEqual(len(ar), 1)
        S.decide(c, [ar[0]["id"]], "SALES1")
        self.assertEqual(S.today(c)["tasks"][[t["id"] for t in S.today(c)["tasks"]].index(ar[0]["id"])]["status"], "DONE")
        d = S.run(c, "SALES1")                                         # the letters went out - nothing due today
        self.assertEqual(tasks(d, "AR"), [])

    def test_a_task_of_another_agent_is_refused(self):
        from auto import sales as S, warehouse as W
        c = ceramic()
        d = S.run(c, "SALES1")
        with self.assertRaises(MMError) as e:
            W.decide(c, [d["tasks"][0]["id"]], "WH1")
        self.assertEqual((e.exception.msg_class, e.exception.msg_no), ("ZA", "004"))

    def test_menu_areas_of_the_agents(self):
        from sec import auth, config
        cat = auth.catalog()
        for t, area in (("ZAUTO_SD", "SD"), ("ZAUTO_SD_LOG", "SD"), ("ZAUTO_MM", "MM"), ("ZAUTO_MM_LOG", "MM")):
            self.assertEqual(cat.get(t), {area}, t)
        self.assertEqual(auth.area_of_path("/api/sd/auto/run"), "SD")
        self.assertEqual(auth.area_of_path("/api/wm/auto/decide"), "MM")
        clerk = {"roles": ["SALES_CLERK"], "tcodes": config.DEMO_ROLES["SALES_CLERK"][1], "auths": []}
        self.assertTrue(auth.tcode_allowed(clerk, "ZAUTO_SD"))
        self.assertFalse(auth.tcode_allowed(clerk, "ZAUTO_MM"))
        self.assertFalse(auth.tcode_allowed(clerk, "ZAUTO_PUR"))
        wh = {"roles": ["WAREHOUSE"], "tcodes": config.DEMO_ROLES["WAREHOUSE"][1], "auths": []}
        self.assertTrue(auth.tcode_allowed(wh, "ZAUTO_MM"))
        self.assertFalse(auth.tcode_allowed(wh, "ZAUTO_SD"))


class Warehouse(unittest.TestCase):
    """Agent warehouse (ZAUTO_MM / ZAUTO_MM_LOG): receipts, inspection, production supply, cycle counts, stock health."""
    def setUp(self):
        util.set_clock(fixture.FIXED)

    def tearDown(self):
        util.set_clock(fixture.FIXED)

    def test_cycle_count_a_few_per_day_and_never_the_differences(self):
        from auto import warehouse as W
        c = ceramic()
        d = W.run(c, "WH1")
        cnt = tasks(d, "CNT", "ACTION")
        self.assertTrue(cnt)
        self.assertTrue(all(len(t["facts"]) <= W.COUNT_PER_DAY for t in cnt))
        first = cnt[0]
        mats = sorted(f[1].split(" · ")[0] for f in first["facts"])
        W.decide(c, [first["id"]], "WH1")
        iblnr = c.execute("SELECT MAX(iblnr) FROM inv_doc").fetchone()[0]
        got = sorted(x[0] for x in c.execute("SELECT matnr FROM inv_doc_item WHERE iblnr=?", (iblnr,)))
        self.assertEqual(got, mats)
        d = W.run(c, "WH1")                                            # counted materials are not proposed again
        again = [f[1].split(" · ")[0] for t in tasks(d, "CNT", "ACTION") for f in t["facts"]]
        self.assertFalse(set(again) & set(mats))
        self.assertEqual(tasks(d, "DIF"), [])

    def test_production_supply_waits_for_stock_then_issues_on_approval(self):
        from auto import warehouse as W
        c = ceramic()
        d = W.run(c, "WH1")
        prd = tasks(d, "PRD")
        self.assertTrue(prd and all(t["kind"] == "INFO" for t in prd))
        aufnr = prd[0]["obj"]
        from mm.posting import post_goods_movement
        for m, lg in c.execute("SELECT DISTINCT matnr, lgort FROM pp_resb WHERE aufnr=?", (aufnr,)).fetchall():
            post_goods_movement(c, {"budat": util.today()}, [{"bwart": "561", "matnr": m, "werks": "1000",
                                                               "lgort": lg, "qty": "100000", "amount": "100000"}], "WH1")
        d = W.run(c, "WH1")
        act = [t for t in tasks(d, "PRD", "ACTION") if t["obj"] == aufnr]
        self.assertEqual(len(act), 1)
        before = c.execute("SELECT COUNT(*) FROM mat_doc_item WHERE bwart='261'").fetchone()[0]
        r = W.decide(c, [act[0]["id"]], "WH1")
        self.assertEqual(r["results"][0]["status"], "DONE", r)
        self.assertGreater(c.execute("SELECT COUNT(*) FROM mat_doc_item WHERE bwart='261'").fetchone()[0], before)


def standard():
    from mm import seed
    c = connect(":memory:")
    seed.seed(c)
    return c


class Modules(unittest.TestCase):
    """Agents of the other modules (ZAUTO_PP, _QM, _PM, _FI, _CO, _HR, _TAX, _CU, _MD)."""
    def setUp(self):
        util.set_clock(fixture.FIXED)

    def tearDown(self):
        util.set_clock(fixture.FIXED)

    def test_production_closes_fully_delivered_orders_on_approval(self):
        from auto import production as A
        c = standard()
        d = A.run(c, "PLANNER")
        teco = tasks(d, "TECO", "ACTION")
        self.assertTrue(teco)
        self.assertEqual(c.execute("SELECT stat FROM orders WHERE aufnr=?", (teco[0]["obj"],)).fetchone()[0] != "TECO",
                         True)                                         # nothing changed before approval
        A.decide(c, [t["id"] for t in teco], "PLANNER")
        self.assertEqual(c.execute("SELECT stat FROM orders WHERE aufnr=?", (teco[0]["obj"],)).fetchone()[0], "TECO")
        self.assertEqual(tasks(A.run(c, "PLANNER"), "TECO"), [])

    def test_production_converts_planned_orders_that_must_start(self):
        from auto import production as A
        c = standard()
        plnum = c.execute("SELECT plnum FROM pp_plaf WHERE conv='' AND beskz='E' AND sobsl<>'30' ORDER BY psttr "
                          "LIMIT 1").fetchone()[0]
        c.execute("UPDATE pp_plaf SET psttr=? WHERE plnum=?", (util.today().isoformat(), plnum))
        d = A.run(c, "PLANNER")
        t = [x for x in tasks(d, "PLN", "ACTION") if x["obj"] == plnum]
        self.assertEqual(len(t), 1)
        r = A.decide(c, [t[0]["id"]], "PLANNER")
        self.assertEqual(r["results"][0]["status"], "DONE", r)
        self.assertTrue(c.execute("SELECT conv FROM pp_plaf WHERE plnum=?", (plnum,)).fetchone()[0])

    def test_quality_opens_a_notification_for_rejected_goods_only(self):
        from auto import quality as A
        c = standard()
        d = A.run(c, "QM1")
        self.assertTrue(tasks(d, "LOT") and all(t["kind"] == "INFO" for t in tasks(d, "LOT")))   # never decides
        c.execute("UPDATE qm_lot SET status='UD', ud_code='R', qty_rej=qty, ud_date=? WHERE prueflos='10000003'",
                  (util.today().isoformat(),))
        n = tasks(A.run(c, "QM1"), "NCR", "ACTION")
        self.assertEqual([t["obj"] for t in n], ["10000003"])
        A.decide(c, [n[0]["id"]], "QM1")
        self.assertEqual(c.execute("SELECT qmart FROM qm_notif WHERE prueflos='10000003'").fetchone()[0], "Q2")
        self.assertEqual(tasks(A.run(c, "QM1"), "NCR"), [])

    def test_maintenance_creates_the_order_for_a_request(self):
        from auto import maintenance as A
        c = standard()
        d = A.run(c, "PM1")
        req = tasks(d, "REQ", "ACTION")
        self.assertEqual([t["obj"] for t in req], ["10000002"])
        self.assertTrue(tasks(d, "ORD"))                                # overdue order = information
        A.decide(c, [req[0]["id"]], "PM1")
        self.assertTrue(c.execute("SELECT aufnr FROM pm_notif WHERE qmnum='10000002'").fetchone()[0])

    def test_hr_approves_leave_and_never_touches_payroll(self):
        from auto import hr as A
        c = standard()
        d = A.run(c, "HRADMIN")
        lev = tasks(d, "LEV", "ACTION")
        self.assertEqual(len(lev), c.execute("SELECT COUNT(*) FROM hr_absence WHERE status='R'").fetchone()[0])
        self.assertTrue(all(t["kind"] == "INFO" for t in tasks(d, "CLS")))
        A.decide(c, [lev[0]["id"]], "HRADMIN")
        self.assertEqual(c.execute("SELECT status, decided_by FROM hr_absence WHERE pernr=? AND begda=?",
                                   (lev[0]["obj"], dict(lev[0]["facts"])["From"])).fetchone()[:], ("A", "HRADMIN"))

    def test_information_agents_finance_controlling_taxes_customs_master_data(self):
        from auto import controlling, customs, finance, masterdata, taxes
        c = standard()
        fi = finance.run(c, "FI1")
        self.assertTrue(tasks(fi, "PAY"))                               # vendor invoices due - never paid
        self.assertEqual(tasks(fi, "PAY")[0]["tcode"], "F110")
        tx = taxes.run(c, "FI1")
        self.assertTrue(tasks(tx, "EINV"))
        md = masterdata.run(c, "MD1")
        self.assertIn("100006", [t["obj"] for t in tasks(md, "VEN")])    # bank details changed, not confirmed
        for d in (fi, tx, md, controlling.run(c, "CO1"), customs.run(c, "CU1")):
            self.assertTrue(all(t["kind"] == "INFO" for t in d["tasks"]), d["run"]["agent"])
        cer = ceramic()
        cu = customs.run(cer, "CU1")
        self.assertEqual(sorted(t["obj"] for t in tasks(cu, "DEC")), ["E26004", "I26001"])

    def test_every_agent_has_its_own_area(self):
        from sec import auth
        cat = auth.catalog()
        for t, area in (("ZAUTO_PP", "PP"), ("ZAUTO_QM", "MM"), ("ZAUTO_PM", "PP"), ("ZAUTO_FI", "FI"),
                        ("ZAUTO_CO", "CO"), ("ZAUTO_HR", "HR"), ("ZAUTO_TAX", "FI"), ("ZAUTO_CU", "CU"),
                        ("ZAUTO_MD", "MD"), ("ZAUTO_HR_LOG", "HR")):
            self.assertEqual(cat.get(t), {area}, t)
        for path, area in (("/api/pp/auto/run", "PP"), ("/api/qm/auto/run", "MM"), ("/api/pm/auto/run", "PP"),
                           ("/api/fi/auto/run", "FI"), ("/api/co/auto/run", "CO"), ("/api/hr/auto/decide", "HR"),
                           ("/api/tax/auto/run", "FI"), ("/api/customs/auto/run", "CU"), ("/api/md/auto/run", "MD")):
            self.assertEqual(auth.area_of_path(path), area, path)
        from auto import hr, production
        c = standard()
        d = hr.run(c, "HRADMIN")
        with self.assertRaises(MMError):                                # an HR task through the production agent
            production.decide(c, [tasks(d, "LEV", "ACTION")[0]["id"]], "PLANNER")


if __name__ == "__main__":
    unittest.main()
