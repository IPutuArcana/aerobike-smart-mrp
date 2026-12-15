"""Cost of one event scan (detection only), read-only guard on, throwaway store."""
import json, time
from collections import Counter
from datetime import datetime, timezone
from aerobike.config import load_settings
from aerobike.governance.store import Store
from aerobike.odoo.client import JsonRpcOdoo
from aerobike.odoo.gateway import OdooGateway
from aerobike.divisions import sales, warehouse, finance
from aerobike.exceptions.events import detect_po_changes

READS = {"search_read", "read", "search", "search_count", "fields_get", "read_group", "has_group"}

class ReadOnlyCounting:
    def __init__(self, inner): self.inner, self.calls = inner, Counter()
    def execute(self, model, method, *a, **k):
        if method not in READS:
            raise RuntimeError(f"blocked write {model}.{method}")
        self.calls[method] += 1
        return self.inner.execute(model, method, *a, **k)

s = load_settings()
odoo = ReadOnlyCounting(JsonRpcOdoo(s.odoo_url, s.odoo_db, s.odoo_user, s.odoo_password))
st = Store(":memory:"); gw = OdooGateway(odoo, lambda *a: None, "capacity.test")
as_of = datetime.now(timezone.utc).replace(tzinfo=None)
t = time.perf_counter()
n = {"sales": len(sales.detect_sales_orders(gw, st, as_of)),
     "receipts": len(warehouse.detect_receipts(gw, st, as_of)),
     "bills": len(finance.detect_bills(gw, st)),
     "po_changes_first_scan": len(detect_po_changes(gw, st))}
first = time.perf_counter() - t
c1 = sum(odoo.calls.values()); odoo.calls.clear()
t = time.perf_counter(); detect_po_changes(gw, st); second = time.perf_counter() - t
print(json.dumps({"first_scan_s": round(first, 2), "first_scan_rpc": c1, "found": n,
                  "repeat_po_scan_s": round(second, 3), "repeat_po_scan_rpc": sum(odoo.calls.values())}))
