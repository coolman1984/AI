"""Start NERP:   python run.py   [options]

Normally started by double-clicking "Start NERP.bat" (Windows): the server
runs hidden in the background, the browser opens, and the server stops by
itself a few seconds after the last browser tab is closed.

Options:
  --reset          delete the database and load fresh demo data
  --empty          an empty system for real data (no demo data, also on later starts)
  --demo ceramic   with --reset: the ceramic tile factory demo instead of the standard demo
  --port N         port (default 8080)
  --no-browser     do not open the browser
  --keep-running   do not stop when the browser tabs are closed
  --backup         copy the database to data/backup (also done daily and before --reset)
  --restore FILE   restore a backup copy
  --server         network server for several PCs: logon always on, runs until stopped,
                   other PCs open http(s)://<this PC name>:PORT  (see "Start NERP Server.bat")
  --cert F --key F with --server: HTTPS with this certificate and private key (PEM files)
  --hosts a,b      with --server: extra names / addresses the clients use for this PC
"""
import argparse
import json
import os
import sys
import threading
import urllib.request
import webbrowser

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

# Started with pythonw (no console window): send all output to a log file.
if sys.stdout is None or sys.stderr is None:
    os.makedirs(os.path.join(ROOT, "data"), exist_ok=True)
    _log = open(os.path.join(ROOT, "data", "server.log"), "a", encoding="utf-8",
                buffering=1)
    sys.stdout = sys.stderr = _log

from mm import seed  # noqa: E402
from mm.db import DEFAULT_DB, backup, connect, integrity_ok, restore  # noqa: E402
from web.server import serve  # noqa: E402


def server_hosts(port, extra=""):
    """Host names the browsers of the other PCs may use for this server (Host header check)."""
    import socket
    names = {"localhost", "127.0.0.1"}
    try:
        hn = socket.gethostname()
        names |= {hn, hn.lower(), socket.getfqdn(), socket.getfqdn().lower()}
        names |= set(socket.gethostbyname_ex(hn)[2])
    except OSError:
        pass
    try:                                   # the address of the network card that leads outside
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        names.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    names |= {h.strip() for h in (extra or "").split(",") if h.strip()}
    return sorted("%s:%d" % (n, port) for n in names if n)


def start_backups():
    """Daily backup while NERP runs (first one at start), logged in ZBACKUP."""
    from sec.backups import scheduler
    from web.server import db as _db
    threading.Thread(target=scheduler, args=(_db,), daemon=True, name="nerp-backup").start()


def setup_log():
    from mm.log import setup
    return setup()


def show_startup_error(host, port, err):
    """Serve one page that explains the problem (the server runs without a console)."""
    import html
    from http.server import BaseHTTPRequestHandler, HTTPServer
    page = ("<!doctype html><meta charset='utf-8'><title>NERP</title><body style='font-family:"
            "Arial;margin:40px'><h2>NERP could not start</h2><p>%s</p><p>Details are in "
            "<code>data/mm_core.log</code>. Restore a backup with <code>run.py --restore</code> or "
            "load fresh demo data with <code>tools\\Reset - fresh demo data.bat</code>.</p>"
            % html.escape(str(err))).encode("utf-8")

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(500)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page)))
            self.end_headers()
            self.wfile.write(page)

        def log_message(self, *a):
            pass
    try:
        srv = HTTPServer((host, port), H)
    except OSError:
        return
    threading.Timer(0.5, lambda: webbrowser.open("http://localhost:%d" % port)).start()
    threading.Timer(120, srv.shutdown).start()     # do not stay forever
    srv.serve_forever()


def running_info(port):
    """what runs on the port: the info of a NERP server (with its program folder), {} for an
    old NERP version without that info, None if nothing (no NERP) answers."""
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/api/gui/info" % port, timeout=2) as r:
            d = json.loads(r.read().decode("utf-8"))
            if isinstance(d, dict) and d.get("product"):
                return d
    except Exception:  # noqa - old version or nothing running
        pass
    return {"product": "NERP (older version)"} if already_running(port) else None


def start_decision(info, root):
    """start: nothing runs; open: this copy runs already; restart: another / older copy runs"""
    if not info:
        return "start"
    r = info.get("root")
    if r and os.path.normcase(os.path.abspath(r)) == os.path.normcase(os.path.abspath(root)):
        return "open"
    return "restart"


