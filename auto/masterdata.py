"""Agent master data (ZAUTO_MD): materials, customers and vendors with missing or risky data (the same
checks as the master data cockpit) and possible duplicates. Information only: the data owner
corrects the record (MM02 / XD02 / XK02)."""
import sys

from md import reports

from . import core

AGENT = "MD"
STEPS = (("MAT", "Materials"), ("CUS", "Customers"), ("VEN", "Vendors"), ("DUP", "Duplicates"))
TOP = 40
STEP_OF = {"Material": "MAT", "Customer": "CUS", "Vendor": "VEN"}
WHAT = {("Material", "E"): "Material master must be fixed", ("Material", "W"): "Material master should be checked",
        ("Customer", "E"): "Customer master must be fixed", ("Customer", "W"): "Customer master should be checked",
        ("Vendor", "E"): "Vendor master must be fixed", ("Vendor", "W"): "Vendor master should be checked"}


class Run(core.Run):
    def scan(self):
        c = self.conn
        issues = []
        reports.material_issues(c, issues)
        reports.partner_issues(c, issues)
        per = {}
        for i in issues:
            if i["obj"] in STEP_OF:
                per.setdefault((i["obj"], i["key"]), []).append(i)
        count = {}
        for (obj, key), lst in sorted(per.items(), key=lambda kv: (min(x["sev"] for x in kv[1]), kv[0])):
            count[obj] = count.get(obj, 0) + 1
            if count[obj] > TOP:
                continue
            sev = "E" if any(x["sev"] == "E" for x in lst) else "W"
            self.add(STEP_OF[obj], "INFO", WHAT[(obj, sev)], key, lst[0]["name"], max(x["value"] or 0 for x in lst),
                     "Wrong master data stops postings, invoices or payments later",
                     [("Issue", x["issue"]) for x in lst], None, lst[0]["tcode"], "")
        for d in reports.duplicates(c):
            self.add("DUP", "INFO", "Possible duplicate", d["keys"], d["obj"], 0,
                     "Two records for one partner split the open items and the credit limit",
                     [("Same", d["field"]), ("Value", d["value"])], None,
                     "XK03" if d["obj"] == "Vendor" else "XD03", "")


def execute(conn, p, user):
    raise core.MMError("Unknown task", "ZA", "012")


run, today, decide, history = core.wrappers(sys.modules[__name__])
