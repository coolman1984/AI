"""JSON API of the Automation module: Agent procurement (ZAUTO_PUR, ZAUTO_LOG).
The paths start with /api/pur/ so the purchasing authorization area applies."""
from auto import procurement
from mm.util import amt_out

from .server import db, route


def _out(d):
    for t in d.get("tasks", []) + d.get("decisions", []):
        t["value"] = amt_out(t["value"] or 0)
    for r in d.get("runs", []):
        r["value_done"] = amt_out(r["value_done"] or 0)
    return d


@route("GET", "/api/pur/auto/today")
def auto_today(req, q):
    return _out(procurement.today(db()))


@route("POST", "/api/pur/auto/run")
def auto_run(req, q):
    return _out(procurement.run(db(), req.user, req.body.get("werks") or "1000"))


@route("POST", "/api/pur/auto/decide")
def auto_decide(req, q):
    b = req.body
    return procurement.decide(db(), b.get("ids"), req.user, approve=b.get("approve", True) is not False,
                              reason=str(b.get("reason") or ""))


@route("GET", "/api/pur/auto/log")
def auto_log(req, q):
    return _out(procurement.history(db(), q.get("limit") or 30))
