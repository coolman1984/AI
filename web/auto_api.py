"""JSON API of the Automation module: one agent per module.
The path prefix decides the authorization area: /api/pur/ (purchasing), /api/sd/ (sales),
/api/wm/ (warehouse), /api/pp/, /api/qm/, /api/pm/, /api/fi/, /api/co/,
/api/hr/, /api/tax/, /api/customs/, /api/md/. The routes are written out so that docs/API.md lists every one."""
from auto import (controlling, customs, finance, hr, maintenance, masterdata, procurement, production,
                  quality, sales, taxes, warehouse)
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


# ------------------------------------------------------------------ Agent production
@route("GET", "/api/pp/auto/today")
def auto_pp_today(req, q):
    return _today(production)


@route("POST", "/api/pp/auto/run")
def auto_pp_run(req, q):
    return _run(production, req)


@route("POST", "/api/pp/auto/decide")
def auto_pp_decide(req, q):
    return _decide(production, req)


@route("GET", "/api/pp/auto/log")
def auto_pp_log(req, q):
    return _log(production, q)


# ------------------------------------------------------------------ Agent quality
@route("GET", "/api/qm/auto/today")
def auto_qm_today(req, q):
    return _today(quality)


@route("POST", "/api/qm/auto/run")
def auto_qm_run(req, q):
    return _run(quality, req)


@route("POST", "/api/qm/auto/decide")
def auto_qm_decide(req, q):
    return _decide(quality, req)


@route("GET", "/api/qm/auto/log")
def auto_qm_log(req, q):
    return _log(quality, q)


# ------------------------------------------------------------------ Agent maintenance
@route("GET", "/api/pm/auto/today")
def auto_pm_today(req, q):
    return _today(maintenance)


@route("POST", "/api/pm/auto/run")
def auto_pm_run(req, q):
    return _run(maintenance, req)


@route("POST", "/api/pm/auto/decide")
def auto_pm_decide(req, q):
    return _decide(maintenance, req)


@route("GET", "/api/pm/auto/log")
def auto_pm_log(req, q):
    return _log(maintenance, q)


# ------------------------------------------------------------------ Agent finance
@route("GET", "/api/fi/auto/today")
def auto_fi_today(req, q):
    return _today(finance)


@route("POST", "/api/fi/auto/run")
def auto_fi_run(req, q):
    return _run(finance, req)


@route("POST", "/api/fi/auto/decide")
def auto_fi_decide(req, q):
    return _decide(finance, req)


@route("GET", "/api/fi/auto/log")
def auto_fi_log(req, q):
    return _log(finance, q)


# ------------------------------------------------------------------ Agent controlling
@route("GET", "/api/co/auto/today")
def auto_co_today(req, q):
    return _today(controlling)


@route("POST", "/api/co/auto/run")
def auto_co_run(req, q):
    return _run(controlling, req)


@route("POST", "/api/co/auto/decide")
def auto_co_decide(req, q):
    return _decide(controlling, req)


@route("GET", "/api/co/auto/log")
def auto_co_log(req, q):
    return _log(controlling, q)


# ------------------------------------------------------------------ Agent HR
@route("GET", "/api/hr/auto/today")
def auto_hr_today(req, q):
    return _today(hr)


@route("POST", "/api/hr/auto/run")
def auto_hr_run(req, q):
    return _run(hr, req)


@route("POST", "/api/hr/auto/decide")
def auto_hr_decide(req, q):
    return _decide(hr, req)


@route("GET", "/api/hr/auto/log")
def auto_hr_log(req, q):
    return _log(hr, q)


# ------------------------------------------------------------------ Agent taxes
@route("GET", "/api/tax/auto/today")
def auto_tax_today(req, q):
    return _today(taxes)


@route("POST", "/api/tax/auto/run")
def auto_tax_run(req, q):
    return _run(taxes, req)


@route("POST", "/api/tax/auto/decide")
def auto_tax_decide(req, q):
    return _decide(taxes, req)


@route("GET", "/api/tax/auto/log")
def auto_tax_log(req, q):
    return _log(taxes, q)


# ------------------------------------------------------------------ Agent customs
@route("GET", "/api/customs/auto/today")
def auto_cu_today(req, q):
    return _today(customs)


@route("POST", "/api/customs/auto/run")
def auto_cu_run(req, q):
    return _run(customs, req)


@route("POST", "/api/customs/auto/decide")
def auto_cu_decide(req, q):
    return _decide(customs, req)


@route("GET", "/api/customs/auto/log")
def auto_cu_log(req, q):
    return _log(customs, q)


# ------------------------------------------------------------------ Agent master data
@route("GET", "/api/md/auto/today")
def auto_md_today(req, q):
    return _today(masterdata)


@route("POST", "/api/md/auto/run")
def auto_md_run(req, q):
    return _run(masterdata, req)


@route("POST", "/api/md/auto/decide")
def auto_md_decide(req, q):
    return _decide(masterdata, req)


@route("GET", "/api/md/auto/log")
def auto_md_log(req, q):
    return _log(masterdata, q)
