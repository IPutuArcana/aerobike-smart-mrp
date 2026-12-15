"""Sales division: large dealer orders and what they do to Production and parts.

The monthly forecast is built from normal order flow. A single confirmed order
line for a bike that is larger than LARGE_ORDER_SHARE of that bike's forecast
was not in the forecast. The system then opens a DEMAND_SPIKE case for the
Production Planner with the impact on
  * the assembly line: forecast of both bikes + this order vs monthly capacity
  * every component: BOM explosion of the order vs stock above the reorder point
The planner accepts it (overtime, build ahead) or rejects it (Sales renegotiates
the delivery date). Sales enters orders; it cannot approve its own spike.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Any, Iterable

from aerobike.config import ASSEMBLY_CAPACITY_PER_MONTH, LARGE_ORDER_SHARE
from aerobike.divisions import code_of
from aerobike.divisions.finance import month_start
from aerobike.divisions.production import capacity_check, finished_goods
from aerobike.exceptions.cases import open_case
from aerobike.governance.store import Store, utc_now
from aerobike.odoo import m2o_id
from aerobike.odoo.gateway import OdooGateway
from aerobike.planning.bom import BomEdge, explode
from aerobike.planning.ingest import read_items

ACTOR = "aerobike.bot"


def latest_plans(store: Store) -> dict[str, dict[str, Any]]:
    run = store.one("SELECT run_id FROM plan_run WHERE status='DONE' ORDER BY created_at DESC LIMIT 1")
    if run is None:
        return {}
    return {r["code"]: r for r in store.rows("SELECT * FROM item_plan WHERE run_id=?", (run["run_id"],))}


def detect_sales_orders(gw: OdooGateway, store: Store, as_of: datetime) -> list[dict[str, Any]]:
    orders = gw.search_read("sale.order", [["state", "in", ["sale", "done"]],
                                           ["date_order", ">=", month_start(as_of)]],
                            ["partner_id", "date_order"])
    seen = {r["event_id"] for r in store.rows("SELECT event_id FROM processed_event "
                                              "WHERE event_id LIKE 'SO-%'")}
    new = [o for o in orders if f"SO-{o['id']}" not in seen]
    if not new:
        return []
    lines = gw.search_read("sale.order.line", [["order_id", "in", [o["id"] for o in new]]],
                           ["order_id", "product_id", "product_uom_qty"])
    return [{"event_id": f"SO-{o['id']}", "type": "SALE_ORDER_CONFIRMED", "so_id": o["id"],
             "customer": o["partner_id"][1] if o.get("partner_id") else "", "date": o["date_order"],
             "lines": [{"product_code": code_of(l["product_id"]), "qty": float(l["product_uom_qty"])}
                       for l in lines if m2o_id(l["order_id"]) == o["id"]]} for o in new]


def order_impact(code: str, qty: float, plans: dict[str, dict[str, Any]], fgs: set[str],
                 bom: Iterable[BomEdge], capacity: float = ASSEMBLY_CAPACITY_PER_MONTH) -> dict[str, Any]:
    """Capacity and component impact of `qty` extra bikes on top of the forecast."""
    bikes = {fg: float(plans[fg]["monthly_demand"]) for fg in fgs if fg in plans}
    bikes[code] = bikes.get(code, 0.0) + qty
    cap = capacity_check(bikes, capacity)
    parts = []
    for comp, (need, _) in sorted(explode({code: qty}, {code: 0.0}, list(bom)).items()):
        p = plans.get(comp)
        if comp == code or need <= 0 or p is None:
            continue
        headroom = p["on_hand"] - p["reserved"] + p["incoming"] - p["rop"]
        parts.append({"product": comp, "extra_need": round(need, 2),
                      "headroom_above_rop": round(headroom, 2),
                      "short": round(max(0.0, need - max(headroom, 0.0)), 2)})
    return {"capacity": cap.as_dict(), "components": parts,
            "short_parts": [p["product"] for p in parts if p["short"] > 0]}


def handle_sale_order(gw: OdooGateway, store: Store, event: dict[str, Any], as_of: datetime,
                      capacity: float = ASSEMBLY_CAPACITY_PER_MONTH) -> dict[str, Any]:
    with store.transaction() as conn:
        try:
            conn.execute("INSERT INTO processed_event VALUES (?,?)", (event["event_id"], utc_now()))
        except sqlite3.IntegrityError:
            store.audit(ACTOR, "DUPLICATE_EVENT_IGNORED", {"event_id": event["event_id"]})
            return {"outcome": "DUPLICATE_IGNORED", "cases": []}
        store.audit(ACTOR, "EVENT_RECEIVED", event)
        plans = latest_plans(store)
        _, bom = read_items(gw)
        fgs = finished_goods(bom)
        cases, lines = [], []
        for line in event["lines"]:
            code, qty = line["product_code"], line["qty"]
            plan = plans.get(code)
            if code not in fgs or plan is None or plan["monthly_demand"] <= 0:
                lines.append({**line, "result": "not a planned bike"})
                continue
            share = qty / plan["monthly_demand"]
            if share <= LARGE_ORDER_SHARE:
                lines.append({**line, "result": "normal order", "share": round(share, 3)})
                continue
            impact = order_impact(code, qty, plans, fgs, bom, capacity)
            severity = "Critical" if impact["capacity"]["over_by"] > 0 or impact["short_parts"] else "Warning"
            case_id, _ = open_case(store, f"SPIKE:SO-{event['so_id']}:{code}", "DEMAND_SPIKE", code,
                                   severity, "READY_FOR_REVIEW", qty,
                                   {"event": event, "run_id": plan["run_id"], "share_of_forecast": round(share, 3),
                                    "forecast": plan["monthly_demand"], **impact,
                                    "ask": "accept (overtime / build ahead) or reject (Sales moves the date)"},
                                   ACTOR)
            cases.append(case_id)
            lines.append({**line, "result": "DEMAND_SPIKE", "case_id": case_id, "severity": severity,
                          "share": round(share, 3), **impact})
    return {"outcome": "CASE_OPENED" if cases else "NORMAL_ORDER", "cases": cases, "lines": lines}