def _message(text):
    print(text)
    try:
        import tkinter as tk
        from tkinter import messagebox
        w = tk.Tk()
        w.withdraw()
        messagebox.showwarning("NERP", text)
        w.destroy()
    except Exception:  # noqa - no Tk: the console / log is all we have
        pass


def already_running(port):
    """True if NERP already answers on this port."""
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/api/office/status" % port,
                                    timeout=2) as r:
            return "available" in json.loads(r.read().decode("utf-8"))
    except Exception:
        return False


def stop_running(port):
    """Ask a running NERP to stop and wait until the port is free."""
    import time
    try:
        req = urllib.request.Request("http://127.0.0.1:%d/api/shutdown" % port, data=b"{}", method="POST",
                                     headers={"Content-Type": "application/json"})   # the server wants JSON
        urllib.request.urlopen(req, timeout=3).read()
    except Exception:
        pass
    for _ in range(40):
        if not already_running(port):
            time.sleep(0.5)
            return
        time.sleep(0.25)


def _first_users(conn, db_path):
    """A database without users (older version or --empty): demo users when it holds
    the demo data, otherwise ADMIN with a one-time password in data/first_login.txt."""
    from sec import users
    demo = bool(conn.execute("SELECT COUNT(*) FROM plant").fetchone()[0]) and \
        bool(conn.execute("SELECT COUNT(*) FROM customer WHERE kunnr='C1001'").fetchone()[0])
    pw = users.bootstrap(conn, demo)
    note = os.path.join(os.path.dirname(os.path.abspath(db_path)), "first_login.txt")
    if pw:
        with open(note, "w", encoding="utf-8") as f:
            f.write("NERP - first logon\n\nUser: ADMIN\nOne-time password: %s\n\n"
                    "You must choose a new password at the first logon. Delete this file "
                    "afterwards.\n" % pw)
        print("First logon: user ADMIN, one-time password in", note)
    elif demo and conn.execute("SELECT COUNT(*) FROM usr").fetchone()[0]:
        print("Demo users: ADMIN / admin, SALES1 / sales1, BUYER1 / buyer1 ... (password = user name)")


