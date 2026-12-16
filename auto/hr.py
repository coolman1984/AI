"""Agent HR (ZAUTO_HR): leave requests to decide, people events of the next 30 days (probation,
contract end, retirement, service anniversaries) and the payroll month-end of the last month.
On approval it approves leave requests; salaries, contracts and terminations stay with HR."""
import sys

from hr import engine, extras

from . import core

AGENT = "HR"
STEPS = (("LEV", "Leave requests"), ("EVT", "Upcoming events"), ("CLS", "Payroll month-end"))
EVENTS = {"Probation ends": "Confirm the employment or end it before this date",
          "Contract ends": "Renew the contract or prepare the leaving (PA40)",
          "Retirement age": "Plan the successor and the leaving"}


class Run(core.Run):
    def scan(self):
        c = self.conn
        for a in engine.absences(c, status="R"):
            q = engine.quota(c, a["pernr"], int(a["begda"][:4]))
            left = q["remaining"] if engine.ABSENCE_TYPES.get(a["awart"], {}).get("quota") == "ANN" else None
            facts = [("Type", a["type_text"]), ("From", a["begda"]), ("To", a["endda"]), ("Days", str(a["days"]))]
            if left is not None:
                facts.append(("Days left", str(left)))
            if a["reason"]:
                facts.append(("Reason", a["reason"]))
            self.add("LEV", "ACTION", "Approve leave request", a["pernr"], a["name"], 0,
                     "Rejecting here keeps the request open - reject it in ZLEAVE with a reason", facts,
                     {"do": "leave", "id": a["id"]}, "ZLEAVE", "")
        for e in extras.events(c, self.day, 30)["rows"]:
            anniversary = e["typ"] not in EVENTS
            self.add("EVT", "INFO", "Service anniversary" if anniversary else e["typ"], e["pernr"], e["name"], 0,
                     "Recognition" if anniversary else EVENTS[e["typ"]],
                     [("Date", e["date"]), ("Days", str(e["days"])), ("Department", e["org"])]
                     + ([("Event", e["typ"])] if anniversary else []), None, "PA20", "")
        y, m = core.prev_period(self.day)
        st = extras.status(c, y, m)
        st["steps"] = [s for s in st["steps"] if s["tcode"] != "ZLEAVE"]
        core.closing_steps(self, "CLS", st, "Payroll step not done yet")


def execute(conn, p, user):
    if p.get("do") == "leave":
        engine.decide_absence(conn, p["id"], True, user)
        return "Leave request approved"
    raise core.MMError("Unknown task", "ZA", "012")


run, today, decide, history = core.wrappers(sys.modules[__name__])
