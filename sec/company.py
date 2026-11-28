"""Company profile (ZCOMPANY): the name, address and registration numbers printed on
every form (purchase order, invoice, delivery note, packing list ...), on the audit pack
and on the tax review sheet. Stored in the settings table; until it is maintained the
customizing default (fi.config.BUTXT) is used.
"""
from mm.db import atomic
from mm.util import MMError

FIELDS = (("name", "Company name", 80), ("address", "Address", 160), ("tax_reg", "Tax registration number", 30),
          ("comm_reg", "Commercial register number", 30), ("phone", "Phone", 40), ("email", "E-mail", 80),
          ("website", "Website", 80))


def _defaults():
    from fi.config import BUTXT
    return {"name": BUTXT, "address": "Cairo, Egypt", "tax_reg": "100-200-300", "comm_reg": "",
            "phone": "", "email": "", "website": ""}


def get(conn):
    out = _defaults()
    for r in conn.execute("SELECT key, value FROM settings WHERE key LIKE 'company_%'"):
        k = r["key"][8:]
        if k in out and r["value"] is not None:
            out[k] = r["value"]
    return out


def name(conn):
    return get(conn)["name"]


@atomic
def save(conn, data, user):
    if not isinstance(data, dict):
        raise MMError("Enter the company data", "BC", "001")
    cur = get(conn)
    for key, label, size in FIELDS:
        if key not in data:
            continue
        v = " ".join(str(data.get(key) or "").split())
        if len(v) > size:
            raise MMError("%s: at most %d characters" % (label, size), "BC", "002")
        cur[key] = v
    if not cur["name"]:
        raise MMError("Enter the company name - it is printed on every form", "BC", "003")
    if cur["email"] and ("@" not in cur["email"] or " " in cur["email"]):
        raise MMError("The e-mail address is not valid", "BC", "004")
    for key, _l, _s in FIELDS:
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?,?)", ("company_" + key, cur[key]))
    from sec import auth
    auth.audit(conn, user, "CHANGE", "COMPANY", "profile", cur["name"])
    return cur
