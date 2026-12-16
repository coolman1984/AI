"""The common part of every agent: a run prepares tasks, a person approves or rejects them, the history.

An agent module has
  AGENT    short code stored on the runs and tasks (PUR, SD, MM)
  STEPS    ((code, fixed English title), ...) - the processes in screen order
  Run      a subclass of core.Run whose scan() adds the tasks
  execute(conn, payload, user) -> result text   (runs the engine behind an approved task)
A task belongs to its agent: approving through another agent is refused (each agent has its own
authorization area).
"""
import datetime
import json

from mm import util as clock
from mm.db import transaction
from mm.util import MMError, now_ts, parse_int

STATUS = {"OPEN": "Waiting for you", "DONE": "Done", "REJECTED": "Rejected", "FAILED": "Not possible",
          "CLOSED": "Replaced by a newer run"}


def q(m, meins=""):
    v = ("%.3f" % (m / 1000.0)).rstrip("0").rstrip(".")
    return (v + " " + (meins or "")).strip()


def a(c):
    return "{:,.2f}".format(c / 100.0)


def day(d, n):
    return (datetime.date.fromisoformat(d) + datetime.timedelta(days=n)).isoformat()


class Run:
    def __init__(self, conn, werks, today):
        self.conn, self.werks, self.day, self.tasks = conn, werks, today, []

    def add(self, step, kind, what, obj="", obj_text="", value=0, why="", facts=(), payload=None,
            tcode="", tid=""):
        self.tasks.append(dict(step=step, kind=kind, what=what, obj=obj or "", obj_text=obj_text or "",
                               value=int(value or 0), why=why, facts=[list(f) for f in facts], payload=payload,
                               tcode=tcode, tid=tid or ""))

    def scan(self):
        raise NotImplementedError


def run(conn, agent, user, werks="1000"):
    """The button: closes the open tasks of the last run of this agent and prepares today's tasks."""
    werks = (werks or "1000").strip().upper()
    if not conn.execute("SELECT 1 FROM plant WHERE werks=?", (werks,)).fetchone():
        raise MMError("Plant %s does not exist" % werks, "ZA", "001")
    r = agent.Run(conn, werks, clock.today().isoformat())
    r.scan()
    order = {s: n for n, (s, _) in enumerate(agent.STEPS)}
    r.tasks.sort(key=lambda t: (order[t["step"]], t["kind"] != "ACTION"))
    with transaction(conn):
        conn.execute("UPDATE auto_task SET status='CLOSED' WHERE agent=? AND status='OPEN'", (agent.AGENT,))
        acts = sum(t["kind"] == "ACTION" for t in r.tasks)
        cur = conn.execute("INSERT INTO auto_run (agent,werks,day,actions,infos,usnam,ts) VALUES (?,?,?,?,?,?,?)",
                           (agent.AGENT, werks, r.day, acts, len(r.tasks) - acts, user, now_ts()))
        rid = cur.lastrowid
        for t in r.tasks:
            conn.execute("INSERT INTO auto_task (run_id,agent,step,kind,what,obj,obj_text,value,why,facts,payload,"
                         "tcode,tid,status) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (rid, agent.AGENT, t["step"], t["kind"], t["what"], t["obj"], t["obj_text"], t["value"],
                          t["why"], json.dumps(t["facts"], ensure_ascii=False),
                          json.dumps(t["payload"]) if t["payload"] else None, t["tcode"], t["tid"],
                          "OPEN" if t["kind"] == "ACTION" else "DONE"))
    return today(conn, agent)


def _task(row):
    d = dict(row)
    d["facts"] = json.loads(d["facts"] or "[]")
    d.pop("payload", None)
    return d


def today(conn, agent):
    """the latest run of the agent and its tasks"""
    steps = [list(s) for s in agent.STEPS]
    run_ = conn.execute("SELECT * FROM auto_run WHERE agent=? ORDER BY id DESC LIMIT 1", (agent.AGENT,)).fetchone()
    if not run_:
        return {"run": None, "tasks": [], "steps": steps, "status": STATUS}
    tasks = [_task(t) for t in conn.execute("SELECT * FROM auto_task WHERE run_id=? ORDER BY id", (run_["id"],))]
    return {"run": dict(run_), "tasks": tasks, "steps": steps, "status": STATUS}


def decide(conn, agent, ids, user, approve=True, reason=""):
    """Approve (run) or reject the selected open tasks; each task on its own - one failing task does not stop
    the others. Returns the result per task."""
    if not isinstance(ids, (list, tuple)) or not ids:
        raise MMError("Select at least one task", "ZA", "002")
    ids = [parse_int(i, "task") for i in ids]
    for tid in ids:
        t = conn.execute("SELECT agent FROM auto_task WHERE id=?", (tid,)).fetchone()
        if not t:
            raise MMError("Task %s does not exist" % tid, "ZA", "003")
        if t["agent"] != agent.AGENT:
            raise MMError("Task %s belongs to another agent" % tid, "ZA", "004")
    out = []
    for tid in ids:
        t = conn.execute("SELECT * FROM auto_task WHERE id=?", (tid,)).fetchone()
        if t["kind"] != "ACTION" or t["status"] != "OPEN":
            out.append({"id": tid, "status": t["status"], "result": "Task is not open"})
            continue
        if not approve:
            status, result = "REJECTED", (reason or "").strip()[:200] or "Rejected"
        else:
            try:
                with transaction(conn):
                    result = agent.execute(conn, json.loads(t["payload"]), user)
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


def history(conn, agent, limit=30):
    """the runs of the agent and what happened with their tasks"""
    limit = parse_int(limit, "number of runs", 1, 365, default=30)
    out = []
    for r in conn.execute("SELECT * FROM auto_run WHERE agent=? ORDER BY id DESC LIMIT ?",
                          (agent.AGENT, limit)).fetchall():
        d = dict(r)
        for s in STATUS:
            d[s.lower()] = 0
        for k, n in conn.execute("SELECT status, COUNT(*) FROM auto_task WHERE run_id=? AND kind='ACTION' "
                                 "GROUP BY status", (r["id"],)):
            d[k.lower()] = n
        d["value_done"] = conn.execute("SELECT COALESCE(SUM(value),0) FROM auto_task WHERE run_id=? AND "
                                       "status='DONE' AND kind='ACTION'", (r["id"],)).fetchone()[0]
        out.append(d)
    decisions = [_task(t) for t in conn.execute(
        "SELECT * FROM auto_task WHERE agent=? AND kind='ACTION' AND decided_by IS NOT NULL ORDER BY decided_ts DESC, "
        "id DESC LIMIT 200", (agent.AGENT,))]
    return {"runs": out, "decisions": decisions, "status": STATUS}


def prev_period(d):
    """(year, month) of the month before the business date d (ISO text)"""
    y, m = int(d[:4]), int(d[5:7])
    return (y - 1, 12) if m == 1 else (y, m - 1)


def closing_steps(run, step, status, why):
    """Month-end checklists (FI / CO / HR closing status): every open step becomes information"""
    per = "%02d/%04d" % (status["perio"], status["gjahr"])
    for s in status["steps"]:
        if s["status"] == "open":
            run.add(step, "INFO", s["step"], per, "", 0, why, [("Period", per), ("Status", s["info"])], None,
                    s["tcode"], "")


def wrappers(module):
    """run / today / decide / history of an agent module (the module passes itself)"""
    return (lambda conn, user, werks="1000": run(conn, module, user, werks),
            lambda conn: today(conn, module),
            lambda conn, ids, user, approve=True, reason="": decide(conn, module, ids, user, approve, reason),
            lambda conn, limit=30: history(conn, module, limit))
