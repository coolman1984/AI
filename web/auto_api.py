"""JSON API of the Automation module: one agent per module.
The path prefix decides the authorization area: /api/pur/ (purchasing), /api/sd/ (sales),
/api/wm/ (warehouse). The routes are written out so that docs/API.md lists every one."""
from auto import procurement, sales, warehouse
from mm.util import amt_out

from .server import db, route


def _out(d):
    for t in d.get("tasks", []) + d.get("decisions", []):
        t["value"] = amt_out(t["value"] or 0)
    for r in d.get("runs", []):
        r["value_done"] = amt_out(r["value_done"] or 0)
    return d


def _today(agent):
    return _out(agent.today(db()))


def _run(agent, req):
    return _out(agent.run(db(), req.user, req.body.get("werks") or "1000"))


def _decide(agent, req):
    b = req.body
    return agent.decide(db(), b.get("ids"), req.user, approve=b.get("approve", True) is not False,
                        reason=str(b.get("reason") or ""))


def _log(agent, q):
    return _out(agent.history(db(), q.get("limit") or 30))


# ------------------------------------------------------------------ Agent procurement
@route("GET", "/api/pur/auto/today")
def auto_today(req, q):
    return _today(procurement)


@route("POST", "/api/pur/auto/run")
def auto_run(req, q):
    return _run(procurement, req)


@route("POST", "/api/pur/auto/decide")
def auto_decide(req, q):
    return _decide(procurement, req)


@route("GET", "/api/pur/auto/log")
def auto_log(req, q):
    return _log(procurement, q)


# ------------------------------------------------------------------ Agent sales
@route("GET", "/api/sd/auto/today")
def auto_sd_today(req, q):
    return _today(sales)


@route("POST", "/api/sd/auto/run")
def auto_sd_run(req, q):
    return _run(sales, req)


@route("POST", "/api/sd/auto/decide")
def auto_sd_decide(req, q):
    return _decide(sales, req)


@route("GET", "/api/sd/auto/log")
def auto_sd_log(req, q):
    return _log(sales, q)


# ------------------------------------------------------------------ Agent warehouse
@route("GET", "/api/wm/auto/today")
def auto_mm_today(req, q):
    return _today(warehouse)


@route("POST", "/api/wm/auto/run")
def auto_mm_run(req, q):
    return _run(warehouse, req)


@route("POST", "/api/wm/auto/decide")
def auto_mm_decide(req, q):
    return _decide(warehouse, req)


@route("GET", "/api/wm/auto/log")
def auto_mm_log(req, q):
    return _log(warehouse, q)
