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


if __name__ == "__main__":
    unittest.main()
