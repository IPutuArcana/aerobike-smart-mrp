"""Read-only capacity measurement against the running Odoo (no Odoo writes, throwaway store)."""
import json, statistics, sys, threading, time
from collections import Counter
from datetime import datetime, timezone

from aerobike.config import load_settings
from aerobike.governance.store import Store
from aerobike.odoo.client import JsonRpcOdoo
from aerobike.odoo.gateway import OdooGateway
from aerobike.planning import forecast as fc
from aerobike.planning.ingest import take_snapshot
from aerobike.planning.run import run_planning


class Counting:
    def __init__(self, inner):
        self.inner, self.calls, self.secs = inner, Counter(), 0.0
    def execute(self, model, method, *a, **k):
        t = time.perf_counter()
        try:
            return self.inner.execute(model, method, *a, **k)
        finally:
            self.secs += time.perf_counter() - t
            self.calls[f"{model}.{method}"] += 1


def rpc_bench(s, threads, per_thread):
    lat, errs = [], [0]
    def work():
        try:
            c = JsonRpcOdoo(s.odoo_url, s.odoo_db, s.odoo_user, s.odoo_password)
        except Exception:
            errs[0] += per_thread
            return
        for _ in range(per_thread):
            t = time.perf_counter()
            try:
                c.execute("purchase.order", "search_read", [["state", "in", ["purchase", "done"]]],
                          fields=["name", "date_approve", "partner_id"], limit=50)
                lat.append(time.perf_counter() - t)
            except Exception:
                errs[0] += 1
    ts = [threading.Thread(target=work) for _ in range(threads)]
    t0 = time.perf_counter()
    for t in ts: t.start()
    for t in ts: t.join()
    wall = time.perf_counter() - t0
    lat.sort()
    return {"threads": threads, "calls": len(lat), "errors": errs[0], "wall_s": round(wall, 2),
            "calls_per_s": round(len(lat) / wall, 1),
            "p50_ms": round(1000 * lat[len(lat) // 2], 1),
            "p95_ms": round(1000 * lat[int(len(lat) * 0.95) - 1], 1)}


def main():
    s = load_settings()
    out = {}
    raw = JsonRpcOdoo(s.odoo_url, s.odoo_db, s.odoo_user, s.odoo_password)
    as_of = datetime.now(timezone.utc).replace(tzinfo=None)

    cnt = Counting(raw); gw = OdooGateway(cnt, lambda *a: None, "capacity.test")
    t = time.perf_counter(); snap = take_snapshot(gw, as_of)
    out["snapshot"] = {"seconds": round(time.perf_counter() - t, 2), "rpc_calls": sum(cnt.calls.values()),
                       "by_call": dict(cnt.calls)}

    # forecast cost per SKU, with and without Prophet
    for label, models in (("baselines_only", {k: v for k, v in fc.MODELS.items() if k != "prophet"} if hasattr(fc, "MODELS") else None),
                          ("with_prophet", None)):
        t = time.perf_counter()
        for code in ("AB-CITY", "AB-TRAIL"):
            fc.forecast_item(code, snap.demand[code], models)
        out[f"forecast_2skus_{label}_s"] = round(time.perf_counter() - t, 2)

    # full planning run, read-only on Odoo (apply_params=False), throwaway store
    for label, models in (("with_prophet", None),):
        cnt = Counting(raw); gw = OdooGateway(cnt, lambda *a: None, "capacity.test")
        st = Store(":memory:")
        t = time.perf_counter()
        res = run_planning(gw, st, as_of, models, apply_params=False)
        out[f"plan_run_{label}"] = {"seconds": round(time.perf_counter() - t, 2), "status": res.status,
                                    "rpc_calls": sum(cnt.calls.values()),
                                    "rpc_seconds": round(cnt.secs, 2), "items": len(res.items) if hasattr(res, "items") else None}

    out["rpc_bench"] = [rpc_bench(s, n, 40) for n in (1, 5, 10, 20)]
    json.dump(out, sys.stdout, indent=1)


if __name__ == "__main__":
    s = load_settings()
    print(json.dumps([rpc_bench(s, n, 40) for n in (10, 20, 40)]))