def main():
    ap = argparse.ArgumentParser(description="NERP - inventory management")
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--reset", action="store_true")
    ap.add_argument("--empty", action="store_true")
    ap.add_argument("--demo", choices=["standard", "ceramic"], default="standard",
                    help="with --reset: which demo company to load (ceramic = tile factory)")
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--no-open", action="store_true",
                    help="do not open the browser, but stop when the last window closes (desktop launchers)")
    ap.add_argument("--keep-running", action="store_true")
    ap.add_argument("--backup", action="store_true", help="copy the database to data/backup and exit")
    ap.add_argument("--restore", metavar="FILE", help="restore a backup (stops a running server)")
    ap.add_argument("--dev", action="store_true",
                    help="developer mode: no logon, the X-User header names the user (tests, tools)")
    ap.add_argument("--login", action="store_true",
                    help="force user logon (otherwise: on when data/login_on.flag exists)")
    ap.add_argument("--server", action="store_true",
                    help="network server for several PCs (logon always on, runs until stopped)")
    ap.add_argument("--cert", help="with --server: certificate file (PEM) for HTTPS")
    ap.add_argument("--key", help="with --server: private key file (PEM) for HTTPS")
    ap.add_argument("--hosts", default="", help="with --server: extra host names of this PC, comma separated")
    a = ap.parse_args()
    db_path = os.environ.get("MM_DB") or DEFAULT_DB
    if a.server:
        if a.dev:
            print("--dev (no logon) cannot be combined with --server.")
            sys.exit(2)
        if bool(a.cert) != bool(a.key):
            print("HTTPS needs both --cert and --key.")
            sys.exit(2)
        for f in (a.cert, a.key):
            if f and not os.path.exists(f):
                print("File not found:", f)
                sys.exit(2)
        if a.host == "127.0.0.1":
            a.host = "0.0.0.0"
        a.login, a.keep_running, a.no_browser = True, True, True
    elif a.cert or a.key:
        print("--cert / --key only work together with --server.")
        sys.exit(2)
    if not a.server and a.host not in ("127.0.0.1", "localhost", "::1") and not os.environ.get("MM_ALLOW_REMOTE"):
        print("Remote access is refused without logon. Start the network server with "
              "'run.py --server' (logon always on), or set MM_ALLOW_REMOTE=1 at your own risk.")
        sys.exit(2)
    if a.backup:
        print("Backup written:", backup(db_path))
        return
    if a.restore:
        if already_running(a.port):
            stop_running(a.port)
        backup(db_path)                      # keep the current state, just in case
        print("Database restored from", a.restore, "->", restore(a.restore, db_path))
        return

    # Second click while it is already running: just open the browser again - but only if it is
    # this copy of NERP. An older copy (other folder, e.g. the previous version) is stopped first,
    # otherwise the browser would show the old program.
    if not a.reset:
        info = running_info(a.port)
        decision = start_decision(info, ROOT)
        if decision == "open":
            print("NERP is already running - opening the browser.")
            if not (a.no_browser or a.no_open):
                webbrowser.open("http://localhost:%d" % a.port)
            return
        if decision == "restart":
            print("Another copy of NERP (%s) runs on port %d - stopping it and starting this one (%s)."
                  % ((info or {}).get("root") or "older version", a.port, ROOT))
            stop_running(a.port)
            if already_running(a.port):
                _message("Another copy of NERP is still running on port %d (%s) and could not be stopped.\n"
                         "Close it (log off in NERP Logon or restart the PC) and start NERP again."
                         % (a.port, (info or {}).get("root") or "older version"))
                return

    if a.reset and already_running(a.port):
        stop_running(a.port)

    if a.reset and os.path.exists(db_path):
        print("Backup before reset:", backup(db_path))
        os.remove(db_path)
        for ext in ("-wal", "-shm"):
            if os.path.exists(db_path + ext):
                os.remove(db_path + ext)
        print("Database deleted:", db_path)
    log = setup_log()
    try:
        conn = connect(db_path)
        if not integrity_ok(conn):
            raise RuntimeError("The database file %s is damaged - restore a backup "
                               "(run.py --restore data/backup/...)" % db_path)
        if a.empty:
            seed.mark_no_demo(conn)                 # real data: never demo data in this database
        elif a.demo == "ceramic" and not conn.execute("SELECT COUNT(*) FROM plant").fetchone()[0]:
            from mm import demo_ceramic
            demo_ceramic.load(conn)
            print("Ceramic factory demo loaded.")
        elif seed.seed(conn) is not None:
            print("Demo data loaded.")
        _first_users(conn, db_path)
        conn.close()
    except Exception as e:      # the server would start on a broken database: show why
        log.exception("start-up failed")
        print("NERP could not start:", e)
        if a.no_browser or a.no_open:
            sys.exit(1)
        show_startup_error(a.host, a.port, e)
        return

    # Logon is switched off for now (no password); tools/"Login ON.bat" switches it on
    login_on = a.login or os.path.exists(os.path.join(os.path.dirname(os.path.abspath(db_path)),
                                                      "login_on.flag"))
    print("User logon:", "ON (user and password)" if login_on and not a.dev else
          "OFF - no password (tools/Login ON.bat switches it on)")
    auto_stop = not (a.keep_running or a.no_browser)
    httpd, port = None, a.port
    for port in ([a.port] if a.server else range(a.port, a.port + 20)):
        try:
            httpd = serve(a.host, port, auto_stop=auto_stop, auth=login_on and not a.dev)
            break
        except OSError:
            continue
    if httpd is None:
        print("No free port found between %d and %d." % (a.port, a.port + 19))
        sys.exit(1)
    url = "http://localhost:%d" % port
    if a.server:
        hosts = server_hosts(port, a.hosts)
        os.environ["MM_HOSTS"] = ",".join(hosts)
        if a.cert:
            import ssl
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.minimum_version = ssl.TLSVersion.TLSv1_2
            ctx.load_cert_chain(a.cert, a.key)
            httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
            httpd.tls = True
            url = "https://localhost:%d" % port
        print("Network server - the other PCs open one of:")
        for h in hosts:
            if not h.startswith(("localhost", "127.")):
                print("   %s://%s" % ("https" if a.cert else "http", h))
        if not a.cert:
            print("Without --cert/--key the traffic is not encrypted - use it only inside the factory network.")
    start_backups()
    from notify.engine import start as start_notify      # daily briefing + alerts to the mobile
    from web.server import db as _db
    start_notify(_db)
    print("NERP is running: %s" % url)
    print("It stops automatically when you close the browser tab."
          if auto_stop else "Press Ctrl+C to stop.")
    if not (a.no_browser or a.no_open):
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    print("NERP stopped.")


if __name__ == "__main__":
    main()
