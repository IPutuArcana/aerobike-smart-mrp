"""One KPI view per division, read fresh from Odoo and the planning store."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from aerobike.config import MONTHLY_PURCHASE_BUDGET_TWD, ORIGIN_PREFIX, STORAGE_LIMITS
from aerobike.divisions import code_of
from aerobike.divisions.finance import committed_spend, inventory_value, month_start
from aerobike.divisions.production import OPEN_MO_STATES, capacity_check, finished_goods
from aerobike.divisions.sales import latest_plans
from aerobike.governance.store import Store
from aerobike.odoo.gateway import OdooGateway
from aerobike.planning.ingest import read_items, read_stock

OPEN_STATES = ("READY_FOR_REVIEW", "NEEDS_VERIFICATION")    # waiting for a person


def open_cases(store: Store, *kinds: str) -> int:
    marks = ",".join("?" * len(kinds))
    states = ",".join("?" * len(OPEN_STATES))
    row = store.one(f"SELECT COUNT(*) n FROM exception_case WHERE kind IN ({marks}) "
                    f"AND status IN ({states})", (*kinds, *OPEN_STATES))
    return int(row["n"])


def _orders_this_month(gw: OdooGateway, as_of: datetime) -> dict[str, float]:
    orders = gw.search_read("sale.order", [["state", "in", ["sale", "done"]],
                                           ["date_order", ">=", month_start(as_of)]], ["id"])
    lines = gw.search_read("sale.order.line", [["order_id", "in", [o["id"] for o in orders]]],
                           ["product_id", "product_uom_qty"]) if orders else []
    out: dict[str, float] = {}
    for l in lines:
        code = code_of(l["product_id"])
        out[code] = out.get(code, 0.0) + float(l["product_uom_qty"])
    return out


def division_kpis(gw: OdooGateway, store: Store, as_of: datetime) -> dict[str, dict[str, Any]]:
    plans = latest_plans(store)
    items, bom = read_items(gw)
    fgs = sorted(finished_goods(bom))
    forecast = {fg: float(plans[fg]["monthly_demand"]) for fg in fgs if fg in plans}
    cap = capacity_check(forecast)
    mos = gw.search_read("mrp.production", [["state", "in", OPEN_MO_STATES]], ["product_qty"])
    stock, _ = read_stock(gw, items)
    receipts = gw.search_read("stock.move", [["state", "=", "done"], ["location_usage", "=", "supplier"],
                                             ["date", ">=", month_start(as_of)]], ["id"])
    rfqs = gw.search_read("purchase.order", [["state", "=", "draft"], ["origin", "ilike", ORIGIN_PREFIX]],
                          ["id"])
    spend, inv = committed_spend(gw, as_of), inventory_value(gw)
    storage = {c: f"{stock.get(c, (0.0, 0.0))[0]:,.0f} / {lim:,.0f}" for c, lim in STORAGE_LIMITS.items()}
    return {
        "Sales": {"forecast_next_month": forecast, "confirmed_this_month": _orders_this_month(gw, as_of),
                  "awaiting_decision": open_cases(store, "DEMAND_SPIKE")},
        "Production": {"planned_bikes": cap.load, "line_capacity": cap.capacity,
                       "utilization": f"{cap.utilization:.0%}", "open_work_orders": len(mos),
                       "open_work_order_qty": sum(float(m["product_qty"]) for m in mos),
                       "awaiting_decision": open_cases(store, "CAPACITY", "PARAM_JUMP", "DATA_QUALITY")},
        "Warehouse": {"storage_used": storage, "receipts_this_month": len(receipts),
                      "awaiting_decision": open_cases(store, "SHORT_RECEIPT", "STORAGE_LIMIT")},
        "Procurement": {"open_draft_rfqs": len(rfqs),
                        "awaiting_decision": open_cases(store, "SUPPLIER_SHORTAGE", "PLANNED_SHORTAGE",
                                                 "AGENT_FLAG")},
        "Finance": {"inventory_value_twd": inv["total"], "committed_spend_twd": spend["total"],
                    "budget_twd": MONTHLY_PURCHASE_BUDGET_TWD,
                    "budget_used": f"{spend['total'] / MONTHLY_PURCHASE_BUDGET_TWD:.0%}",
                    "awaiting_decision": open_cases(store, "BUDGET_OVERRUN", "MATCH_EXCEPTION")},
    }
