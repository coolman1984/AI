"""Load test: N users work at the same time against a running NERP server.

    python tools/qa/load.py http://localhost:8080 [--users 10] [--seconds 60]

Start the server with  python run.py --dev --reset --no-browser --port 8080  (demo data,
the X-User header names the user). Every user opens screens (reads) in a loop and posts a
stock transfer there and back (writes, the stock stays the same). The run fails (exit 1) on
any error or when the slowest answer takes longer than --max-ms; it prints the answer
times per kind of request.
"""
import argparse
import json
import random
import sys
import threading
import time
import urllib.error
import urllib.request

READS = ["/api/dashboard", "/api/materials", "/api/stock/warehouse", "/api/docs", "/api/pos",
         "/api/sd/orders", "/api/co/meta", "/api/customs", "/api/quants?werks=1000"]


def call(base, path, user, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method="POST" if data else "GET",
                                 headers={"X-User": user, "Content-Type": "application/json"})
    t = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            r.read()
            code = r.status
    except urllib.error.HTTPError as e:
        e.read()
        code = e.code
    return code, (time.perf_counter() - t) * 1000.0


def pick_material(base):
    """A material with free stock in 1000/0002 that a transfer posting to 0005 accepts
    (both storage locations without bins)."""
    code, _ = call(base, "/api/ping", "ADMIN", {})
    with urllib.request.urlopen(urllib.request.Request(base + "/api/quants?werks=1000&lgort=0002",
                                                       headers={"X-User": "ADMIN"}), timeout=60) as r:
        quants = json.loads(r.read())
    rows = quants.get("rows", quants) if isinstance(quants, dict) else quants
    for q in rows:
        item = {"bwart": "311", "matnr": q["matnr"], "werks": "1000", "lgort": "0002", "umlgo": "0005", "qty": "1"}
        c, _ = call(base, "/api/goodsmovement", "ADMIN", {"header": {}, "items": [item], "check": True})
        if c == 200:
            return q["matnr"]
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("--users", type=int, default=10)
    ap.add_argument("--seconds", type=int, default=60)
    ap.add_argument("--max-ms", type=float, default=5000.0)
    a = ap.parse_args()
    base = a.base.rstrip("/")
    matnr = pick_material(base)
    if not matnr:
        print("No material with stock in plant 1000 / 0002 - start the server with --reset (demo data).")
        sys.exit(2)
    stats, errors, lock, per = {}, [], threading.Lock(), {}
    stop = time.time() + a.seconds

    def note(kind, code, ms, path):
        with lock:
            stats.setdefault(kind, []).append(ms)
            if code >= 500 or (kind == "write" and code != 200):
                errors.append("%s %s -> HTTP %d" % (kind, path, code))

    def user(n):
        rnd = random.Random(n)
        who = "ADMIN"
        while time.time() < stop:
            for _ in range(4):
                p = rnd.choice(READS)
                code, ms = call(base, p, who)
                note("read", code, ms, p)
                with lock:
                    per.setdefault(p, []).append(ms)
            for frm, to in (("0002", "0005"), ("0005", "0002")):
                item = {"bwart": "311", "matnr": matnr, "werks": "1000", "lgort": frm, "umlgo": to, "qty": "1"}
                code, ms = call(base, "/api/goodsmovement", who, {"header": {}, "items": [item]})
                note("write", code, ms, "/api/goodsmovement")

    threads = [threading.Thread(target=user, args=(i,)) for i in range(a.users)]
    t0 = time.time()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    took = time.time() - t0
    worst = 0.0
    print("Load test: %d users for %.0f s against %s (material %s)" % (a.users, took, base, matnr))
    for kind, ms in sorted(stats.items()):
        ms.sort()
        p95 = ms[int(len(ms) * 0.95) - 1] if ms else 0
        worst = max(worst, ms[-1] if ms else 0)
        print("  %-5s %6d requests  %6.1f per s  median %6.0f ms  95%% %6.0f ms  max %6.0f ms"
              % (kind, len(ms), len(ms) / took, ms[len(ms) // 2], p95, ms[-1]))
    slow = sorted(per.items(), key=lambda kv: -max(kv[1]))[:3]
    print("  slowest screens: " + ", ".join("%s %.0f ms" % (k, max(v)) for k, v in slow))
    for e in errors[:20]:
        print("  ERROR", e)
    ok = not errors and worst <= a.max_ms
    print("RESULT:", "PASSED" if ok else "FAILED (%d errors, slowest %.0f ms)" % (len(errors), worst))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
