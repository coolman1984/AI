"""Backups (ZBACKUP): a daily copy of the database while NERP runs, a second copy in a
folder outside the program folder (USB disk, network share or a cloud-sync folder), and a
restore test that proves a copy can really be read back.

Times are real wall-clock times (not the business date): a backup belongs to the moment the
file was written. Every step is written to backup_log; status() turns it into traffic lights.
"""
import glob
import os
import shutil
import sqlite3
import tempfile
import time

from mm.db import atomic, backup as db_backup, rows, transaction
from mm.util import MMError

KEEP_DEFAULT = 14
STALE_HOURS = 26            # no good backup for so long -> red


def _real_ts():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def db_file(conn):
    for r in conn.execute("PRAGMA database_list"):
        if r[1] == "main":
            return r[2] or ""
    return ""


def _setting(conn, key, default=""):
    r = conn.execute("SELECT value FROM settings WHERE key=?", ("backup_" + key,)).fetchone()
    return r[0] if r and r[0] is not None else default


def settings(conn):
    keep = _setting(conn, "keep", str(KEEP_DEFAULT))
    return {"copy_dir": _setting(conn, "copy_dir"), "keep": int(keep) if keep.isdigit() else KEEP_DEFAULT,
            "folder": os.path.join(os.path.dirname(db_file(conn)) or ".", "backup")}


@atomic
def save_settings(conn, data, user):
    if not isinstance(data, dict):
        raise MMError("Enter the backup settings", "BC", "010")
    copy_dir = str(data.get("copy_dir") or "").strip()
    if copy_dir:
        if not os.path.isabs(copy_dir):
            raise MMError("Enter the full path of the second backup folder (e.g. E:\\NERP-Backup)", "BC", "011")
        if not os.path.isdir(copy_dir):
            raise MMError("Folder %s does not exist - create it first (USB disk, network share "
                          "or cloud-sync folder)" % copy_dir, "BC", "012")
        here = os.path.dirname(os.path.abspath(db_file(conn)))
        if os.path.abspath(copy_dir).startswith(here):
            raise MMError("The second copy must be outside the NERP data folder, otherwise one "
                          "broken disk loses both copies", "BC", "013")
        probe = os.path.join(copy_dir, ".nerp_write_test")
        try:
            with open(probe, "w") as f:
                f.write("ok")
            os.remove(probe)
        except OSError:
            raise MMError("NERP cannot write into %s" % copy_dir, "BC", "014")
    keep = str(data.get("keep") or KEEP_DEFAULT).strip()
    if not keep.isdigit() or not 3 <= int(keep) <= 365:
        raise MMError("Keep between 3 and 365 backups", "BC", "015")
    for k, v in (("copy_dir", copy_dir), ("keep", keep)):
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?,?)", ("backup_" + k, v))
    from sec import auth
    auth.audit(conn, user, "CHANGE", "BACKUP", "settings", "copy=%s keep=%s" % (copy_dir or "-", keep))
    return settings(conn)


def check_file(path):
    """Open a backup on its own and read it completely: integrity + every table counted."""
    con = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
    try:
        if con.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("integrity check failed")
        names = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' "
                                           "AND name NOT LIKE 'sqlite_%'")]
        recs = sum(con.execute('SELECT COUNT(*) FROM "%s"' % n).fetchone()[0] for n in names)
        if "usr" not in names or "settings" not in names:
            raise ValueError("this is not a NERP database")
        return len(names), recs
    finally:
        con.close()


def _log(conn, kind, path, ok, copy="", tables=0, recs=0, msg="", user=""):
    """The file work runs outside any transaction (other users keep posting); only this
    short log entry is a write."""
    size = os.path.getsize(path) if path and os.path.exists(path) else 0
    with transaction(conn):
        conn.execute("INSERT INTO backup_log (ts,kind,file,size,ok,copy,tables,records,msg,usnam) "
                     "VALUES (?,?,?,?,?,?,?,?,?,?)",
                          (_real_ts(), kind, path or "", size, 1 if ok else 0, copy, tables, recs, msg[:300], user or ""))


def _prune(folder, keep):
    for old in sorted(glob.glob(os.path.join(folder, "mm_*.db")))[:-keep]:
        for f in (old, old + "-wal", old + "-shm"):
            try:
                os.remove(f)
            except OSError:
                pass


def run(conn, user="SYSTEM", kind="DAILY"):
    """Back up now: write the copy, read it back, copy it to the second folder."""
    st = settings(conn)
    src = db_file(conn)
    if not src:
        raise MMError("This database has no file (in-memory) - nothing to back up", "BC", "016")
    path, copy, tables, recs = None, "", 0, 0
    try:
        path = db_backup(src, keep=st["keep"])
        tables, recs = check_file(path)
        if st["copy_dir"]:
            copy = os.path.join(st["copy_dir"], os.path.basename(path))
            shutil.copy2(path, copy)
            if os.path.getsize(copy) != os.path.getsize(path):
                raise OSError("the second copy is incomplete")
            _prune(st["copy_dir"], st["keep"])
    except (OSError, ValueError, sqlite3.Error) as e:
        _log(conn, kind, path, False, copy, tables, recs, str(e), user)
        return {"ok": False, "file": path, "copy": copy, "message": "Backup failed: %s" % e}
    _log(conn, kind, path, True, copy, tables, recs,
         "" if copy else "no second folder set - the copy is only on this computer", user)
    return {"ok": True, "file": path, "copy": copy, "tables": tables, "records": recs,
            "message": "Backup written and checked: %d tables, %d records%s"
                       % (tables, recs, " - second copy in " + st["copy_dir"] if copy else "")}


def files(conn):
    st = settings(conn)
    out = []
    for p in sorted(glob.glob(os.path.join(st["folder"], "mm_*.db")), reverse=True):
        name = os.path.basename(p)
        out.append({"name": name, "size": os.path.getsize(p),
                    "copied": bool(st["copy_dir"]) and os.path.exists(os.path.join(st["copy_dir"], name))})
    return out


def restore_test(conn, name, user):
    """Restore a backup into a scratch file (never over the live data) and read it fully."""
    st = settings(conn)
    name = os.path.basename(str(name or "").strip())
    path = os.path.join(st["folder"], name)
    if not name.startswith("mm_") or not name.endswith(".db") or not os.path.exists(path):
        raise MMError("Backup %s does not exist" % (name or "?"), "BC", "017")
    tmp = tempfile.mkdtemp(prefix="nerp_restore_")
    target = os.path.join(tmp, "restore_test.db")
    try:
        src = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
        out = sqlite3.connect(target)
        try:
            src.backup(out)
            out.execute("PRAGMA journal_mode = DELETE")
        finally:
            out.close()
            src.close()
        tables, recs = check_file(target)
    except (OSError, ValueError, sqlite3.Error) as e:
        _log(conn, "RESTORE_TEST", path, False, msg=str(e), user=user)
        return {"ok": False, "message": "Restore test FAILED for %s: %s" % (name, e)}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    _log(conn, "RESTORE_TEST", path, True, tables=tables, recs=recs, user=user)
    return {"ok": True, "tables": tables, "records": recs,
            "message": "Restore test passed: %s can be restored (%d tables, %d records)" % (name, tables, recs)}


def due(conn):
    """True when today (real date) has no successful backup yet."""
    r = conn.execute("SELECT MAX(ts) FROM backup_log WHERE ok=1 AND kind IN ('DAILY','MANUAL')").fetchone()[0]
    return not r or r[:10] < time.strftime("%Y-%m-%d")


def status(conn):
    st = settings(conn)
    log = rows(conn.execute("SELECT * FROM backup_log ORDER BY id DESC LIMIT 30"))
    last = next((x for x in log if x["ok"] and x["kind"] in ("DAILY", "MANUAL")), None)
    test = next((x for x in log if x["kind"] == "RESTORE_TEST"), None)
    now = time.time()

    def age_h(x):
        try:
            return (now - time.mktime(time.strptime(x["ts"], "%Y-%m-%d %H:%M:%S"))) / 3600.0
        except (TypeError, ValueError):
            return 1e9
    checks = [
        ("backup", "Daily backup",
         "red" if not last or age_h(last) > STALE_HOURS else "green",
         "Last good backup %s" % last["ts"] if last else "No backup yet - press 'Back up now'"),
        ("copy", "Second copy outside this computer",
         "green" if st["copy_dir"] and last and last["copy"] else ("red" if not st["copy_dir"] else "yellow"),
         st["copy_dir"] or "Not set - a broken disk would lose the data AND the backups"),
        ("test", "Restore test",
         "green" if test and test["ok"] and age_h(test) < 24 * 31 else ("red" if test and not test["ok"] else "yellow"),
         ("Last test %s: %s" % (test["ts"], "passed" if test["ok"] else "FAILED")) if test
         else "Never tested - test one backup every month"),
    ]
    return {"settings": st, "checks": [dict(key=k, text=t, light=l, info=i) for k, t, l, i in checks],
            "files": files(conn), "log": log}


def scheduler(db_factory, every_s=1800):
    """Background thread body: a backup each day while the server runs (checked every 30 min)."""
    import logging
    log = logging.getLogger("nerp.backup")
    while True:
        try:
            conn = db_factory()
            if due(conn):
                res = run(conn, "SYSTEM", "DAILY")
                log.info(res["message"])
        except Exception:           # a failing backup must never stop the server
            log.exception("scheduled backup failed")
        time.sleep(every_s)
